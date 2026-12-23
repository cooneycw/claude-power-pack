"""Exercise the real merge helper with fake GH and fake lease transcripts."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shlex
import shutil
import signal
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
        assert not Path(active).exists()
        wait_script = binary.with_name("gh-wait.py")
        wait_script.write_text(
            "import os, pathlib, signal, subprocess, sys, time\n"
            f"original = {str(original)!r}\n"
            f"active = pathlib.Path({active!r})\n"
            f"timed_out = pathlib.Path({timed_out!r})\n"
            f"wait_seconds_file = pathlib.Path({wait_seconds_file!r})\n"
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
            "        active.write_text('', encoding='utf-8')\n"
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
            "        wait_seconds_file.write_text(f'{time.monotonic() - wait_started:.6f}', encoding='utf-8')\n"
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


def test_admission_merge_records_barrier_and_holds_until_main_ci(tmp_path):
    result, calls = invoke(tmp_path)
    assert result.returncode == 0, result.stderr
    assert_barrier_order(calls)


@pytest.mark.parametrize("scenario", ["unavailable", "begin-unavailable", "lost-before-merge"])
def test_authority_unavailable_or_lost_never_merges(tmp_path, scenario):
    result, calls = invoke(tmp_path, scenario)
    assert result.returncode == 75, result.stderr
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


@pytest.mark.parametrize("case,expected", [("good-held", 0), ("bad-unavailable", 1), ("bad-begin-unavailable", 1)])
def test_registered_real_entry_control_and_blind_anchor(case, expected):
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


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_interrupt_stops_the_child_before_releasing_the_lease(tmp_path, signum):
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
        + "),merge_wait='signal')\n"
        + "raise SystemExit(result.returncode)\n"
    )
    # The fake acquire records its own direct parent's PID, not a process-name
    # search that could select an unrelated running merge.
    result = subprocess.Popen([sys.executable, str(runner)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 10
    coordinator = None
    try:
        while time.monotonic() < deadline and result.poll() is None:
            if active.exists():
                coordinator = int((tmp_path / "calls.log.coordinator.pid").read_text())
                break
            time.sleep(0.005)
        assert active.exists() and coordinator is not None
        kill_started = time.monotonic()
        os.kill(coordinator, signum)
        stdout, stderr = result.communicate(timeout=10)
        kill_elapsed = time.monotonic() - kill_started
        assert kill_elapsed < 5.0, (
            f"interrupt path took {kill_elapsed:.2f}s (must stay well under 15s SIGKILL fallback)"
        )
        assert result.returncode == 75, stdout + stderr
        assert not active.exists()
        calls = (tmp_path / "calls.log").read_text().splitlines()
        assert actions(calls)[-1] == "release"
        assert "record-merge" not in actions(calls)
    finally:
        if result.poll() is None:
            result.kill()
            result.communicate()


def _load_control_runner():
    runner_path = merge.ROOT / "controls/gh-pr-merge-coordination/run_case.py"
    spec = importlib.util.spec_from_file_location("gh_pr_merge_coordination_run_case", runner_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_control_case(
    case: str,
    *,
    gate: Path = COORDINATOR,
    env: dict[str, str],
    cwd: Path = merge.ROOT,
    python_bin: str = sys.executable,
    python_flags: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    family = merge.ROOT / "controls/gh-pr-merge-coordination"
    return subprocess.run(
        [python_bin, *python_flags, str(family / "run_case.py"), str(gate), str(family / "cases" / case)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_control_survives_long_tmpdir_above_af_unix_limit(tmp_path):
    """Red-first anchor (a) for #2133: TMPDIR >= 85 bytes failed AF_UNIX bind on 545c074c."""
    runner = _load_control_runner()
    pad = max(1, (runner._MAX_SOCKET_TMPDIR_BYTES + 6) - len(str(tmp_path)) - 1)
    long_tmp = tmp_path / ("t" * pad)
    long_tmp.mkdir()
    assert len(os.fsencode(str(long_tmp))) >= runner._MAX_SOCKET_TMPDIR_BYTES + 1
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(long_tmp)}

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
        (user_site / "usercustomize.py").write_text("print('noise-from-home-usersite')\n", encoding="utf-8")
        probe = subprocess.run(
            [candidate, "-c", "print('ok')"],
            env={"HOME": str(hostile_home), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )
        if "noise-from-home-usersite" in probe.stdout:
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
    # Pass -s only to the outer runner so child python3 invocations inside
    # gh-pr-merge.sh and fake-lock.py rely solely on run_case.py's HOME and
    # PYTHONNOUSERSITE=1 isolation.
    good = _run_control_case("good-held", env=env, python_bin=selected_python, python_flags=("-s",))
    assert good.returncode == 0, good.stdout + good.stderr
    assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout
    assert "noise-from-home-usersite" not in good.stdout

    for bad_case in ("bad-unavailable", "bad-begin-unavailable"):
        bad = _run_control_case(bad_case, env=env, python_bin=selected_python, python_flags=("-s",))
        assert bad.returncode == 1, bad.stdout + bad.stderr
        assert "MERGE_COORDINATION_CONTROL: refused before merge" in bad.stdout
        assert "noise-from-home-usersite" not in bad.stdout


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


def test_control_defensive_guard_decoy_kyle_lock_and_home_config(tmp_path):
    """Defensive guard (passes on 545c074c): decoy kyle-lock on PATH and HOME config never reach the control."""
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
    (decoy_home / ".config/kyle").mkdir(parents=True)
    (decoy_home / ".config/kyle/lock.json").write_text('{"url":"http://127.0.0.1:1"}\n', encoding="utf-8")
    (decoy_home / ".config/claude-power-pack/coordination").mkdir(parents=True)
    (decoy_home / ".config/claude-power-pack/coordination/admission").write_text("on\n", encoding="utf-8")

    env = {
        "HOME": str(decoy_home),
        "PATH": f"{decoy_bin}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "CPP_KYLE_LOCK_BIN": str(decoy),
    }
    good = _run_control_case("good-held", env=env)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "MERGE_COORDINATION_CONTROL: merged" in good.stdout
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


def test_control_preserves_short_tmpdir_and_reports_unavailable_when_fallback_unwritable(
    tmp_path, monkeypatch, capsys
):
    """Exercise AF_UNIX boundary, relative TMPDIR, fallback recovery, and PermissionError exhaustion."""
    runner = _load_control_runner()
    usable_parent = next(
        (Path(p) for p in ("/tmp", "/var/tmp") if os.path.isdir(p) and os.access(p, os.W_OK)),
        None,
    )
    assert usable_parent is not None, "no writable short temp parent (/tmp or /var/tmp) on host"

    real_short = Path(tempfile.mkdtemp(prefix="cs-", dir=str(usable_parent)))
    link_short = Path(f"{real_short}-l")
    second_short = Path(tempfile.mkdtemp(prefix="c2-", dir=str(usable_parent)))
    try:
        link_short.symlink_to(real_short, target_is_directory=True)

        # 1. Exact AF_UNIX boundary: max length fits; max+1 triggers fallback.
        exact_len = runner._MAX_SOCKET_TMPDIR_BYTES
        exact_path = "/" + "a" * (exact_len - 1)
        over_path = "/" + "a" * exact_len
        assert runner._fits_af_unix(exact_path) is True
        assert runner._fits_af_unix(over_path) is False

        # 2. Absolute short direct and short symlink TMPDIRs stay unchanged.
        for short_path in (real_short, link_short):
            monkeypatch.setenv("TMPDIR", str(short_path))
            with contextlib.ExitStack() as stack:
                override, ok = runner._resolve_socket_tmpdir(stack)
                assert ok is True
                assert override is None

        # 3. Relative short TMPDIR (TMPDIR=.) resolves against launch cwd so
        #    a deeper linked-worktree child cannot re-resolve it over limit.
        monkeypatch.chdir(real_short)
        monkeypatch.setenv("TMPDIR", ".")
        with contextlib.ExitStack() as stack:
            override, ok = runner._resolve_socket_tmpdir(stack)
            assert ok is True
            assert override == str(real_short)
        # End-to-end relative TMPDIR=. from a short cwd whose nested child would be deeper.
        rel_env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": "."}
        rel_good = _run_control_case("good-held", env=rel_env, cwd=real_short)
        assert rel_good.returncode == 0, rel_good.stdout + rel_good.stderr
        assert "MERGE_COORDINATION_CONTROL: merged" in rel_good.stdout

        # 4. Long TMPDIR allocates a private 0700 dir under the second candidate
        #    when the first existing candidate fails mkdtemp with PermissionError,
        #    and cleans it up when ExitStack exits.
        long_tmp = tmp_path / ("l" * max(1, (runner._MAX_SOCKET_TMPDIR_BYTES + 6) - len(str(tmp_path)) - 1))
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

        # 5. Long TMPDIR where every existing candidate raises PermissionError
        #    from mkdtemp reports unavailable (exit 3), never BAD.
        def _deny_all(suffix=None, prefix=None, dir=None):
            raise PermissionError("injected unwritable candidate")

        monkeypatch.setattr(runner.tempfile, "mkdtemp", _deny_all)
        family = merge.ROOT / "controls/gh-pr-merge-coordination"
        rc = runner.main([str(COORDINATOR), str(family / "cases/good-held")])
        out = capsys.readouterr().out
        assert rc == 3, out
        assert "MERGE_COORDINATION_CONTROL: unavailable" in out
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
