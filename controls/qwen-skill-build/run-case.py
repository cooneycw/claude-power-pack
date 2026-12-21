"""Real Qwen command inventory plus one injected change, through the real thin CLI (#2078).

The source is this checkout's committed `.claude/` and `docs/` trees, re-committed
into a private repository so the gate's snapshot is clean. All preconditions and
GOOD postconditions use explicit runtime checks so PYTHONOPTIMIZE=1 never strips them.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

PATHS = [".claude", "docs", "scripts/check-md-relative-links.py", "scripts/c4-mermaid.py"]
EXPECTED_QWEN_PACKAGES = 33


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main():
    gate, case = map(Path, sys.argv[1:3])
    if not shutil.which("git"):
        print("QWEN_SKILLS: UNAVAILABLE - git missing")
        return 3
    folder = case.parents[1]
    checkout = folder.parents[1]
    scenario = json.loads((case / "case.json").read_text())["scenario"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory(prefix="qwen-command-control-") as temporary:
        root = Path(temporary)
        source, output, archive = root / "source", root / "output", root / "source.tar"
        source.mkdir()
        subprocess.run(["git", "-C", str(checkout), "archive", "HEAD", f"--output={archive}", *PATHS],
                       check=True, env=env)
        with tarfile.open(archive) as rows:
            for row in rows:
                path = (source / row.name).resolve()
                require(path.is_relative_to(source.resolve()), f"archive escape: {row.name}")
                if row.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                elif row.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    stream = rows.extractfile(row)
                    require(stream is not None, f"unreadable archive member: {row.name}")
                    path.write_bytes(stream.read())
                    path.chmod(0o755 if row.mode & 0o111 else 0o644)
        commands = source / ".claude/commands"
        if scenario == "unmapped-background":
            target = commands / "flow/status.md"
            require("run_in_background" not in target.read_text(), "flow/status.md already contains run_in_background")
            with target.open("a") as stream:
                stream.write("\nWait for the scan with `run_in_background: true`.\n")
        elif scenario == "unmapped-ask-user":
            target = commands / "github/issue-view.md"
            require(
                "AskUserQuestion" not in target.read_text(),
                "github/issue-view.md already contains AskUserQuestion",
            )
            with target.open("a") as stream:
                stream.write("\nConfirm the issue number with AskUserQuestion first.\n")
        elif scenario == "undeclared-command":
            target = commands / "flow/brand-new-command.md"
            require(not target.exists(), "brand-new-command.md already exists")
            target.write_text("# Brand new\n\nA command nobody gave a Qwen disposition.\n")
        else:
            require(scenario == "fresh", f"unknown scenario: {scenario}")

        def git(*args):
            return subprocess.check_output(["git", "-C", str(source), *args], env=env).decode().strip()

        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", os.devnull)
        git("config", "gc.auto", "0")
        git("add", ".")
        git("commit", "-qm", "control source")
        revision = git("rev-parse", "HEAD")
        result = subprocess.run([sys.executable, str(gate), "--write", "--source-root", str(source),
                                 "--revision", revision, "--output-root", str(output), "--json"],
                                capture_output=True, text=True, timeout=120)
        if scenario == "fresh" and result.returncode == 0:
            report = json.loads(result.stdout)
            require(report["exit_code"] == 0, f"unexpected JSON exit_code: {report}")
            require(report["coverage"] == "qwen-topic-and-command-build", f"unexpected coverage: {report}")
            require(report["revision"] == revision, f"revision mismatch: {report}")
            row = next((r for r in report["results"] if r["harness"] == "qwen-build"), None)
            require(row is not None and row["selected"] is True, f"qwen-build missing or unselected: {report}")
            require(row["revision"] == revision, f"qwen-build row revision mismatch: {row}")
            require(row["after"]["state"] == "current", f"qwen-build not current: {row}")
            require(row["after"]["expected_packages"] == EXPECTED_QWEN_PACKAGES,
                    f"unexpected expected_packages: {row['after']}")
            actual_pkgs = [
                p for p in output.iterdir()
                if p.is_dir() and not p.name.startswith(".") and (p / "SKILL.md").is_file()
            ]
            require(len(actual_pkgs) == EXPECTED_QWEN_PACKAGES,
                    f"expected {EXPECTED_QWEN_PACKAGES} generated skill dirs on disk, found {len(actual_pkgs)}")
            actual_member_count = sum(1 for pkg in actual_pkgs for f in pkg.rglob("*") if f.is_file())
            require(
                row["after"]["expected_members"] == row["after"]["examined_members"] == actual_member_count
                and actual_member_count >= len(actual_pkgs),
                f"examined_members mismatch: report={row['after']} disk_members={actual_member_count}",
            )
            require((output / "python-packaging/SKILL.md").is_file(), "missing python-packaging/SKILL.md on disk")
            require((output / "flow-status/SKILL.md").is_file(), "missing flow-status/SKILL.md on disk")
            require((output / "cpp-init/SKILL.md").is_file(), "missing cpp-init/SKILL.md on disk")
            require((output / "cpp-update/SKILL.md").is_file(), "missing cpp-update/SKILL.md on disk")
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
