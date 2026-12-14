"""Owned histories and real copy adapters feed the production CLI subject."""
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lib.disposable_git import init_disposable_repository, isolated_git_environment  # noqa: E402
from lib.host_update.host import INCLUDED, registry, run_host  # noqa: E402
from lib.host_update.models import Request, Revision  # noqa: E402
from lib.host_update.scope import Scope  # noqa: E402
from lib.host_update.store import lock_paths  # noqa: E402
from tests.install_home import scratch_home  # noqa: E402

# The control's HOME is scratch: every case installs into it and a refresh
# fsyncs each written file, which crossed the 120 s case budget on a busy
# CI disk (#2052). Peak HOME measured 9.33 MB, so a 32 MiB floor admits
# CI's 64 MB /dev/shm with margin and falls back to disk below it. The
# route is never printed: this case's stdout and stderr feed its verdict.
CONTROL_HOME_FLOOR = 32 * 1024 ** 2


def require(condition: bool, message: str) -> None:
    """Explicit runtime check that survives PYTHONOPTIMIZE=1."""
    if not condition:
        raise RuntimeError(message)


def inventory(root):
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mode & 0o777)
            for p in root.rglob("*") if p.is_file()}


def main():
    gate, case = map(Path, sys.argv[1:3])
    if not shutil.which("git"):
        print("HOST_UPDATE: UNAVAILABLE - git missing")
        return 3
    scenario = json.loads((case / "case.json").read_text())["scenario"]
    with tempfile.TemporaryDirectory(prefix="cpp-real-adapter-control-") as temporary, ExitStack() as stack:
        # This is our disposable fixture root, never a host source authority.
        # Compare archive members to the same physical temporary prefix.
        base = Path(temporary).resolve()
        source = base / "source"
        home, _route = stack.enter_context(scratch_home(
            base, floor=CONTROL_HOME_FLOOR, prefix="cpp-control-home-", label="run-case.py"))
        source.mkdir()
        home.mkdir()

        def git(root, *args):
            env = isolated_git_environment()
            result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                                     "-C", str(root), *args], capture_output=True, env=env)
            require(result.returncode == 0, f"git {args!r} failed: {result.stderr!r}")
            return result.stdout.decode().strip()

        archive = base / "source.tar"
        git(ROOT, "archive", "HEAD", "--format=tar", f"--output={archive}")
        with tarfile.open(archive) as rows:
            for row in rows:
                path = source / row.name
                require(path.resolve().is_relative_to(source), f"archive member escapes source: {row.name}")
                if row.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                elif row.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    stream = rows.extractfile(row)
                    require(stream is not None, f"unreadable archive member: {row.name}")
                    path.write_bytes(stream.read())
                    path.chmod(0o755 if row.mode & 0o111 else 0o644)
        # During authoring this also commits untracked implementation inputs
        # into the fixture's own history; at a frozen head these bytes agree.
        for name in [*(f"lib/host_update/{n}.py" for n in ("links", "source", "host", "claude", "codex", "antigravity",
                                                        "qwen", "models", "driver", "store")),
                     "lib/skill_command_builder.py", "lib/antigravity_commands.py", "lib/antigravity_skills.py",
                     "lib/qwen_commands.py", "lib/qwen_skills.py",
                     "scripts/cpp-host-update.py"]:
            (source / name).write_bytes((ROOT / name).read_bytes())
        # Finish automatic maintenance before publishing this owned source or
        # letting TemporaryDirectory remove it; detached GC still writes here.
        init_disposable_repository(source)
        git(source, "add", ".")
        git(source, "commit", "-qm", "source A")
        revision = Revision(git(source, "rev-parse", "HEAD"), source)
        all_three = scenario == "refresh"
        selected = INCLUDED if all_three else ("antigravity",)
        setup = run_host(registry(home, selected), Request(revision))
        require(setup.exit_code == 0, f"setup failed: {setup}")
        adapter = registry(home)[2]
        policy = adapter.preflight(Request(revision))
        guide = policy.install_root / "python-packaging/references/docs/skills/python-packaging.md"
        initial = guide.read_bytes()
        if scenario == "stale" or scenario == "refresh":
            src = source / "docs/skills/python-packaging.md"
            src.write_bytes(src.read_bytes() + b"\nsource B\n")
            git(source, "commit", "-am", "source B")
            require(guide.read_bytes() != src.read_bytes(), "stale precondition not established")
        elif scenario == "missing":
            guide.unlink()
            require(not guide.exists(), "missing precondition not established")
        elif scenario == "edited":
            guide.write_bytes(b"edited installed guide")
            require(guide.read_bytes() != initial, "edited precondition not established")
        elif scenario == "foreign":
            foreign = guide.parent / "personal-note.txt"
            foreign.write_bytes(b"preserve foreign content")
            require(foreign.exists(), "foreign precondition not established")
        elif scenario == "no-lock":
            paths = lock_paths(Scope(policy, owner=adapter.harness))
            for path in paths:
                path.unlink()
            require(all(not p.exists() for p in paths), "no-lock precondition not established")
        neighbor = policy.install_root / "personal/SKILL.md"
        neighbor.parent.mkdir()
        neighbor.write_bytes(b"foreign sibling")
        before = inventory(home)
        args = [sys.executable, str(gate), "refresh" if all_three else "verify", "--source-root", str(source),
                "--home", str(home), "--json", "--lock-timeout", "0"]
        if scenario == "revision":
            args += ["--pinned", "f" * 40]
        with policy.lock_path.open("a+b") if scenario == "lock" else tempfile.TemporaryFile() as held:
            if scenario == "lock":
                fcntl.flock(held, fcntl.LOCK_EX)
            result = subprocess.run(args, capture_output=True, text=True, timeout=90,
                                    env={k: v for k, v in os.environ.items() if k != "CPP_DEFER_SURFACES"})
        if not all_three and inventory(home) != before:
            print("CONTROL_ORACLE: verifier mutated installed state")
            return 9
        require(neighbor.read_bytes() == b"foreign sibling", "foreign sibling mutated")
        if all_three and result.returncode == 0:
            report = json.loads(result.stdout)
            require(report["schema"] == 2 and len(report["results"]) == len(INCLUDED),
                    f"unexpected schema/length: {report}")
            require(all(r["backend"] == "copies" and r["after"]["state"] == "current"
                        for r in report["results"] if r["selected"]),
                    f"selected adapter not current copies: {report}")
            require({r["revision"] for r in report["results"]} == {git(source, "rev-parse", "HEAD")},
                    "report revisions disagree with HEAD")
            require(guide.read_bytes() != initial, "refresh did not update installed guide")
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
