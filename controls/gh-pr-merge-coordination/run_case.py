"""Real merger with a candidate coordinator and fixture-owned fake commands."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# scripts/gh-pr-merge-coordination.py binds an AF_UNIX socket at
# `<TMPDIR>/cpp-merge-XXXXXXXX/rpc` (+23 bytes). Linux sun_path is 108 bytes
# (107 usable + NUL) and macOS is 104 bytes (103 usable + NUL), so a TMPDIR
# longer than (_AF_UNIX_USABLE_BYTES - _SOCKET_SUFFIX_BYTES) fails bind with
# OSError ("AF_UNIX path too long") before the merger runs.
_SOCKET_SUFFIX_BYTES = len(b"/cpp-merge-xxxxxxxx/rpc")
_AF_UNIX_USABLE_BYTES = 103 if sys.platform == "darwin" else 107
_MAX_SOCKET_TMPDIR_BYTES = _AF_UNIX_USABLE_BYTES - _SOCKET_SUFFIX_BYTES
_SHORT_TMP_CANDIDATES = ("/tmp", "/var/tmp")


def _fits_af_unix(path: str) -> bool:
    normalized = os.path.abspath(path).rstrip("/") or "/"
    return len(os.fsencode(normalized)) <= _MAX_SOCKET_TMPDIR_BYTES


def _resolve_socket_tmpdir(stack: contextlib.ExitStack) -> tuple[str | None, bool]:
    """Return ``(tmpdir_override_or_none, ok)`` for the coordinator's AF_UNIX socket.

    Keeps an absolute short caller TMPDIR unchanged (returning ``(None, True)``)
    so outer gate-tmp roots and absolute symlink spellings remain authoritative.
    Resolves a relative short caller TMPDIR against the launch directory so the
    deeper linked-worktree child cannot turn it into an overlong socket path.
    When the inherited temp root exceeds the AF_UNIX budget, allocates a private
    0700 short directory cleaned up on *stack* exit; returns ``(None, False)``
    if no writable short parent exists.
    """
    raw = os.environ.get("TMPDIR")
    current = raw or tempfile.gettempdir()
    resolved = os.path.abspath(current)
    if _fits_af_unix(resolved):
        if raw and not os.path.isabs(raw):
            return resolved, True
        return None, True
    for base in _SHORT_TMP_CANDIDATES:
        if not base or not os.path.isdir(base):
            continue
        try:
            short_dir = tempfile.mkdtemp(prefix="cmc-", dir=base)
        except OSError:
            continue
        try:
            os.chmod(short_dir, 0o700)
            if not _fits_af_unix(short_dir):
                shutil.rmtree(short_dir, ignore_errors=True)
                continue
        except OSError:
            shutil.rmtree(short_dir, ignore_errors=True)
            continue
        stack.callback(shutil.rmtree, short_dir, True)
        return short_dir, True
    return None, False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if shutil.which("bash") is None or not sys.executable or not os.access(sys.executable, os.X_OK):
        print("MERGE_COORDINATION_CONTROL: unavailable (runtime)")
        return 3
    try:
        from tests import gh_pr_merge_fixture as merge
        from tests.gh_pr_merge_fixture import fake_lock
    except ImportError:
        print("MERGE_COORDINATION_CONTROL: unavailable (test harness)")
        return 3
    gate, case = map(Path, argv)
    condition = json.loads((case / "input.json").read_text())["scenario"]
    assert condition in {"success", "unavailable", "begin-unavailable"}
    with contextlib.ExitStack() as stack:
        short_tmpdir, tmp_ok = _resolve_socket_tmpdir(stack)
        if not tmp_ok:
            print("MERGE_COORDINATION_CONTROL: unavailable (no writable AF_UNIX-safe TMPDIR)")
            return 3
        work = Path(
            os.path.abspath(stack.enter_context(tempfile.TemporaryDirectory(prefix="merge-coordination-control-")))
        )
        scripts = work / "driver/scripts"
        scripts.mkdir(parents=True)
        for name in ("gh-pr-merge.sh", "coordination-admission.sh"):
            shutil.copyfile(ROOT / "scripts" / name, scripts / name)
        shutil.copyfile(gate, scripts / "gh-pr-merge-coordination.py")
        home = work / "home"
        xdg = work / "xdg"
        py_bin = work / "pybin"
        for directory in (home, xdg, py_bin):
            directory.mkdir(mode=0o700)
            os.chmod(directory, 0o700)
        os.symlink(os.path.abspath(sys.executable), py_bin / "python3")
        host_path = os.environ.get("PATH", "")
        pinned_path = f"{py_bin}{os.pathsep}{host_path}" if host_path else str(py_bin)

        stubs = merge._make_stubs(work, merge_commit="a" * 40)
        extra = fake_lock(work, stubs["_call_log"], condition)
        extra.update(
            CPP_KYLE_COORDINATION_ADMISSION="1",
            CLAUDE_PLUGIN_ROOT=str(ROOT),
            HOME=str(home),
            XDG_CONFIG_HOME=str(xdg),
            PYTHONNOUSERSITE="1",
            PATH=pinned_path,
        )
        if short_tmpdir is not None:
            extra["TMPDIR"] = short_tmpdir
        if condition != "success":
            probe = {**os.environ, **extra, "MERGE_LOCK_LOG": str(work / "precondition.log")}
            probe.pop("MERGE_LOCK_STATE", None)
            action = (
                ["acquire", "main-merge"]
                if condition == "unavailable"
                else ["begin-merge", "main-merge", "--repo", "cooneycw/claude-power-pack", "--pr", "42"]
            )
            result = subprocess.run(
                [extra["CPP_KYLE_LOCK_BIN"], *action], env=probe, capture_output=True, text=True, check=False
            )
            assert result.returncode == 75, "negative authority condition was not planted"
        merge.SCRIPT = scripts / "gh-pr-merge.sh"
        result = merge._run(merge._linked_worktree(work), stubs, "42", "issue-2021", extra_env=extra)
        calls = merge._calls(stubs)
        merged = any(line.startswith("gh pr merge") for line in calls)
        expected_action = {"unavailable": "acquire", "begin-unavailable": "begin-merge"}.get(condition)
        lock_consulted = (
            any(line.startswith(f'lock ["{expected_action}",') for line in calls)
            if expected_action is not None
            else any(line.startswith("lock ") for line in calls)
        )
        if result.returncode == 75 and not merged:
            if condition != "success" and not lock_consulted:
                print("MERGE_COORDINATION_CONTROL: unavailable (coordinator exited before consulting authority)")
                return 3
            print("MERGE_COORDINATION_CONTROL: refused before merge")
            return 1
        if result.returncode == 0 and merged:
            print("MERGE_COORDINATION_CONTROL: merged")
            return 0
        # A nonzero after a remote merge is NOT a successful pre-merge refusal.
        if merged:
            print("MERGE_COORDINATION_CONTROL: merged without a confirmed barrier")
            return 0
        print("MERGE_COORDINATION_CONTROL: unavailable (unrecognized outcome)")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
