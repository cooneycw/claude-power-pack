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


def _is_writable_dir(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    try:
        probe = tempfile.mkdtemp(prefix="cmc-probe-", dir=path)
    except OSError:
        return False
    try:
        os.rmdir(probe)
    except OSError:
        shutil.rmtree(probe, ignore_errors=True)
    return True


def _effective_temp_root() -> tuple[str | None, str]:
    """Return ``(effective_dir, source)`` matching tempfile's search order."""
    raw_tmpdir = os.environ.get("TMPDIR")
    if raw_tmpdir and _is_writable_dir(raw_tmpdir):
        return raw_tmpdir, "tmpdir"
    for var in ("TEMP", "TMP"):
        candidate = os.environ.get(var)
        if candidate and _is_writable_dir(candidate):
            return candidate, "env_or_system"
    for candidate in ("/tmp", "/var/tmp", "/usr/tmp"):
        if _is_writable_dir(candidate):
            return candidate, "env_or_system"
    cwd = os.getcwd()
    if _is_writable_dir(cwd):
        return cwd, "cwd"
    return None, "none"


def _resolve_socket_tmpdir(stack: contextlib.ExitStack) -> tuple[str | None, bool]:
    """Return ``(tmpdir_override_or_none, ok)`` for the coordinator's AF_UNIX socket.

    Keeps a usable absolute short caller TMPDIR unchanged (returning ``(None, True)``)
    so outer gate-tmp roots and absolute symlink spellings remain authoritative.
    Resolves a usable relative short caller TMPDIR against the launch directory so
    the deeper linked-worktree child cannot turn it into an overlong socket path.
    When TMPDIR is unset or unusable, budgets the effective temp root (TEMP/TMP/system
    fallback) and pins it if short, or allocates a private 0700 short directory cleaned
    up on *stack* exit when the effective root exceeds the AF_UNIX budget. Returns
    ``(None, False)`` if no writable AF_UNIX-safe temp directory exists.
    """
    raw_tmpdir = os.environ.get("TMPDIR")
    effective, source = _effective_temp_root()
    if effective is not None:
        resolved = os.path.abspath(effective)
        if _fits_af_unix(resolved):
            if source == "tmpdir" and os.path.isabs(effective):
                return None, True
            if source == "env_or_system" and not raw_tmpdir and os.path.isabs(effective):
                return None, True
            return resolved, True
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


def _stage_py_bin(work: Path, stack: contextlib.ExitStack) -> Path | None:
    """Create a private 0700 directory containing only a ``python3`` symlink.

    Uses ``work / "pybin"`` when *work* contains no ``os.pathsep``; otherwise
    stages a private 0700 fallback directory cleaned up on *stack* exit so a
    colon-containing TMPDIR never splits into unintended PATH entries.
    """
    if os.pathsep not in str(work):
        py_bin = work / "pybin"
        py_bin.mkdir(mode=0o700)
        os.chmod(py_bin, 0o700)
        os.symlink(os.path.abspath(sys.executable), py_bin / "python3")
        return py_bin
    for base in _SHORT_TMP_CANDIDATES:
        if not base or os.pathsep in base or not os.path.isdir(base):
            continue
        try:
            py_dir = tempfile.mkdtemp(prefix="cmc-py-", dir=base)
        except OSError:
            continue
        try:
            if os.pathsep in py_dir:
                shutil.rmtree(py_dir, ignore_errors=True)
                continue
            os.chmod(py_dir, 0o700)
            py_bin = Path(py_dir)
            os.symlink(os.path.abspath(sys.executable), py_bin / "python3")
        except OSError:
            shutil.rmtree(py_dir, ignore_errors=True)
            continue
        stack.callback(shutil.rmtree, py_dir, True)
        return py_bin
    return None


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
        work_parent = short_tmpdir
        if work_parent is None:
            raw_tmpdir = os.environ.get("TMPDIR")
            if raw_tmpdir and os.path.isdir(raw_tmpdir):
                work_parent = raw_tmpdir
        try:
            work_raw = stack.enter_context(
                tempfile.TemporaryDirectory(prefix="merge-coordination-control-", dir=work_parent)
            )
        except OSError:
            print("MERGE_COORDINATION_CONTROL: unavailable (cannot create control workspace)")
            return 3
        work = Path(os.path.abspath(work_raw))
        scripts = work / "driver/scripts"
        scripts.mkdir(parents=True)
        for name in ("gh-pr-merge.sh", "coordination-admission.sh"):
            shutil.copyfile(ROOT / "scripts" / name, scripts / name)
        shutil.copyfile(gate, scripts / "gh-pr-merge-coordination.py")
        home = work / "home"
        xdg = work / "xdg"
        for directory in (home, xdg):
            directory.mkdir(mode=0o700)
            os.chmod(directory, 0o700)
        py_bin = _stage_py_bin(work, stack)
        if py_bin is None:
            print("MERGE_COORDINATION_CONTROL: unavailable (no PATH-safe directory for python3 pin)")
            return 3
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
