"""Real merger with a candidate coordinator and fixture-owned fake commands."""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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
_SYS_TGKILL = {"x86_64": 234, "aarch64": 131}
_INTERRUPT_WAIT_TIMEOUT_SECONDS = 8.0
_INTERRUPT_DISCOVERY_TIMEOUT_SECONDS = 2.0
_INTERRUPT_PROMPT_BOUND_SECONDS = 2.0


def _tgkill_interface():
    """Return ``(libc, tgkill_fn, sys_nr)`` when Linux secondary-thread delivery works, else None."""
    if not Path("/proc/self/task").is_dir():
        return None
    libc = ctypes.CDLL(None, use_errno=True)
    tgkill_fn = getattr(libc, "tgkill", None)
    sys_nr = _SYS_TGKILL.get(platform.machine())
    if tgkill_fn is None and sys_nr is None:
        return None
    return libc, tgkill_fn, sys_nr


def _signal_secondary_thread(pid: int, signum: signal.Signals) -> tuple[bool, float | None, str]:
    """Discover a secondary TID first, then timestamp around strict Linux tgkill delivery."""
    iface = _tgkill_interface()
    if iface is None:
        return False, None, "secondary-thread tgkill unavailable on this platform"
    libc, tgkill_fn, sys_nr = iface
    task_dir = Path(f"/proc/{pid}/task")
    deadline = time.monotonic() + _INTERRUPT_DISCOVERY_TIMEOUT_SECONDS
    target_tid: int | None = None
    while time.monotonic() < deadline:
        if not task_dir.is_dir():
            return False, None, f"coordinator {pid} exited before secondary-thread delivery"
        tids = [int(e.name) for e in task_dir.iterdir() if e.name.isdigit() and int(e.name) != pid]
        if tids:
            target_tid = tids[0]
            break
        time.sleep(0.01)
    if target_tid is None:
        return False, None, f"no secondary thread discovered for {pid} within {_INTERRUPT_DISCOVERY_TIMEOUT_SECONDS:g}s"
    kill_started = time.monotonic()
    if tgkill_fn is not None:
        rc = tgkill_fn(ctypes.c_int(pid), ctypes.c_int(target_tid), ctypes.c_int(int(signum)))
    else:
        rc = libc.syscall(
            ctypes.c_long(sys_nr), ctypes.c_int(pid), ctypes.c_int(target_tid), ctypes.c_int(int(signum))
        )
    if rc == 0:
        return True, kill_started, ""
    return False, None, f"tgkill({pid}, {target_tid}, {signum.name}) failed errno={ctypes.get_errno()}"


def _wrap_lock_for_release_timestamp(extra: dict[str, str], work: Path) -> Path:
    """Record monotonic timestamp of fake-lock release without changing lock semantics."""
    orig_lock = extra["CPP_KYLE_LOCK_BIN"]
    released_at = Path(str(extra["MERGE_LOCK_LOG"]) + ".released_at")
    wrapper = work / "timed-lock.py"
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, subprocess, sys, time\n"
        f"orig = {orig_lock!r}\n"
        f"released_at = pathlib.Path({str(released_at)!r})\n"
        "if len(sys.argv) <= 1 or sys.argv[1] != 'release':\n"
        "    os.execv(orig, [orig, *sys.argv[1:]])\n"
        "proc = subprocess.run([orig, *sys.argv[1:]], check=False)\n"
        "if proc.returncode == 0:\n"
        "    released_at.write_text(f'{time.monotonic():.6f}', encoding='utf-8')\n"
        "raise SystemExit(proc.returncode)\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    extra["CPP_KYLE_LOCK_BIN"] = str(wrapper)
    return released_at


def _wrap_gh_for_interrupt_case(stubs: dict, work: Path) -> tuple[Path, Path, Path, Path]:
    """Block fake `gh pr merge` only when a coordinator acquired a lease (leaving blind anchors to merge)."""
    binary = Path(stubs["GH_PR_MERGE_GH"])
    original = binary.with_name("gh-original")
    binary.rename(original)
    pid_file = Path(str(stubs["_call_log"]) + ".coordinator.pid")
    active = Path(str(stubs["_call_log"]) + ".active")
    timed_out = Path(str(stubs["_call_log"]) + ".timed_out")
    stopped_at = Path(str(stubs["_call_log"]) + ".stopped_at")
    wait_script = binary.with_name("gh-wait.py")
    wait_script.write_text(
        "import os, pathlib, signal, subprocess, sys, time\n"
        f"original = {str(original)!r}\n"
        f"call_log = pathlib.Path({str(stubs['_call_log'])!r})\n"
        f"pid_file = pathlib.Path({str(pid_file)!r})\n"
        f"active = pathlib.Path({str(active)!r})\n"
        f"timed_out = pathlib.Path({str(timed_out)!r})\n"
        f"stopped_at = pathlib.Path({str(stopped_at)!r})\n"
        f"timeout = {_INTERRUPT_WAIT_TIMEOUT_SECONDS!r}\n"
        "argv = sys.argv[1:]\n"
        "if len(argv) >= 2 and argv[0] == 'pr' and argv[1] == 'merge' and pid_file.exists():\n"
        "    def _on_signal(signum, _frame):\n"
        "        raise SystemExit(128 + signum)\n"
        "    signal.signal(signal.SIGTERM, _on_signal)\n"
        "    signal.signal(signal.SIGINT, _on_signal)\n"
        "    try:\n"
        "        with call_log.open('a', encoding='utf-8') as stream:\n"
        "            stream.write('event merge-wait-entered\\n')\n"
        "        tmp = active.with_name(active.name + '.tmp')\n"
        "        tmp.write_text('', encoding='utf-8')\n"
        "        tmp.replace(active)\n"
        "        deadline = time.monotonic() + timeout\n"
        "        while time.monotonic() < deadline:\n"
        "            time.sleep(0.01)\n"
        "        timed_out.write_text('', encoding='utf-8')\n"
        "        raise SystemExit(1)\n"
        "    finally:\n"
        "        stopped_at.write_text(f'{time.monotonic():.6f}', encoding='utf-8')\n"
        "        with call_log.open('a', encoding='utf-8') as stream:\n"
        "            stream.write('event merge-wait-exited\\n')\n"
        "        active.unlink(missing_ok=True)\n"
        "os.execv(original, [original, *argv])\n",
        encoding="utf-8",
    )
    binary.write_text(
        f"#!/usr/bin/env bash\nexec {shlex.quote(sys.executable)} {shlex.quote(str(wait_script))} \"$@\"\n",
        encoding="utf-8",
    )
    binary.chmod(0o755)
    return pid_file, active, timed_out, stopped_at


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
    assert condition in {"success", "unavailable", "begin-unavailable", "interrupt-during-merge"}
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

        lock_scenario = "success" if condition == "interrupt-during-merge" else condition
        stubs = merge._make_stubs(work, merge_commit="a" * 40)
        extra = fake_lock(work, stubs["_call_log"], lock_scenario)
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
        if condition in {"unavailable", "begin-unavailable"}:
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
        if condition == "interrupt-during-merge":
            if _tgkill_interface() is None:
                print("MERGE_COORDINATION_CONTROL: unavailable (secondary-thread tgkill unavailable)")
                return 3
            extra["CPP_KYLE_MERGE_RENEW_SECONDS"] = "0.01"
            released_at = _wrap_lock_for_release_timestamp(extra, work)
            pid_file, active, timed_out, stopped_at = _wrap_gh_for_interrupt_case(stubs, work)
            cwd = merge._linked_worktree(work)
            record = cwd / ".claude/cicd.yml"
            if not record.exists():
                record.parent.mkdir(exist_ok=True)
                record.write_text("pipeline:\n  providers: [woodpecker]\n", encoding="utf-8")
            flag = cwd / "coordination-flag"
            flag.write_text("on\n", encoding="utf-8")
            proc_env = os.environ.copy()
            for var in (
                "CPP_KYLE_COORDINATION_ADMISSION",
                "CPP_GH_MERGE_SOCKET",
                "CPP_GH_MERGE_CHILD",
                "CPP_KYLE_MERGE_RENEW_SECONDS",
                "CPP_KYLE_MERGE_CI_POLL_SECONDS",
                "CPP_KYLE_MERGE_CI_WAIT_SECONDS",
                "GH_PR_MERGE_STRICT_DELETIONS",
                "WOODPECKER_API_TOKEN",
                "WOODPECKER_SERVER",
            ):
                proc_env.pop(var, None)
            proc_env.update(
                GH_PR_MERGE_POLL_DELAY="0",
                GH_PR_MERGE_CONFLICT_SETTLE="0",
                GH_PR_MERGE_POLL_ATTEMPTS="5",
                GH_PR_MERGE_BASE_RETRY_DELAY="0",
                GH_PR_MERGE_CHECK_DELAY="0",
                GH_PR_MERGE_CHECK_ATTEMPTS="3",
                GH_PR_MERGE_QUEUE_WAIT_DELAY="0",
                GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS="3",
            )
            proc_env.update(extra)
            # Isolate child TMPDIR in a short stack-cleaned subdir so a SIGTERM'd
            # gh-pr-merge.sh never leaves an orphaned mktemp file in caller TMPDIR.
            run_tmp_parent = (
                work_parent
                if work_parent and _fits_af_unix(os.path.join(work_parent, "cmr-xxxxxxxx"))
                else None
            )
            if run_tmp_parent is None:
                for base in _SHORT_TMP_CANDIDATES:
                    if os.path.isdir(base) and _is_writable_dir(base):
                        run_tmp_parent = base
                        break
            run_tmp = tempfile.mkdtemp(prefix="cmr-", dir=run_tmp_parent)
            os.chmod(run_tmp, 0o700)
            stack.callback(shutil.rmtree, run_tmp, True)
            proc_env["TMPDIR"] = run_tmp
            proc_env["CPP_COORDINATION_ADMISSION_FILE"] = str(flag)
            proc_env.pop("CPP_KYLE_COORDINATION_ADMISSION", None)
            proc_env["GH_PR_MERGE_GH"] = stubs["GH_PR_MERGE_GH"]
            proc_env["GH_PR_MERGE_GIT"] = stubs["GH_PR_MERGE_GIT"]
            proc_env["GH_PR_MERGE_CURL"] = stubs["GH_PR_MERGE_CURL"]
            proc = subprocess.Popen(
                ["bash", str(scripts / "gh-pr-merge.sh"), "42", "issue-2021"],
                cwd=cwd,
                env=proc_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            kill_started: float | None = None
            signalled = False
            signal_attempted = False
            signal_err = ""
            stalled_before_ready = False
            try:
                ready_deadline = time.monotonic() + 30.0
                while not active.exists() and proc.poll() is None and time.monotonic() < ready_deadline:
                    time.sleep(0.01)
                if active.exists() and pid_file.exists():
                    coordinator_pid = int(pid_file.read_text(encoding="utf-8").strip())
                    signal_attempted = True
                    signalled, kill_started, signal_err = _signal_secondary_thread(coordinator_pid, signal.SIGINT)
                    if signalled:
                        proc.communicate(timeout=30)
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.communicate(timeout=10)
                elif proc.poll() is None:
                    stalled_before_ready = True
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.communicate(timeout=10)
                else:
                    proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate(timeout=10)
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.communicate(timeout=10)
            if signal_attempted and not signalled:
                print(f"MERGE_COORDINATION_CONTROL: unavailable ({signal_err})")
                return 3
            if stalled_before_ready:
                print("MERGE_COORDINATION_CONTROL: unavailable (child never became ready within 30s)")
                return 3
            calls = merge._calls(stubs)
            merged = any(line.startswith("gh pr merge") for line in calls)
            # A late failure after any remote merge is still a missed refusal, never unavailable.
            if merged:
                print("MERGE_COORDINATION_CONTROL: merged")
                return 0
            entered_idx = next((i for i, line in enumerate(calls) if line == "event merge-wait-entered"), None)
            exited_idx = next((i for i, line in enumerate(calls) if line == "event merge-wait-exited"), None)
            release_idx = next((i for i, line in enumerate(calls) if line.startswith('lock ["release",')), None)
            record_merge = any(line.startswith('lock ["record-merge",') for line in calls)
            child_stop_elapsed: float | None = None
            if kill_started is not None and stopped_at.exists():
                child_stop_elapsed = float(stopped_at.read_text(encoding="utf-8").strip()) - kill_started
            release_elapsed: float | None = None
            if kill_started is not None and released_at.exists():
                release_elapsed = float(released_at.read_text(encoding="utf-8").strip()) - kill_started
            if child_stop_elapsed is not None and child_stop_elapsed < 0.0:
                print("MERGE_COORDINATION_CONTROL: unavailable (child stopped before signal delivery)")
                return 3
            ordered_release = (
                entered_idx is not None
                and exited_idx is not None
                and release_idx is not None
                and entered_idx < exited_idx < release_idx
            )
            if (
                signalled
                and child_stop_elapsed is not None
                and release_elapsed is not None
                and 0.0 <= child_stop_elapsed < _INTERRUPT_PROMPT_BOUND_SECONDS
                and 0.0 <= release_elapsed < _INTERRUPT_PROMPT_BOUND_SECONDS
                and not timed_out.exists()
                and proc.returncode == 75
                and not merged
                and not record_merge
                and ordered_release
            ):
                print("MERGE_COORDINATION_CONTROL: refused before merge")
                return 1
            if signalled and (
                timed_out.exists()
                or (child_stop_elapsed is not None and child_stop_elapsed >= _INTERRUPT_PROMPT_BOUND_SECONDS)
                or (release_elapsed is not None and release_elapsed >= _INTERRUPT_PROMPT_BOUND_SECONDS)
            ):
                print(
                    f"interrupt_starved timed_out={timed_out.exists()} "
                    f"child_stop_elapsed={child_stop_elapsed} release_elapsed={release_elapsed}",
                    file=sys.stderr,
                )
                print("MERGE_COORDINATION_CONTROL: interrupt starved (lease held past bound)")
                return 0
            print(
                f"MERGE_COORDINATION_CONTROL: unavailable (unrecognized interrupt outcome rc={proc.returncode})",
            )
            return 3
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
