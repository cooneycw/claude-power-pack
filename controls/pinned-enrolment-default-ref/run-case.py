#!/usr/bin/env python3
"""Score Woodpecker default-ref preparation and pre-#2147 compatibility (#2161)."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.counter_model_fixtures import _canonical_patch_sha256, modern_receipt  # noqa: E402

PREFIX = "PINNED_DEFAULT_REF_CONTROL: "
CONSUMER_ORIGIN_URL = "https://github.com/o/r.git"
_GIT_REPO_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_SUPER_PREFIX",
    "GIT_PREFIX",
)


def _clean_git_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    for key in _GIT_REPO_ENV_VARS:
        env.pop(key, None)
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Owned fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Owned fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return env


@contextlib.contextmanager
def _without_git_repo_env() -> Iterator[None]:
    saved = {key: os.environ.pop(key) for key in _GIT_REPO_ENV_VARS if key in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def _git(repo: Path, env: dict[str, str], *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [shutil.which("git") or "git", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr}")
    return result


def _emitted_woodpecker_runtime(gate: Path, pin: str) -> str:
    spec = importlib.util.spec_from_file_location("lib.cicd._default_ref_control_gate", gate)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    lines = module.woodpecker_step(pin)
    start = lines.index("      - |") + 1
    return "\n".join(line[8:] for line in lines[start:] if line).replace("$$", "$")


def _build_cpp_repo(base: Path, env: dict[str, str], cpp_era: str) -> tuple[Path, str]:
    src = base / "cpp-src"
    remote = base / "cpp-remote.git"
    src.mkdir()
    remote.mkdir()
    _git(src, env, "init", "-q", "-b", "main")
    (src / "scripts").mkdir()

    if cpp_era == "post-2147":
        for name in ("flow-finish-gate.sh", "counter-model-receipt.py", "gate-lib.sh", "coordination-admission.sh"):
            shutil.copy2(ROOT / "scripts" / name, src / "scripts" / name)
        shutil.copytree(ROOT / "lib" / "counter_model", src / "lib" / "counter_model")
    elif cpp_era == "pre-2147":
        (src / "scripts" / "counter-model-receipt.py").write_text(
            "#!/usr/bin/env python3\n"
            "import argparse\n"
            "parser = argparse.ArgumentParser(prog='counter-model-receipt.py')\n"
            "sub = parser.add_subparsers(dest='cmd', required=True)\n"
            "for name in ('write', 'validate', 'enrolment'):\n"
            "    sub.add_parser(name)\n"
            "parser.parse_args()\n"
        )
        (src / "scripts" / "flow-finish-gate.sh").write_text(
            "#!/usr/bin/env bash\n"
            "echo 'FLOW_FINISH_GATE_COUNTER_MODEL: pre-2147-compat'\n"
            "echo 'FLOW_FINISH_GATE: ok'\n"
            "exit 0\n"
        )
        (src / "scripts" / "flow-finish-gate.sh").chmod(0o755)
    else:
        raise ValueError(f"unknown cpp_era: {cpp_era}")

    _git(src, env, "add", ".")
    _git(src, env, "commit", "-qm", f"cpp-{cpp_era}")
    pin = _git(src, env, "rev-parse", "HEAD").stdout.strip()
    _git(remote, env, "init", "--bare", "-q", "--initial-branch=main")
    _git(src, env, "push", "-q", str(remote), "main")
    return remote, pin


def _build_consumer(
    base: Path,
    env: dict[str, str],
    *,
    default_branch: str,
    receipt_mode: str,
    consumer_origin_main: str,
    break_origin: bool,
    shallow_depth: int | None = None,
) -> tuple[Path, Path, str, str]:
    src = base / "consumer-src"
    origin = base / "consumer-origin.git"
    work = base / "consumer-work"
    for path in (src, origin, work):
        path.mkdir()

    _git(src, env, "init", "-q", "-b", default_branch)
    (src / "app.py").write_text("value = 0\n")
    _git(src, env, "add", ".")
    _git(src, env, "commit", "-qm", "base-m0")
    m0 = _git(src, env, "rev-parse", "HEAD").stdout.strip()

    if receipt_mode in ("stale-base-after-merge", "valid-after-merge"):
        # Advance default branch M0 -> M1 while owned-branch merges M1 into C2.
        # stale-base-after-merge pins the receipt to stale M0; valid-after-merge
        # pins the receipt to current M1.
        (src / "upstream.py").write_text("upstream = 1\n")
        _git(src, env, "add", ".")
        _git(src, env, "commit", "-qm", "default-m1")
        m1 = _git(src, env, "rev-parse", "HEAD").stdout.strip()

        _git(src, env, "switch", "-qc", "owned-branch", m0)
        (src / "app.py").write_text("value = 1\n")
        _git(src, env, "add", ".")
        _git(src, env, "commit", "-qm", "c1")
        _git(src, env, "merge", "--no-edit", "-q", default_branch)
        c2 = _git(src, env, "rev-parse", "HEAD").stdout.strip()
        base_for_receipt = m0 if receipt_mode == "stale-base-after-merge" else m1
    else:
        m1 = m0
        _git(src, env, "switch", "-qc", "owned-branch")
        (src / "app.py").write_text("value = 1\n")
        _git(src, env, "add", ".")
        _git(src, env, "commit", "-qm", "c1")
        (src / "app.py").write_text("value = 2\n")
        _git(src, env, "add", ".")
        _git(src, env, "commit", "-qm", "c2")
        c2 = _git(src, env, "rev-parse", "HEAD").stdout.strip()
        base_for_receipt = m0

    with _without_git_repo_env():
        patch_sha = _canonical_patch_sha256(src, base_for_receipt, c2)
        receipt = modern_receipt(
            {
                "branch": "owned-branch",
                "head": c2,
                "status": "ran",
                "scope": "full",
                "passes": 1,
                "reviewed_artifact": {
                    "target_head": c2,
                    "base_sha": base_for_receipt,
                    "merge_base": base_for_receipt,
                    "patch_sha256": patch_sha,
                    "method": "runtime-head",
                    "default_ref": f"refs/remotes/origin/{default_branch}",
                    "review_delta": False,
                },
            },
            repo=src,
        )
    receipt["reviewed_artifact"]["base_sha"] = base_for_receipt
    receipt["reviewed_artifact"]["merge_base"] = base_for_receipt
    receipt["reviewed_artifact"]["patch_sha256"] = patch_sha
    receipt["reviewed_artifact"]["default_ref"] = f"refs/remotes/origin/{default_branch}"
    receipt["reviewed_artifact"]["review_delta"] = False

    receipt_dir = src / "docs/measurements/counter-model"
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "2026-12-21T000000Z-issue-1.json").write_text(json.dumps(receipt, indent=2) + "\n")
    _git(src, env, "add", ".")
    _git(src, env, "commit", "-qm", "add receipt")
    c3 = _git(src, env, "rev-parse", "HEAD").stdout.strip()

    _git(origin, env, "init", "--bare", "-q", f"--initial-branch={default_branch}")
    _git(src, env, "push", "-q", str(origin), default_branch)
    _git(src, env, "push", "-q", str(origin), "refs/heads/owned-branch:refs/pull/12/head")

    # Simulate Woodpecker plugin-git detached single-ref PR checkout whose origin
    # URL is a remote HTTPS URL (redirected locally by the proxy).
    _git(work, env, "init", "-q")
    _git(work, env, "remote", "add", "origin", str(origin))
    fetch_args = ["fetch", "-q"]
    if shallow_depth is not None:
        # Restrict fetch refspec so unshallowing alone cannot populate refs/remotes/origin/<default>.
        _git(work, env, "config", "remote.origin.fetch", "+refs/pull/12/head:refs/remotes/origin/pr-12")
        fetch_args.extend(["--depth", str(shallow_depth)])
    fetch_args.extend(["origin", "refs/pull/12/head"])
    _git(work, env, *fetch_args)
    _git(work, env, "checkout", "-q", "--detach", "FETCH_HEAD")
    _git(work, env, "remote", "set-url", "origin", CONSUMER_ORIGIN_URL)

    expected_shallow = "true" if shallow_depth is not None else "false"
    assert _git(work, env, "rev-parse", "--is-shallow-repository").stdout.strip() == expected_shallow
    assert _git(work, env, "symbolic-ref", "-q", "HEAD", check=False).returncode != 0
    assert _git(work, env, "rev-parse", "HEAD").stdout.strip() == c3

    ref_name = f"refs/remotes/origin/{default_branch}"
    if consumer_origin_main == "absent":
        assert _git(work, env, "show-ref", "--verify", "--quiet", ref_name, check=False).returncode != 0
    elif consumer_origin_main == "present-m0":
        _git(work, env, "update-ref", ref_name, m0)
        _git(work, env, "symbolic-ref", "refs/remotes/origin/HEAD", ref_name)
        assert _git(work, env, "rev-parse", ref_name).stdout.strip() == m0
        assert m0 == m1
    elif consumer_origin_main == "stale-m0":
        _git(work, env, "update-ref", ref_name, m0)
        _git(work, env, "symbolic-ref", "refs/remotes/origin/HEAD", ref_name)
        assert _git(work, env, "rev-parse", ref_name).stdout.strip() == m0
        assert m0 != m1
        assert _git(work, env, "merge-base", m1, c2).stdout.strip() == m1
    else:
        raise ValueError(f"unknown consumer_origin_main: {consumer_origin_main}")

    if break_origin:
        shutil.rmtree(origin)
        assert not origin.exists()

    return work, origin, c3, m1


def _write_git_proxy(binaries: Path, cpp_remote: Path, consumer_origin: Path) -> None:
    real_git = shutil.which("git")
    assert real_git
    proxy = binaries / "git"
    proxy.write_text(
        "#!/bin/bash\n"
        "args=()\n"
        'for arg in "$@"; do\n'
        '  [[ "$arg" == https://github.com/cooneycw/claude-power-pack.git ]] && arg='
        + shlex.quote(cpp_remote.as_uri())
        + "\n"
        '  args+=("$arg")\n'
        "done\n"
        "exec "
        + shlex.quote(real_git)
        + " -c "
        + shlex.quote(f"url.{consumer_origin.as_uri()}.insteadOf={CONSUMER_ORIGIN_URL}")
        + ' "${args[@]}"\n'
    )
    proxy.chmod(0o755)


def main() -> int:
    required = ("git", "bash", "timeout", "sed", "head", "grep", "mktemp", "sleep", "python3")
    missing = [tool for tool in required if shutil.which(tool) is None]
    if missing:
        print(PREFIX + "unavailable - " + ",".join(missing))
        return 3

    gate, case_path = map(Path, sys.argv[1:])
    case = json.loads((case_path / "case.json").read_text())
    env = _clean_git_env()

    with tempfile.TemporaryDirectory(prefix="cpp-enrol-default-ref-") as directory:
        base = Path(directory)
        cpp_remote, pin = _build_cpp_repo(base, env, case["cpp_era"])
        default_branch = case.get("default_branch", "main")
        work, consumer_origin, head, expected_default_sha = _build_consumer(
            base,
            env,
            default_branch=default_branch,
            receipt_mode=case["receipt_mode"],
            consumer_origin_main=case["consumer_origin_main"],
            break_origin=bool(case.get("break_origin", False)),
        )

        binaries = base / "bin"
        binaries.mkdir()
        _write_git_proxy(binaries, cpp_remote, consumer_origin)

        metadata = {
            "base": {"repo": {"full_name": "o/r"}},
            "head": {"repo": {"full_name": "o/r"}, "ref": "owned-branch", "sha": head},
        }
        curl = binaries / "curl"
        curl.write_text("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(json.dumps(metadata)) + "\n")
        curl.chmod(0o755)

        runtime = _emitted_woodpecker_runtime(gate, pin)
        run_env = {
            **env,
            "PATH": str(binaries) + os.pathsep + env["PATH"],
            "GH_TOKEN": "",
            "CI_PIPELINE_EVENT": "pull_request",
            "CI_COMMIT_SOURCE_BRANCH": "owned-branch",
            "CI_COMMIT_PULL_REQUEST": "12",
            "CI_REPO": "o/r",
            "CI_FORGE_TYPE": "github",
            "CI_FORGE_URL": "https://github.com",
        }
        for key in list(run_env):
            if key.startswith("CPP_PR_"):
                run_env.pop(key)

        result = subprocess.run(
            ["bash", "-c", runtime],
            cwd=work,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        ref_rev = _git(
            work, env, "rev-parse", "--verify", f"refs/remotes/origin/{default_branch}", check=False,
        )
        ref_present = ref_rev.returncode == 0
        ref_sha = ref_rev.stdout.strip() if ref_present else ""

    out = result.stdout
    expect = case["expect"]
    if expect == "ready":
        need_ref = case["cpp_era"] == "post-2147"
        if result.returncode == 0 and "CPP_COUNTER_MODEL_ENROLMENT: ok" in out:
            if not need_ref or (ref_present and ref_sha == expected_default_sha):
                print(PREFIX + "ready")
                return 0
            print(PREFIX + "malformed evidence")
            print(out)
            print(result.stderr, file=sys.stderr)
            return 3
        if result.returncode == 1 and "CPP_COUNTER_MODEL_ENROLMENT: fail" in out:
            print(PREFIX + "refused")
            return 1
    elif expect == "refused":
        if result.returncode == 1 and "CPP_COUNTER_MODEL_ENROLMENT: fail" in out:
            if ref_sha == expected_default_sha:
                print(PREFIX + "refused")
                return 1
            print(PREFIX + "malformed evidence")
            print(out)
            print(result.stderr, file=sys.stderr)
            return 3
        if result.returncode == 0 and "CPP_COUNTER_MODEL_ENROLMENT: ok" in out:
            print(PREFIX + "missed boundary")
            return 0
    elif expect == "unknown":
        if (
            result.returncode == 5
            and "CPP_COUNTER_MODEL_ENROLMENT: unknown (consumer default branch fetch failed;" in out
        ):
            print(PREFIX + "unknown")
            return 5
        if result.returncode == 0 and "CPP_COUNTER_MODEL_ENROLMENT: ok" in out:
            print(PREFIX + "missed boundary")
            return 0
        if result.returncode == 1 and "CPP_COUNTER_MODEL_ENROLMENT: fail" in out:
            print(PREFIX + "refused")
            return 1

    print(PREFIX + "malformed evidence")
    print(out)
    print(result.stderr, file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
