"""Exercise the real merge helper with fake GH and fake lease transcripts."""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from tests import test_gh_pr_merge as merge
from tests.gh_pr_merge_fixture import fake_lock

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("python3") is None,
    reason="real merge helper needs bash and python3",
)
COORDINATOR = merge.ROOT / "scripts" / "gh-pr-merge-coordination.py"
SQUASH = "a" * 40
_CHILD_READY_TIMEOUT_SECONDS = 60.0
_CHILD_EXIT_TIMEOUT_SECONDS = 30.0
_SYS_TGKILL = {"x86_64": 234, "aarch64": 131}


def _wait_for_child_ready(
    proc: subprocess.Popen[str],
    ready: Path,
    *,
    timeout: float = _CHILD_READY_TIMEOUT_SECONDS,
    poll_interval: float = 0.01,
) -> None:
    """Wait for a fixture child's readiness marker without masking crashes or stalls (#2228)."""
    deadline = time.monotonic() + timeout
    while not ready.exists():
        if proc.poll() is not None:
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            tail = (err or out).strip()[-400:]
            raise AssertionError(
                f"child exited (rc={proc.returncode}) before becoming ready ({ready.name}); output tail: {tail!r}"
            )
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"child never became ready within {timeout:g}s ({ready.name}) while still running"
            )
        time.sleep(poll_interval)


def _coordinator_sigkill_fallback_seconds() -> float:
    source = COORDINATOR.read_text(encoding="utf-8")
    matches = re.findall(r"threading\.Timer\((\d+(?:\.\d+)?),\s*force_stop\)", source)
    assert len(matches) == 1, f"expected 1 force_stop Timer in {COORDINATOR.name}, found {matches!r}"
    return float(matches[0])


def _coordinator_wait_poll_seconds(*, default: float | None = None) -> float:
    source = COORDINATOR.read_text(encoding="utf-8")
    matches = re.findall(r"^_CHILD_WAIT_POLL_SECONDS\s*=\s*(\d+(?:\.\d+)?)", source, re.M)
    if len(matches) == 1:
        return float(matches[0])
    if default is not None:
        return default
    raise AssertionError(f"expected 1 _CHILD_WAIT_POLL_SECONDS in {COORDINATOR.name}, found {matches!r}")


def _require_tgkill():
    """Return ``(libc, tgkill_fn, sys_nr)`` or skip before spawning any fixture subprocess."""
    if not Path("/proc/self/task").is_dir():
        pytest.skip("requires Linux /proc/<pid>/task to target a secondary thread")
    libc = ctypes.CDLL(None, use_errno=True)
    tgkill_fn = getattr(libc, "tgkill", None)
    sys_nr = _SYS_TGKILL.get(platform.machine())
    if tgkill_fn is None and sys_nr is None:
        pytest.skip("requires libc.tgkill or known Linux SYS_tgkill")
    return libc, tgkill_fn, sys_nr


def _send_signal_to_secondary_thread(pid: int, signum: signal.Signals, *, timeout: float = 2.0) -> tuple[int, float]:
    """Discover a secondary TID first, then timestamp immediately around Linux tgkill (#2228)."""
    libc, tgkill_fn, sys_nr = _require_tgkill()
    task_dir = Path(f"/proc/{pid}/task")
    deadline = time.monotonic() + timeout
    secondary_tid: int | None = None
    while time.monotonic() < deadline:
        tids = [int(entry.name) for entry in task_dir.iterdir() if entry.name.isdigit() and int(entry.name) != pid]
        if tids:
            secondary_tid = tids[0]
            break
        time.sleep(0.01)
    assert secondary_tid is not None, f"coordinator {pid} had no secondary thread within {timeout:g}s"
    kill_started = time.monotonic()
    if tgkill_fn is not None:
        rc = tgkill_fn(ctypes.c_int(pid), ctypes.c_int(secondary_tid), ctypes.c_int(int(signum)))
    else:
        rc = libc.syscall(
            ctypes.c_long(sys_nr), ctypes.c_int(pid), ctypes.c_int(secondary_tid), ctypes.c_int(int(signum))
        )
    assert rc == 0, f"tgkill({pid}, {secondary_tid}, {signum}) failed with errno={ctypes.get_errno()}"
    return secondary_tid, kill_started


def assert_exit_marker(result):
    lines = result.stderr.splitlines()
    marker = f"GH_PR_MERGE_EXIT={result.returncode}"
    assert [line for line in lines if line.startswith("GH_PR_MERGE_EXIT=")] == [marker], result.stderr
    assert lines[-1] == marker, result.stderr
    assert "GH_PR_MERGE_EXIT=" not in result.stdout


def invoke(
    tmp_path,
    scenario="success",
    on=True,
    outcomes=None,
    merge_wait=None,
    merge_wait_timeout=10.0,
    already=False,
    flip_admission=False,
    repo="cooneycw/claude-power-pack",
):
    stubs = merge._make_stubs(
        tmp_path,
        merge_commit=SQUASH,
        merge_outcomes=outcomes,
        pr_state_before="MERGED" if already else "OPEN",
        repo_full=repo,
    )
    extra = fake_lock(tmp_path, stubs["_call_log"], scenario)
    extra["CLAUDE_PLUGIN_ROOT"] = str(merge.ROOT)
    extra["CPP_KYLE_COORDINATION_ADMISSION"] = "1" if on else "0"
    if flip_admission:
        binary = Path(stubs["GH_PR_MERGE_GH"])
        original = binary.with_name("gh-original")
        binary.rename(original)
        binary.write_text(
            '#!/usr/bin/env bash\nif [[ "$1 $2" == "pr merge" ]]; then\n'
            + 'printf "off\\n" > "$CPP_COORDINATION_ADMISSION_FILE"\nfi\nexec '
            + shlex.quote(str(original))
            + ' "$@"\n'
        )
        binary.chmod(0o755)
    if merge_wait is not None:
        if merge_wait not in ("heartbeats", "signal"):
            raise ValueError(f"unsupported merge_wait: {merge_wait!r}")
        binary = Path(stubs["GH_PR_MERGE_GH"])
        original = binary.with_name("gh-original")
        binary.rename(original)
        active = str(stubs["_call_log"]) + ".active"
        timed_out = str(stubs["_call_log"]) + ".timed_out"
        wait_seconds_file = str(stubs["_call_log"]) + ".wait_seconds"
        stopped_at_file = str(stubs["_call_log"]) + ".stopped_at"
        assert not Path(active).exists()
        wait_script = binary.with_name("gh-wait.py")
        wait_script.write_text(
            "import os, pathlib, signal, subprocess, sys, time\n"
            f"original = {str(original)!r}\n"
            f"active = pathlib.Path({active!r})\n"
            f"timed_out = pathlib.Path({timed_out!r})\n"
            f"wait_seconds_file = pathlib.Path({wait_seconds_file!r})\n"
            f"stopped_at_file = pathlib.Path({stopped_at_file!r})\n"
            f"call_log = pathlib.Path({str(stubs['_call_log'])!r})\n"
            f"mode = {merge_wait!r}\n"
            f"timeout = {float(merge_wait_timeout)!r}\n"
            "argv = sys.argv[1:]\n"
            "if (\n"
            "    timed_out.exists()\n"
            "    and len(argv) >= 2\n"
            "    and argv[0] == 'pr'\n"
            "    and argv[1] == 'view'\n"
            "    and 'state' in argv\n"
            "):\n"
            "    print('OPEN')\n"
            "    raise SystemExit(0)\n"
            "if len(argv) >= 2 and argv[0] == 'pr' and argv[1] == 'merge':\n"
            "    def _on_signal(signum, _frame):\n"
            "        raise SystemExit(128 + signum)\n"
            "    signal.signal(signal.SIGTERM, _on_signal)\n"
            "    signal.signal(signal.SIGINT, _on_signal)\n"
            "    baseline = (\n"
            "        call_log.read_text(encoding='utf-8').splitlines().count('event heartbeat-during-merge')\n"
            "        if call_log.exists()\n"
            "        else 0\n"
            "    )\n"
            "    wait_started = time.monotonic()\n"
            "    try:\n"
            "        with call_log.open('a', encoding='utf-8') as stream:\n"
            "            stream.write('event merge-wait-entered\\n')\n"
            "        active_tmp = active.with_name(active.name + '.tmp')\n"
            "        active_tmp.write_text('', encoding='utf-8')\n"
            "        active_tmp.replace(active)\n"
            "        deadline = wait_started + timeout\n"
            "        if mode == 'heartbeats':\n"
            "            while True:\n"
            "                lines = call_log.read_text(encoding='utf-8').splitlines() if call_log.exists() else []\n"
            "                seen = lines.count('event heartbeat-during-merge') - baseline\n"
            "                if seen >= 2:\n"
            "                    break\n"
            "                if time.monotonic() >= deadline:\n"
            "                    timed_out.write_text('', encoding='utf-8')\n"
            "                    print(\n"
            "                        f'stub gh pr merge timed out after {timeout}s waiting for 2 heartbeats '\n"
            "                        f'(saw {seen})',\n"
            "                        file=sys.stderr,\n"
            "                        flush=True,\n"
            "                    )\n"
            "                    raise SystemExit(1)\n"
            "                time.sleep(0.01)\n"
            "        else:\n"
            "            while time.monotonic() < deadline:\n"
            "                time.sleep(0.01)\n"
            "            timed_out.write_text('', encoding='utf-8')\n"
            "            print(\n"
            "                f'stub gh pr merge timed out after {timeout}s waiting for signal',\n"
            "                file=sys.stderr,\n"
            "                flush=True,\n"
            "            )\n"
            "            raise SystemExit(1)\n"
            "        proc = subprocess.run([original, *argv], check=False)\n"
            "        raise SystemExit(proc.returncode)\n"
            "    finally:\n"
            "        stopped_at_file.write_text(f'{time.monotonic():.6f}', encoding='utf-8')\n"
            "        wait_seconds_file.write_text(f'{time.monotonic() - wait_started:.6f}', encoding='utf-8')\n"
            "        with call_log.open('a', encoding='utf-8') as stream:\n"
            "            stream.write('event merge-wait-exited\\n')\n"
            "        active.unlink(missing_ok=True)\n"
            "os.execv(original, [original, *argv])\n",
            encoding="utf-8",
        )
        binary.write_text(
            "#!/usr/bin/env bash\n"
            f"exec {shlex.quote(sys.executable)} {shlex.quote(str(wait_script))} \"$@\"\n",
            encoding="utf-8",
        )
        binary.chmod(0o755)
        extra["CPP_KYLE_MERGE_RENEW_SECONDS"] = "0.01"
    result = merge._run(merge._linked_worktree(tmp_path), stubs, "42", "issue-2021", extra_env=extra)
    assert_exit_marker(result)
    return result, merge._calls(stubs)


def actions(calls):
    return [
        (json.loads(row[5:])[0] if row.startswith("lock ") else "merge")
        for row in calls
        if row.startswith("lock ") or row.startswith("gh pr merge")
    ]


def assert_barrier_order(calls):
    observed = actions(calls)
    required = ["acquire", "begin-merge", "merge", "record-merge", "ci", "release"]
    assert all(item in observed for item in required), observed
    assert [observed.index(item) for item in required] == sorted(observed.index(item) for item in required)
    assert observed.count("begin-merge") == observed.count("record-merge") == observed.count("release") == 1


@pytest.fixture
def coordinator_module():
    spec = importlib.util.spec_from_file_location("merge_coordinator", COORDINATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def socket_root(monkeypatch):
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        monkeypatch.setenv("TMPDIR", root)
        yield Path(root)
        assert not list(Path(root).glob("cpp-merge-*"))


@pytest.mark.parametrize(("platform", "boundary"), [("linux", 84), ("darwin", 80)])
def test_generated_socket_path_budget(coordinator_module, monkeypatch, socket_root, platform, boundary):
    monkeypatch.setattr(sys, "platform", platform)
    for size in (boundary, boundary + 1):
        prefix = str(socket_root / "é")
        root = Path(prefix + "x" * (size - len(os.fsencode(prefix))))
        root.mkdir()
        with tempfile.TemporaryDirectory(prefix="cpp-merge-", dir=root) as directory:
            path = os.path.join(directory, "rpc")
            assert len(os.fsencode(path)) == size + 23
            if size == boundary:
                assert coordinator_module._socket_address(directory) == path
            else:
                with pytest.raises(ValueError, match="socket path too long"):
                    coordinator_module._socket_address(directory)


def test_private_socket_rejects_unsafe_directory(coordinator_module, socket_root, monkeypatch):
    target = socket_root / "target"
    target.mkdir(mode=0o700)
    link = socket_root / "link"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        coordinator_module._socket_address(str(link))
    target.chmod(0o755)
    with pytest.raises(ValueError, match="0700"):
        coordinator_module._socket_address(str(target))
    target.chmod(0o700)
    wrong_uid = os.geteuid() + 1
    monkeypatch.setattr(os, "geteuid", lambda: wrong_uid)
    with pytest.raises(ValueError, match="owner"):
        coordinator_module._socket_address(str(target))


def test_private_socket_order_and_cleanup(coordinator_module, socket_root, monkeypatch):
    monkeypatch.chdir(socket_root)
    Path("real").mkdir()
    Path("short").symlink_to("real")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: "short")
    with coordinator_module._private_socket() as address:
        private = Path(address).parent
        assert private.parent == socket_root / "short"
        assert private.stat().st_mode & 0o777 == 0o700
    assert not private.exists()
    long_root = socket_root / ("x" * 120)
    long_root.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(long_root))
    assert coordinator_module._SHORT_TMP_CANDIDATES == ("/tmp", "/var/tmp")
    monkeypatch.setattr(coordinator_module, "_SHORT_TMP_CANDIDATES", ("missing", str(socket_root)))
    with coordinator_module._private_socket() as address:
        private = Path(address).parent
        assert private.parent == socket_root
        assert private.stat().st_mode & 0o777 == 0o700
        assert not list(long_root.iterdir())
        assert os.environ["TMPDIR"] == str(socket_root)
    assert not private.exists()


@pytest.mark.parametrize("bind_error", [True, False])
def test_local_socket_refusal_precedes_lease(tmp_path, socket_root, monkeypatch, bind_error):
    script = tmp_path / "gh-pr-merge.sh"
    shutil.copyfile(merge.SCRIPT, script)
    shutil.copyfile(COORDINATOR.with_name("coordination-admission.sh"), tmp_path / "coordination-admission.sh")
    source = COORDINATOR.read_text()
    if bind_error:
        needle = "server = socketserver.UnixStreamServer(address, Handler)"
        replacement = 'raise OSError("forced bind error")'
        expected = "bind failed (forced bind error)"
    else:
        needle = "info = os.lstat(directory)"
        replacement = "os.chmod(directory, 0o500)\n    " + needle
        expected = "no usable private directory (mode is not 0700"
    assert source.count(needle) == 1
    (tmp_path / COORDINATOR.name).write_text(source.replace(needle, replacement))
    monkeypatch.setattr(merge, "SCRIPT", script)
    result, calls = invoke(tmp_path)
    assert result.returncode == 75
    assert f"GH_PR_MERGE_SOCKET: {expected}" in result.stderr
    assert "GH_PR_MERGE_COORDINATION:" not in result.stderr
    assert not actions(calls)


def test_coordinated_merge_with_long_tmpdir(tmp_path, monkeypatch):
    with tempfile.TemporaryDirectory(dir="/tmp") as short:
        root = Path(short) / ("x" * (119 - len(os.fsencode(short))))
        root.mkdir()
        assert len(os.fsencode(root)) == 120
        with tempfile.TemporaryFile(dir=root):
            pass
        monkeypatch.setenv("TMPDIR", str(root))
        result, calls = invoke(tmp_path)
        assert result.returncode == 0, result.stderr
        assert_barrier_order(calls)


def test_admission_merge_records_barrier_and_holds_until_main_ci(tmp_path, socket_root):
    result, calls = invoke(tmp_path)
    assert result.returncode == 0, result.stderr
    assert_barrier_order(calls)


@pytest.mark.parametrize("scenario", ["unavailable", "begin-unavailable", "lost-before-merge"])
def test_authority_unavailable_or_lost_never_merges(tmp_path, scenario, socket_root):
    result, calls = invoke(tmp_path, scenario)
    assert result.returncode == 75, result.stderr
    assert "GH_PR_MERGE_SOCKET:" not in result.stderr
    assert "merge" not in actions(calls)


@pytest.mark.parametrize("scenario", ["red", "cancelled"])
def test_main_ci_failure_releases_as_red(tmp_path, scenario):
    result, calls = invoke(tmp_path, scenario)
    assert result.returncode != 0, result.stderr
    assert_barrier_order(calls)
    assert "GH_PR_MERGE_MAIN_CI: failure" in result.stdout


def test_admission_flip_cannot_drop_an_already_owned_barrier(tmp_path):
    result, calls = invoke(tmp_path, scenario="red", flip_admission=True)
    assert (tmp_path / "wt/coordination-flag").read_text() == "off\n"
    assert result.returncode == 1, result.stdout + result.stderr
    assert_barrier_order(calls)


def test_admission_off_keeps_legacy_merge_and_never_calls_lock(tmp_path):
    result, calls = invoke(tmp_path, on=False)
    assert result.returncode == 0, result.stderr
    assert actions(calls) == ["merge"]
    assert "event heartbeat-during-merge" not in calls
    assert not (tmp_path / "calls.log.active").exists()


def test_unlisted_neighbor_repository_keeps_its_legacy_path(tmp_path):
    result, calls = invoke(tmp_path, repo="someone/other-project")
    assert result.returncode == 0, result.stderr
    assert actions(calls) == ["merge"]
    assert "GH_PR_MERGE_MAIN_CI:" not in result.stdout


def test_base_retry_reuses_one_begin_and_one_record(tmp_path):
    result, calls = invoke(tmp_path, outcomes=[(1, "Base branch was modified"), (0, "")])
    assert result.returncode == 0, result.stderr
    assert_barrier_order(calls)
    assert actions(calls).count("merge") == 2


def assert_renewal_during_merge(result, calls, active):
    assert result.returncode == 0, result.stderr
    assert calls.count("event heartbeat-during-merge") >= 2
    assert_barrier_order(calls)
    assert not active.exists()


def test_renewal_continues_during_the_blocking_remote_command(tmp_path):
    result, calls = invoke(tmp_path, merge_wait="heartbeats")
    assert_renewal_during_merge(result, calls, tmp_path / "calls.log.active")


def test_renewal_continues_under_slow_renewal_startup(tmp_path, monkeypatch):
    # Each renewal takes 0.2 s (> the old 0.3 s fixed window for two renewals).
    monkeypatch.setenv("MERGE_LOCK_RENEW_DELAY_SECONDS", "0.2")
    result, calls = invoke(tmp_path, merge_wait="heartbeats")
    assert_renewal_during_merge(result, calls, tmp_path / "calls.log.active")


def test_no_renewal_mutant_fails_heartbeat_during_merge_check(tmp_path, monkeypatch):
    # First prove the real coordinator passes the exact same assertion helper under default timeout.
    real_run = tmp_path / "real"
    real_run.mkdir()
    real_result, real_calls = invoke(real_run, merge_wait="heartbeats")
    assert_renewal_during_merge(real_result, real_calls, real_run / "calls.log.active")

    # Independently prove the helper rejects a successful run with only 1 heartbeat-during-merge.
    single_heartbeat_calls: list[str] = []
    kept = 0
    for row in real_calls:
        if row == "event heartbeat-during-merge":
            if kept >= 1:
                continue
            kept += 1
        single_heartbeat_calls.append(row)
    assert single_heartbeat_calls.count("event heartbeat-during-merge") == 1
    with pytest.raises(AssertionError):
        assert_renewal_during_merge(real_result, single_heartbeat_calls, real_run / "calls.log.active")

    # Mutate a temporary copy of the coordinator so heartbeat() never renews during merge.
    scripts = tmp_path / "driver/scripts"
    scripts.mkdir(parents=True)
    for name in ("gh-pr-merge.sh", "coordination-admission.sh", "gh-pr-merge-coordination.py"):
        shutil.copyfile(merge.ROOT / "scripts" / name, scripts / name)
    helper = scripts / "gh-pr-merge-coordination.py"
    text = helper.read_text()
    needle = "        while not self.done.wait(self.renew_seconds):"
    assert text.count(needle) == 1, "the mutant must target Coordinator.heartbeat()"
    helper.write_text(text.replace(needle, "        return\n" + needle))
    monkeypatch.setattr(merge, "SCRIPT", scripts / "gh-pr-merge.sh")

    mutant_run = tmp_path / "mutant"
    mutant_run.mkdir()
    result, calls = invoke(mutant_run, merge_wait="heartbeats", merge_wait_timeout=0.5)
    wait_elapsed = float((mutant_run / "calls.log.wait_seconds").read_text(encoding="utf-8"))
    assert wait_elapsed < 3.0, f"no-renewal mutant merge wait took {wait_elapsed:.2f}s (expected < 3.0s)"
    assert result.returncode != 0, result.stdout + result.stderr
    assert "timed out after 0.5s waiting for 2 heartbeats" in result.stderr
    assert calls.count("event heartbeat-during-merge") < 2
    assert not (mutant_run / "calls.log.active").exists()
    with pytest.raises(AssertionError):
        assert_renewal_during_merge(result, calls, mutant_run / "calls.log.active")


def test_renewal_loss_stops_inflight_work_and_never_records_a_guess(tmp_path):
    result, calls = invoke(tmp_path, scenario="lost-during-merge", merge_wait="signal")
    wait_elapsed = float((tmp_path / "calls.log.wait_seconds").read_text(encoding="utf-8"))
    assert wait_elapsed < 5.0, f"renewal-loss merge wait took {wait_elapsed:.2f}s (expected < 5.0s)"
    assert result.returncode == 75, result.stderr
    assert "begin-merge" in actions(calls)
    assert "record-merge" not in actions(calls)
    assert "release" in actions(calls)
    assert not (tmp_path / "calls.log.active").exists()


def test_pending_ci_holds_the_lease_until_terminal(tmp_path, monkeypatch):
    # One available reply can take longer than the old entire 0.1-second budget.
    delay = 0.15
    assert delay > 0.1, "the slow-reply precondition must exceed the old budget"
    monkeypatch.setenv("MERGE_LOCK_CI_DELAY_SECONDS", str(delay))
    result, calls = invoke(tmp_path, scenario="pending-then-success")
    assert result.returncode == 0, result.stderr
    assert_pending_ci_terminal_order(calls)


def assert_pending_ci_terminal_order(calls):
    events = actions(calls)
    assert events.count("ci") == 3
    assert events.count("release") == 1, "release must occur exactly once"
    assert all(index < events.index("release") for index, event in enumerate(events) if event == "ci"), (
        "release must follow the third, terminal CI reply"
    )
    assert events[-1] == "release"


def test_early_release_mutant_fails_the_pending_ci_order_check(tmp_path, monkeypatch):
    scripts = tmp_path / "driver/scripts"
    scripts.mkdir(parents=True)
    for name in ("gh-pr-merge.sh", "coordination-admission.sh", "gh-pr-merge-coordination.py"):
        shutil.copyfile(merge.ROOT / "scripts" / name, scripts / name)
    helper = scripts / "gh-pr-merge-coordination.py"
    text = helper.read_text()
    needle = "        deadline = time.monotonic() + self.wait_seconds"
    assert text.count(needle) == 1, "the mutant must target the actual CI wait"
    helper.write_text(text.replace(needle, "        self.release()\n" + needle))
    monkeypatch.setattr(merge, "SCRIPT", scripts / "gh-pr-merge.sh")
    run = tmp_path / "case"
    run.mkdir()
    result, calls = invoke(run, scenario="pending-then-success")
    assert result.returncode == 0, result.stderr
    events = actions(calls)
    assert events.count("release") == 2, "plant an early release plus normal cleanup"
    assert events.index("release") < events.index("ci"), "plant release before CI is terminal"
    with pytest.raises(AssertionError, match="release"):
        assert_pending_ci_terminal_order(calls)


@pytest.mark.parametrize("scenario", ["record-unavailable", "ci-unavailable"])
def test_postmerge_uncertainty_is_wait_not_success(tmp_path, scenario):
    result, calls = invoke(tmp_path, scenario=scenario)
    assert result.returncode == 75, result.stderr
    assert actions(calls).count("merge") == 1
    assert actions(calls)[-1] == "release"


def test_already_merged_red_ci_is_not_relabelled_green(tmp_path):
    result, calls = invoke(tmp_path, scenario="red", already=True)
    assert result.returncode == 1, result.stderr
    assert actions(calls) == ["ci"]


def test_committed_skip_begin_mutant_fails_the_same_transcript_check(tmp_path, monkeypatch):
    case = json.loads((merge.ROOT / "controls/gh-pr-merge-coordination/skip-begin.json").read_text())
    driver = tmp_path / "driver"
    scripts = driver / "scripts"
    scripts.mkdir(parents=True)
    for name in ("gh-pr-merge.sh", "coordination-admission.sh", "gh-pr-merge-coordination.py"):
        shutil.copyfile(merge.ROOT / "scripts" / name, scripts / name)
    helper = scripts / "gh-pr-merge-coordination.py"
    text = helper.read_text()
    assert text.count(case["needle"]) == 1
    helper.write_text(text.replace(case["needle"], case["replacement"]))
    monkeypatch.setattr(merge, "SCRIPT", scripts / "gh-pr-merge.sh")
    run = tmp_path / "case"
    run.mkdir()
    result, calls = invoke(run)
    assert result.returncode == 0, result.stderr
    assert "begin-merge" not in actions(calls)
    with pytest.raises(AssertionError):
        assert_barrier_order(calls)


def test_admission_off_stdout_stderr_and_effects_equal_the_committed_prefix(tmp_path, monkeypatch):
    stubs = merge._make_stubs(tmp_path, merge_commit=SQUASH)
    cwd = merge._linked_worktree(tmp_path)
    extra = dict(CPP_KYLE_COORDINATION_ADMISSION="0", CLAUDE_PLUGIN_ROOT=str(merge.ROOT))
    current = merge._run(cwd, stubs, "42", "issue-2021", extra_env=extra)
    current_calls = merge._calls(stubs)
    stubs["_call_log"].unlink()
    anchor = merge.ROOT / "controls/gh-pr-merge-coordination/anchors/cda330b1-gh-pr-merge.sh"
    monkeypatch.setattr(merge, "SCRIPT", anchor)
    prefix = merge._run(cwd, stubs, "42", "issue-2021", extra_env=extra)
    assert current.returncode == prefix.returncode == 0
    assert current.stdout == prefix.stdout
    assert current.stderr == prefix.stderr
    assert current_calls == merge._calls(stubs)


@pytest.mark.parametrize(
    "case,expected",
    [("good-held", 0), ("bad-unavailable", 1), ("bad-begin-unavailable", 1), ("bad-interrupt-during-merge", 1)],
)
def test_registered_real_entry_control_and_blind_anchor(case, expected):
    if case == "bad-interrupt-during-merge":
        _require_tgkill()
    family = merge.ROOT / "controls/gh-pr-merge-coordination"
    for gate, answer in [
        (COORDINATOR, expected),
        (family / "anchors/blind.py", 0),
    ]:
        result = subprocess.run(
            [sys.executable, str(family / "run_case.py"), str(gate), str(family / "cases" / case)],
            cwd=merge.ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == answer, result.stdout + result.stderr
        assert (
            "MERGE_COORDINATION_CONTROL: refused before merge" if answer == 1 else "MERGE_COORDINATION_CONTROL: merged"
        ) in result.stdout


def test_child_head_rejection_keeps_its_status(tmp_path):
    result, calls = invoke(tmp_path, outcomes=[(1, "head branch was modified")])
    assert result.returncode == 11, result.stderr
    assert actions(calls)[-1] == "release"


@pytest.mark.parametrize("mode", [None, "garbled", "1"])
def test_pre_exec_usage_error_keeps_shell_trap(monkeypatch, mode):
    monkeypatch.delenv("CPP_GH_MERGE_SOCKET", raising=False)
    if mode != "1":
        monkeypatch.setenv("CPP_GH_MERGE_SOCKET", "/unused")
    monkeypatch.delenv("CPP_GH_MERGE_CHILD", raising=False)
    if mode is not None:
        monkeypatch.setenv("CPP_GH_MERGE_CHILD", mode)
    result = subprocess.run(["bash", str(merge.SCRIPT)], text=True, capture_output=True, check=False)
    assert result.returncode == 2
    assert_exit_marker(result)


def test_unexpected_run_exception_precedes_exit_marker(tmp_path, monkeypatch):
    script = tmp_path / "gh-pr-merge.sh"
    shutil.copyfile(merge.SCRIPT, script)
    shutil.copyfile(COORDINATOR.with_name("coordination-admission.sh"), tmp_path / "coordination-admission.sh")
    source = COORDINATOR.read_text()
    needle = "    coordinator = Coordinator(args.gh, args.pr)"
    assert source.count(needle) == 1
    (tmp_path / COORDINATOR.name).write_text(source.replace(needle, '    raise RuntimeError("test crash")'))
    monkeypatch.setattr(merge, "SCRIPT", script)
    result, calls = invoke(tmp_path)
    assert result.returncode == 1
    assert "RuntimeError: test crash" in result.stderr
    assert "merge" not in actions(calls)


def test_wait_for_child_ready_distinguishes_early_exit_from_stall(tmp_path):
    early = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stderr.write('merge-runner-died\\n'); raise SystemExit(11)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    with pytest.raises(AssertionError, match=r"child exited \(rc=11\) before becoming ready.*merge-runner-died"):
        _wait_for_child_ready(early, tmp_path / "calls.log.active", timeout=5.0, poll_interval=0.01)

    stalled = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with pytest.raises(
            AssertionError, match=r"child never became ready within 0\.1s \(calls\.log\.active\) while still running",
        ):
            _wait_for_child_ready(stalled, tmp_path / "calls.log.active", timeout=0.1, poll_interval=0.01)
    finally:
        stalled.kill()
        stalled.communicate(timeout=5)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_interrupt_stops_the_child_before_releasing_the_lease(tmp_path, signum, socket_root):
    sigkill_fallback = _coordinator_sigkill_fallback_seconds()
    interrupt_bound = sigkill_fallback - 3.0
    assert interrupt_bound > 5.0
    runner = tmp_path / "runner.py"
    active = tmp_path / "calls.log.active"
    assert not active.exists()
    runner.write_text(
        "import sys\n"
        + "sys.path.insert(0, "
        + repr(str(merge.ROOT))
        + ")\n"
        + "from pathlib import Path\n"
        + "from tests.test_gh_pr_merge_coordination import invoke\n"
        + "result,calls=invoke(Path("
        + repr(str(tmp_path))
        + "),merge_wait='signal',merge_wait_timeout=60.0)\n"
        + "raise SystemExit(result.returncode)\n"
    )
    # The fake acquire records its own direct parent's PID, not a process-name
    # search that could select an unrelated running merge.
    result = subprocess.Popen(
        [sys.executable, str(runner)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    coordinator: int | None = None
    try:
        _wait_for_child_ready(result, active)
        pid_file = tmp_path / "calls.log.coordinator.pid"
        assert pid_file.exists(), "coordinator PID file missing after calls.log.active appeared"
        coordinator = int(pid_file.read_text())
        kill_started = time.monotonic()
        os.kill(coordinator, signum)
        stdout, stderr = result.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)
        stopped_at = float((tmp_path / "calls.log.stopped_at").read_text(encoding="utf-8"))
        kill_elapsed = stopped_at - kill_started
        assert kill_elapsed < interrupt_bound, (
            f"interrupt child-stop took {kill_elapsed:.2f}s "
            f"(must stay under {interrupt_bound:.1f}s, strictly below {sigkill_fallback:.1f}s SIGKILL fallback)"
        )
        assert not (tmp_path / "calls.log.timed_out").exists(), "stub timed out instead of being stopped by interrupt"
        assert result.returncode == 75, stdout + stderr
        assert not active.exists()
        calls = (tmp_path / "calls.log").read_text().splitlines()
        assert actions(calls)[-1] == "release"
        assert "record-merge" not in actions(calls)
        assert calls.index("event merge-wait-entered") < calls.index("event merge-wait-exited")
        assert calls.index("event merge-wait-exited") < next(
            i for i, row in enumerate(calls) if row.startswith('lock ["release",')
        )
    finally:
        if result.poll() is None:
            try:
                os.killpg(result.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                result.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_interrupt_delivered_to_secondary_thread_releases_lease_promptly(tmp_path, signum):
    """Deterministic load-independent regression test for #2228 signal starvation.

    When a background thread (heartbeat/server) catches SIGINT/SIGTERM while the
    main thread sits in an unbounded waitpid(), CPython defers the Python handler
    until the child exits on its own. Targeting a secondary TID with tgkill forces
    that exact delivery deterministically without relying on host CPU load.
    """
    _require_tgkill()
    merge_wait_timeout = 10.0
    poll_seconds = _coordinator_wait_poll_seconds()
    prompt_bound = max(5.0, poll_seconds * 20.0)
    assert prompt_bound < merge_wait_timeout - 2.0
    runner = tmp_path / "runner.py"
    active = tmp_path / "calls.log.active"
    assert not active.exists()
    runner.write_text(
        "import sys\n"
        + "sys.path.insert(0, "
        + repr(str(merge.ROOT))
        + ")\n"
        + "from pathlib import Path\n"
        + "from tests.test_gh_pr_merge_coordination import invoke\n"
        + "result,calls=invoke(Path("
        + repr(str(tmp_path))
        + f"),merge_wait='signal',merge_wait_timeout={merge_wait_timeout!r})\n"
        + "raise SystemExit(result.returncode)\n"
    )
    result = subprocess.Popen(
        [sys.executable, str(runner)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        _wait_for_child_ready(result, active)
        pid_file = tmp_path / "calls.log.coordinator.pid"
        assert pid_file.exists(), "coordinator PID file missing after calls.log.active appeared"
        coordinator = int(pid_file.read_text())
        _tid, kill_started = _send_signal_to_secondary_thread(coordinator, signum)
        stdout, stderr = result.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)
        stopped_at = float((tmp_path / "calls.log.stopped_at").read_text(encoding="utf-8"))
        child_stop_elapsed = stopped_at - kill_started
        assert 0.0 <= child_stop_elapsed < prompt_bound, (
            f"secondary-thread {signum.name} starved main-thread wait: child stop took {child_stop_elapsed:.2f}s "
            f"(bound 0..{prompt_bound:.2f}s from wait poll {poll_seconds:g}s)"
        )
        assert not (tmp_path / "calls.log.timed_out").exists(), "stub timed out: interrupt starved until child exit"
        assert result.returncode == 75, stdout + stderr
        assert not active.exists()
        calls = (tmp_path / "calls.log").read_text().splitlines()
        assert actions(calls)[-1] == "release"
        assert "record-merge" not in actions(calls)
        assert calls.index("event merge-wait-entered") < calls.index("event merge-wait-exited")
        assert calls.index("event merge-wait-exited") < next(
            i for i, row in enumerate(calls) if row.startswith('lock ["release",')
        )
    finally:
        if result.poll() is None:
            try:
                os.killpg(result.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                result.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass


def test_committed_unbounded_wait_mutant_fails_interrupt_control(tmp_path):
    """Prove the registered bad-interrupt-during-merge case rejects an unbounded wait() mutant."""
    _require_tgkill()
    case_path = merge.ROOT / "controls/gh-pr-merge-coordination/unbounded-wait.json"
    case = json.loads(case_path.read_text(encoding="utf-8"))
    spec = _load_control_spec()
    mutant = tmp_path / "gh-pr-merge-coordination.py"
    source = COORDINATOR.read_text(encoding="utf-8")
    assert source.count(case["needle"]) == 1
    mutant.write_text(source.replace(case["needle"], case["replacement"]), encoding="utf-8")
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    res = _run_control_case("bad-interrupt-during-merge", gate=mutant, env=env)
    assert res.returncode == spec["good_exit"], res.stdout + res.stderr
    assert re.search(spec["good_signal"], res.stdout, re.M), res.stdout + res.stderr
    assert "MERGE_COORDINATION_CONTROL: interrupt starved" in res.stdout, res.stdout + res.stderr
    assert "timed_out=True" in res.stderr, res.stderr


def _load_control_runner():
    runner_path = merge.ROOT / "controls/gh-pr-merge-coordination/run_case.py"
    spec = importlib.util.spec_from_file_location("gh_pr_merge_coordination_run_case", runner_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_control_spec() -> dict:
    return json.loads((merge.ROOT / "controls/gh-pr-merge-coordination/control.json").read_text(encoding="utf-8"))


def _run_control_case(
    case: str,
    *,
    gate: Path = COORDINATOR,
    env: dict[str, str],
    cwd: Path = merge.ROOT,
    python_bin: str = sys.executable,
    use_registered_invocation: bool = False,
) -> subprocess.CompletedProcess[str]:
    family = merge.ROOT / "controls/gh-pr-merge-coordination"
    if use_registered_invocation:
        spec = _load_control_spec()
        cmd = [
            python_bin if part == "python3" else (
                str(gate) if part == "{gate}" else (str(family / "cases" / case) if part == "{case}" else part)
            )
            for part in spec["invocation"]
        ]
    else:
        cmd = [python_bin, str(family / "run_case.py"), str(gate), str(family / "cases" / case)]
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _writable_short_temp_parent() -> Path | None:
    return next(
        (Path(p) for p in ("/tmp", "/var/tmp") if os.path.isdir(p) and os.access(p, os.W_OK)),
        None,
    )


def test_control_survives_long_tmpdir_above_af_unix_limit(tmp_path):
    """Red-first anchor (a) for #2133: TMPDIR >= 85 bytes failed AF_UNIX bind on 545c074c."""
    # Independent 90-byte target (above both 80-byte macOS and 84-byte Linux limits)
    # so the test does not depend on newly added runner symbols.
    pad = max(1, 90 - len(os.fsencode(str(tmp_path))) - 1)
    long_tmp = tmp_path / ("t" * pad)
    long_tmp.mkdir()
    assert len(os.fsencode(str(long_tmp))) >= 90
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(long_tmp)}

    if _writable_short_temp_parent() is None:
        # When neither /tmp nor /var/tmp is writable, unavailable (exit 3) is the supported verdict.
        good = _run_control_case("good-held", env=env)
        assert good.returncode == 3, good.stdout + good.stderr
        assert "MERGE_COORDINATION_CONTROL: unavailable" in good.stdout
        return

    for cwd in (merge.ROOT, tmp_path):
        good = _run_control_case("good-held", env=env, cwd=cwd)
        assert good.returncode == 0, good.stdout + good.stderr
        assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout

    for bad_case in ("bad-unavailable", "bad-begin-unavailable"):
        bad = _run_control_case(bad_case, env=env)
        assert bad.returncode == 1, bad.stdout + bad.stderr
        assert "MERGE_COORDINATION_CONTROL: refused before merge" in bad.stdout


def test_control_survives_noisy_home_usercustomize(tmp_path):
    """Red-first anchor (b) for #2133: noisy HOME usercustomize.py broke JSON lock parsing on 545c074c."""
    # Prefer the active toolchain's base interpreter (which has user sites
    # enabled unlike a venv with include-system-site-packages=false), then fall
    # back to compatible python3 binaries on PATH.
    candidates: list[str] = []
    for preferred in (os.path.join(sys.base_prefix, "bin", "python3"), sys.executable):
        if preferred and os.path.isfile(preferred) and os.access(preferred, os.X_OK) and preferred not in candidates:
            candidates.append(preferred)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        found = os.path.join(entry, "python3")
        if os.path.isfile(found) and os.access(found, os.X_OK) and found not in candidates:
            candidates.append(found)
    if (
        os.path.isfile("/usr/bin/python3")
        and os.access("/usr/bin/python3", os.X_OK)
        and "/usr/bin/python3" not in candidates
    ):
        candidates.append("/usr/bin/python3")

    hostile_home = tmp_path / "hostile_home"
    hostile_home.mkdir()
    selected_python = None
    for candidate in candidates:
        # Query user-site with -s and hostile_home so ambient HOME startup
        # customization cannot corrupt the path, and check Python >= 3.10.
        site_proc = subprocess.run(
            [
                candidate,
                "-s",
                "-c",
                "import site, sys; assert sys.version_info >= (3, 10); print(site.getusersitepackages())",
            ],
            env={"HOME": str(hostile_home), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )
        if site_proc.returncode != 0:
            continue
        user_site = Path(site_proc.stdout.strip())
        if not str(user_site).startswith(str(hostile_home)):
            continue
        user_site.mkdir(parents=True, exist_ok=True)
        # Unterminated prefix banner would defeat ^-anchored control.json signals
        # if the registered invocation failed to suppress outer user-site startup.
        (user_site / "usercustomize.py").write_text(
            "print('banner-from-home-usersite ', end='')\n", encoding="utf-8"
        )
        probe = subprocess.run(
            [candidate, "-c", "print('ok')"],
            env={"HOME": str(hostile_home), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )
        if "banner-from-home-usersite ok" in probe.stdout:
            selected_python = candidate
            break
    assert selected_python is not None, (
        f"no compatible Python interpreter in {candidates!r} loads HOME usercustomize.py"
    )

    short_tmp = tmp_path / "t"
    short_tmp.mkdir()
    # Put the user-site-enabled interpreter first on PATH so child `python3`
    # calls would pick it up even without the runner's PATH pin.
    selected_dir = os.path.dirname(os.path.abspath(selected_python))
    env = {
        "HOME": str(hostile_home),
        "PATH": f"{selected_dir}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(short_tmp),
    }
    spec = _load_control_spec()
    good_sig = re.compile(spec["good_signal"], re.MULTILINE)
    detect_sig = re.compile(spec["detect_signal"], re.MULTILINE)

    # Exercise the actual registered control.json invocation (without test-added flags)
    # so outer startup isolation and child isolation are both verified against anchored signals.
    good = _run_control_case(
        "good-held", env=env, python_bin=selected_python, use_registered_invocation=True
    )
    assert good.returncode == 0, good.stdout + good.stderr
    assert good_sig.search(good.stdout), good.stdout
    assert "banner-from-home-usersite" not in good.stdout

    for bad_case in ("bad-unavailable", "bad-begin-unavailable"):
        bad = _run_control_case(
            bad_case, env=env, python_bin=selected_python, use_registered_invocation=True
        )
        assert bad.returncode == 1, bad.stdout + bad.stderr
        assert detect_sig.search(bad.stdout), bad.stdout
        assert "banner-from-home-usersite" not in bad.stdout


def test_control_pins_python3_to_sys_executable_over_decoy_on_path(tmp_path):
    """Discriminating test for the pybin/python3 PATH pin: a decoy python3 on PATH is never invoked."""
    decoy_bin = tmp_path / "decoy_py"
    decoy_bin.mkdir()
    sentinel = tmp_path / "decoy-python3-invoked.marker"
    decoy = decoy_bin / "python3"
    decoy.write_text(
        "#!/usr/bin/env bash\n"
        f"printf 'called\\n' > {shlex.quote(str(sentinel))}\n"
        "exit 75\n",
        encoding="utf-8",
    )
    decoy.chmod(0o755)

    env = {
        "HOME": str(tmp_path),
        "PATH": f"{decoy_bin}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
    }
    good = _run_control_case("good-held", env=env, python_bin=sys.executable)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout
    bad = _run_control_case("bad-unavailable", env=env, python_bin=sys.executable)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert "MERGE_COORDINATION_CONTROL: refused before merge" in bad.stdout
    assert not sentinel.exists(), "decoy python3 ahead of PATH must not be invoked when run_case pins sys.executable"


def test_control_isolates_home_xdg_and_decoy_kyle_lock(tmp_path):
    """Verify HOME and XDG_CONFIG_HOME are private fixture dirs and decoy kyle-lock never runs."""
    decoy_bin = tmp_path / "decoy_bin"
    decoy_bin.mkdir()
    sentinel = tmp_path / "decoy-invoked.marker"
    decoy = decoy_bin / "kyle-lock"
    decoy.write_text(
        "#!/usr/bin/env bash\n"
        f"printf 'called\\n' > {shlex.quote(str(sentinel))}\n"
        "echo '{\"error\":\"HTTP 403\"}'\n"
        "exit 75\n",
        encoding="utf-8",
    )
    decoy.chmod(0o755)

    decoy_home = tmp_path / "decoy_home"
    decoy_xdg = tmp_path / "decoy_xdg"
    (decoy_home / ".config/kyle").mkdir(parents=True)
    (decoy_home / ".config/kyle/lock.json").write_text('{"url":"http://127.0.0.1:1"}\n', encoding="utf-8")
    (decoy_xdg / "claude-power-pack/coordination").mkdir(parents=True)
    (decoy_xdg / "claude-power-pack/coordination/admission").write_text("on\n", encoding="utf-8")

    # Instrumented coordinator wrapper records the live HOME / XDG_CONFIG_HOME /
    # PYTHONNOUSERSITE seen by the candidate before delegating to the real coordinator.
    observed_file = tmp_path / "observed-env.json"
    wrapped_gate = tmp_path / "wrapped_coordinator.py"
    wrapped_gate.write_text(
        "import json, os, runpy, stat, sys\n"
        f"out = {str(observed_file)!r}\n"
        "home = os.environ.get('HOME', '')\n"
        "xdg = os.environ.get('XDG_CONFIG_HOME', '')\n"
        "payload = {\n"
        "    'HOME': home,\n"
        "    'XDG_CONFIG_HOME': xdg,\n"
        "    'PYTHONNOUSERSITE': os.environ.get('PYTHONNOUSERSITE', ''),\n"
        "    'home_mode': stat.S_IMODE(os.stat(home).st_mode) if os.path.isdir(home) else None,\n"
        "    'xdg_mode': stat.S_IMODE(os.stat(xdg).st_mode) if os.path.isdir(xdg) else None,\n"
        "}\n"
        "with open(out, 'w', encoding='utf-8') as fh:\n"
        "    json.dump(payload, fh)\n"
        f"runpy.run_path({str(COORDINATOR)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )

    env = {
        "HOME": str(decoy_home),
        "XDG_CONFIG_HOME": str(decoy_xdg),
        "PATH": f"{decoy_bin}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "CPP_KYLE_LOCK_BIN": str(decoy),
    }
    good = _run_control_case("good-held", gate=wrapped_gate, env=env)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout
    observed = json.loads(observed_file.read_text(encoding="utf-8"))
    assert observed["HOME"] != str(decoy_home)
    assert observed["XDG_CONFIG_HOME"] != str(decoy_xdg)
    assert observed["HOME"] != observed["XDG_CONFIG_HOME"]
    assert observed["home_mode"] == 0o700
    assert observed["xdg_mode"] == 0o700
    assert observed["PYTHONNOUSERSITE"] == "1"

    for bad_case in ("bad-unavailable", "bad-begin-unavailable"):
        bad = _run_control_case(bad_case, env=env)
        assert bad.returncode == 1, bad.stdout + bad.stderr
        assert "MERGE_COORDINATION_CONTROL: refused before merge" in bad.stdout
    assert not sentinel.exists(), "decoy kyle-lock must never be invoked by the control"


def test_control_bad_case_refuses_pre_authority_exit_75_as_unavailable(tmp_path):
    """A coordinator exiting 75 before consulting the scenario's authority action must report unavailable (exit 3)."""
    crashing_gate = tmp_path / "pre_authority_crash.py"
    crashing_gate.write_text(
        "import sys\n"
        "print('GH_PR_MERGE_COORDINATION: wait (coordination unavailable)', file=sys.stderr)\n"
        "print('GH_PR_MERGE_EXIT=75', file=sys.stderr)\n"
        "raise SystemExit(75)\n",
        encoding="utf-8",
    )
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)}
    for bad_case in ("bad-unavailable", "bad-begin-unavailable"):
        res = _run_control_case(bad_case, gate=crashing_gate, env=env)
        assert res.returncode == 3, res.stdout + res.stderr
        assert "MERGE_COORDINATION_CONTROL: unavailable" in res.stdout

    # good-held still flags an unexpected pre-merge exit 75 as refused (BLIND).
    good = _run_control_case("good-held", gate=crashing_gate, env=env)
    assert good.returncode == 1, good.stdout + good.stderr
    assert "MERGE_COORDINATION_CONTROL: refused before merge" in good.stdout

    # A mutant that acquires successfully and exits 75 BEFORE begin-merge must
    # NOT pass bad-begin-unavailable as a valid detection (must report exit 3).
    acquire_only_gate = tmp_path / "acquire_only_crash.py"
    acquire_only_gate.write_text(
        "import os, subprocess, sys\n"
        "lock = os.environ['CPP_KYLE_LOCK_BIN']\n"
        "subprocess.run(\n"
        "    [lock, 'acquire', 'main-merge', '--request-key', 'k', '--pr', '42', '--purpose', 'p'],\n"
        "    check=False,\n"
        ")\n"
        "print('GH_PR_MERGE_COORDINATION: wait (before begin)', file=sys.stderr)\n"
        "print('GH_PR_MERGE_EXIT=75', file=sys.stderr)\n"
        "raise SystemExit(75)\n",
        encoding="utf-8",
    )
    begin_res = _run_control_case("bad-begin-unavailable", gate=acquire_only_gate, env=env)
    assert begin_res.returncode == 3, begin_res.stdout + begin_res.stderr
    assert "MERGE_COORDINATION_CONTROL: unavailable" in begin_res.stdout


def test_control_af_unix_budget_independent_of_implementation():
    """Verify exact Linux (84/85) or macOS (80/81) byte budgets, multibyte UTF-8, and real socket bind."""
    runner = _load_control_runner()
    expected_max = 80 if sys.platform == "darwin" else 84

    # Independent literal byte counts (not derived from runner._MAX_SOCKET_TMPDIR_BYTES).
    fits_ascii = "/" + "a" * (expected_max - 1)
    over_ascii = "/" + "a" * expected_max
    assert len(os.fsencode(fits_ascii)) == expected_max
    assert len(os.fsencode(over_ascii)) == expected_max + 1
    assert runner._fits_af_unix(fits_ascii) is True
    assert runner._fits_af_unix(over_ascii) is False

    # Multibyte UTF-8 path: fewer characters than expected_max, but expected_max + 1 UTF-8 bytes.
    multibyte_over = "/" + "a" * (expected_max - 4) + "éé"
    assert len(multibyte_over) == expected_max - 1
    assert len(os.fsencode(multibyte_over)) == expected_max + 1
    assert runner._fits_af_unix(multibyte_over) is False

    # Confirm the kernel's actual AF_UNIX sun_path limit matches expected_max + 23 bytes
    # when a short writable parent is available on this host.
    usable_parent = _writable_short_temp_parent()
    if usable_parent is not None:
        base = Path(tempfile.mkdtemp(prefix="sb-", dir=str(usable_parent)))
        try:
            pad_max = expected_max - len(os.fsencode(str(base))) - 1
            if pad_max >= 1:
                at_limit_dir = base / ("x" * pad_max)
                sock_parent = at_limit_dir / "cpp-merge-12345678"
                sock_parent.mkdir(parents=True)
                ok_sock_path = str(sock_parent / "rpc")
                assert len(os.fsencode(str(at_limit_dir))) == expected_max
                assert len(os.fsencode(ok_sock_path)) == expected_max + 23
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s_ok:
                    s_ok.bind(ok_sock_path)

                over_dir = base / ("y" * (pad_max + 1))
                over_parent = over_dir / "cpp-merge-12345678"
                over_parent.mkdir(parents=True)
                over_sock_path = str(over_parent / "rpc")
                assert len(os.fsencode(str(over_dir))) == expected_max + 1
                assert len(os.fsencode(over_sock_path)) == expected_max + 24
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s_bad:
                    with pytest.raises(OSError):
                        s_bad.bind(over_sock_path)
        finally:
            shutil.rmtree(base, ignore_errors=True)


def test_control_reports_unavailable_when_all_fallback_candidates_unwritable(tmp_path, monkeypatch, capsys):
    """Exhausting fallback candidates with PermissionError reports unavailable (exit 3) without needing /tmp."""
    runner = _load_control_runner()
    pad = max(1, 90 - len(os.fsencode(str(tmp_path))) - 1)
    long_tmp = tmp_path / ("l" * pad)
    long_tmp.mkdir()
    monkeypatch.setenv("TMPDIR", str(long_tmp))
    monkeypatch.delenv("TEMP", raising=False)
    monkeypatch.delenv("TMP", raising=False)

    def _deny_all(suffix=None, prefix=None, dir=None):
        raise PermissionError("injected unwritable candidate")

    monkeypatch.setattr(runner, "_SHORT_TMP_CANDIDATES", (str(tmp_path),))
    monkeypatch.setattr(runner.tempfile, "mkdtemp", _deny_all)
    family = merge.ROOT / "controls/gh-pr-merge-coordination"
    rc = runner.main([str(COORDINATOR), str(family / "cases/good-held")])
    out = capsys.readouterr().out
    assert rc == 3, out
    assert "MERGE_COORDINATION_CONTROL: unavailable" in out


def test_control_handles_missing_short_tmpdir_with_long_temp(tmp_path):
    """Unusable short TMPDIR (/missing) with a 90-byte TEMP must not bypass the socket budget."""
    pad = max(1, 90 - len(os.fsencode(str(tmp_path))) - 1)
    long_temp = tmp_path / ("t" * pad)
    long_temp.mkdir()
    missing_short = "/nonexistent-short-tmpdir-2133"
    assert not os.path.exists(missing_short)
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "TMPDIR": missing_short,
        "TEMP": str(long_temp),
    }
    res = _run_control_case("good-held", env=env)
    if _writable_short_temp_parent() is None:
        assert res.returncode == 3, res.stdout + res.stderr
        assert "MERGE_COORDINATION_CONTROL: unavailable" in res.stdout
    else:
        assert res.returncode == 0, res.stdout + res.stderr
        assert "MERGE_COORDINATION_CONTROL: merged" in res.stdout


def test_control_handles_colon_in_tmpdir_without_splitting_path(tmp_path, monkeypatch, capsys):
    """A colon-containing TMPDIR must never inject split PATH entries or lose the python3 pin."""
    usable_parent = _writable_short_temp_parent()
    if usable_parent is not None:
        colon_tmp = Path(tempfile.mkdtemp(prefix="cmc:42-", dir=str(usable_parent)))
        observed_file = tmp_path / "colon-path.json"
        wrapped_gate = tmp_path / "inspect_path_gate.py"
        wrapped_gate.write_text(
            "import json, os, runpy\n"
            f"out = {str(observed_file)!r}\n"
            "with open(out, 'w', encoding='utf-8') as fh:\n"
            "    json.dump({'PATH': os.environ.get('PATH', '')}, fh)\n"
            f"runpy.run_path({str(COORDINATOR)!r}, run_name='__main__')\n",
            encoding="utf-8",
        )
        try:
            env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(colon_tmp)}
            good = _run_control_case("good-held", gate=wrapped_gate, env=env)
            assert good.returncode == 0, good.stdout + good.stderr
            assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout
            observed_path = json.loads(observed_file.read_text(encoding="utf-8"))["PATH"]
            first_entry = observed_path.split(os.pathsep)[0]
            assert "cmc:42-" not in first_entry
            assert not any("cmc" in part and "42-" in part for part in observed_path.split(os.pathsep))
        finally:
            shutil.rmtree(colon_tmp, ignore_errors=True)

    # Even without host /tmp, when no pathsep-free fallback is writable, staging fails closed (exit 3).
    runner = _load_control_runner()
    colon_work = tmp_path / "build:42"
    colon_work.mkdir()
    monkeypatch.setenv("TMPDIR", str(colon_work))
    real_mkdtemp = tempfile.mkdtemp

    def _deny_py_fallback(suffix=None, prefix=None, dir=None):
        if prefix == "cmc-py-":
            raise PermissionError("no pathsep-free fallback")
        return real_mkdtemp(suffix=suffix, prefix=prefix, dir=dir)

    monkeypatch.setattr(runner.tempfile, "mkdtemp", _deny_py_fallback)
    with contextlib.ExitStack() as stack:
        assert runner._stage_py_bin(colon_work, stack) is None
    if len(os.fsencode(str(colon_work))) <= (80 if sys.platform == "darwin" else 84):
        family = merge.ROOT / "controls/gh-pr-merge-coordination"
        rc = runner.main([str(COORDINATOR), str(family / "cases/good-held")])
        out = capsys.readouterr().out
        assert rc == 3, out
        assert "MERGE_COORDINATION_CONTROL: unavailable" in out


def test_control_preserves_short_tmpdir_and_recovers_on_second_fallback(tmp_path, monkeypatch):
    """Short direct/symlink TMPDIRs stay unchanged; relative TMPDIR resolves; 2nd fallback recovers."""
    usable_parent = _writable_short_temp_parent()
    if usable_parent is None:
        pytest.skip("host has no writable /tmp or /var/tmp for short-path and fallback-recovery checks")

    runner = _load_control_runner()
    real_short = Path(tempfile.mkdtemp(prefix="cs-", dir=str(usable_parent)))
    link_short = Path(f"{real_short}-l")
    second_short = Path(tempfile.mkdtemp(prefix="c2-", dir=str(usable_parent)))
    try:
        link_short.symlink_to(real_short, target_is_directory=True)

        # 1. Absolute short direct and short symlink TMPDIRs stay unchanged.
        for short_path in (real_short, link_short):
            monkeypatch.setenv("TMPDIR", str(short_path))
            with contextlib.ExitStack() as stack:
                override, ok = runner._resolve_socket_tmpdir(stack)
                assert ok is True
                assert override is None

        # 2. Relative short TMPDIR (TMPDIR=.) resolves against physical launch cwd
        #    (comparing against Path.cwd() handles macOS /tmp -> /private/tmp).
        monkeypatch.chdir(real_short)
        monkeypatch.setenv("TMPDIR", ".")
        with contextlib.ExitStack() as stack:
            override, ok = runner._resolve_socket_tmpdir(stack)
            assert ok is True
            assert override == str(Path.cwd())
        rel_env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": "."}
        rel_good = _run_control_case("good-held", env=rel_env, cwd=real_short)
        assert rel_good.returncode == 0, rel_good.stdout + rel_good.stderr
        assert "MERGE_COORDINATION_CONTROL: merged" in rel_good.stdout

        # 3. Long TMPDIR allocates a private 0700 dir under the second candidate
        #    when the first existing candidate fails mkdtemp with PermissionError,
        #    and cleans it up when ExitStack exits.
        pad = max(1, 90 - len(os.fsencode(str(tmp_path))) - 1)
        long_tmp = tmp_path / ("l" * pad)
        long_tmp.mkdir()
        monkeypatch.setenv("TMPDIR", str(long_tmp))
        real_mkdtemp = tempfile.mkdtemp

        def _deny_first(suffix=None, prefix=None, dir=None):
            if dir == str(real_short):
                raise PermissionError("injected unwritable first candidate")
            return real_mkdtemp(suffix=suffix, prefix=prefix, dir=dir)

        monkeypatch.setattr(runner, "_SHORT_TMP_CANDIDATES", (str(real_short), str(second_short)))
        monkeypatch.setattr(runner.tempfile, "mkdtemp", _deny_first)
        with contextlib.ExitStack() as stack:
            override, ok = runner._resolve_socket_tmpdir(stack)
            assert ok is True
            assert override is not None
            created = Path(override)
            assert created.parent == second_short
            assert created.stat().st_mode & 0o777 == 0o700
            assert runner._fits_af_unix(override)
        assert not created.exists(), "fallback short TMPDIR must be cleaned up on exit"
    finally:
        if link_short.is_symlink() or link_short.exists():
            link_short.unlink()
        shutil.rmtree(real_short, ignore_errors=True)
        shutil.rmtree(second_short, ignore_errors=True)


@pytest.mark.parametrize("layout", ["worktree", "main"])
@pytest.mark.parametrize("admission_on", [True, False])
def test_fixture_run_scrubs_inherited_coordinator_env(tmp_path, monkeypatch, layout, admission_on):
    """gh_pr_merge_fixture._run() drops ambient coordinator env vars across both layouts and admission states."""
    monkeypatch.setenv("CPP_KYLE_MERGE_RENEW_SECONDS", "not-a-number")
    monkeypatch.setenv("CPP_KYLE_MERGE_CI_POLL_SECONDS", "not-a-number")
    monkeypatch.setenv("CPP_KYLE_MERGE_CI_WAIT_SECONDS", "not-a-number")
    monkeypatch.setenv("CPP_GH_MERGE_CHILD", "1")
    stubs = merge._make_stubs(tmp_path, merge_commit=SQUASH)
    extra = fake_lock(tmp_path, stubs["_call_log"], "success")
    extra["CLAUDE_PLUGIN_ROOT"] = str(merge.ROOT)
    extra["CPP_KYLE_COORDINATION_ADMISSION"] = "1" if admission_on else "0"
    cwd = merge._linked_worktree(tmp_path) if layout == "worktree" else merge._primary_repo(tmp_path)
    result = merge._run(cwd, stubs, "42", "issue-2021", extra_env=extra)
    assert_exit_marker(result)
    assert result.returncode == 0, result.stderr
    calls = merge._calls(stubs)
    if admission_on:
        assert_barrier_order(calls)
    else:
        assert actions(calls) == ["merge"]
