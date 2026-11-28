"""The real copy-adapter control must join Git maintenance before cleanup."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "controls/antigravity-skill-install-fidelity"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="real Git maintenance required")


def _wait_for_repacks(trace, temporary):
    deadline = time.monotonic() + 30
    while True:
        events = [json.loads(line) for line in trace.read_text().splitlines(keepends=True)
                  if line.endswith("\n")]
        repacks = [row for row in events if row.get("event") == "start"
                   and row.get("argv", [None])[1:2] == ["repack"]]
        started = {row["sid"] for row in events if row.get("event") == "start"}
        exited = {row["sid"] for row in events if row.get("event") == "exit"}
        if started and started <= exited:
            assert repacks, "negative input did not trigger actual automatic repacking"
        completed = all(any(row.get("event") == "exit" and row.get("sid") == repack["sid"]
                            for row in events) for repack in repacks)
        if repacks and completed and not list(temporary.rglob("gc.pid")):
            break
        assert time.monotonic() < deadline, "owned automatic repack did not complete"
        time.sleep(0.02)
    return events, repacks


@pytest.mark.parametrize("subject", ["gate", "anchor"])
def test_copy_adapter_control_joins_automatic_gc(tmp_path, subject):
    real_git = shutil.which("git")
    assert real_git is not None
    trace = tmp_path / "git-trace.jsonl"
    tools, temporary = tmp_path / "tools", tmp_path / "temporary"
    tools.mkdir()
    temporary.mkdir()
    wrapper = tools / "git"
    # The actual control deliberately removes inherited GIT_* variables.
    # Reapply tracing and a low real GC threshold at the executable boundary;
    # never emulate its commit, maintenance, adapter or cleanup operations.
    wrapper.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        f"os.environ.update(GIT_TRACE2_EVENT={str(trace)!r}, "
        "GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)\n"
        f"os.execv({real_git!r}, [{real_git!r}, '-c', 'gc.auto=1', *sys.argv[1:]])\n")
    wrapper.chmod(0o755)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"], TMPDIR=str(temporary))
    assert shutil.which("git", path=env["PATH"]) == str(wrapper)
    assert not trace.exists() and list(temporary.iterdir()) == []
    manifest = json.loads((CONTROL / "control.json").read_text())
    gate = ROOT / manifest["gate"] if subject == "gate" else CONTROL / manifest["anchors"][0]["path"]
    case = CONTROL / next(row["input"] for row in manifest["cases"] if row["name"] == "bad-stale")
    argv = [word.format(gate=str(gate), case=str(case)) for word in manifest["invocation"]]
    result = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    # Cleanup waits for owned repacks even on the pre-fix red. The assertion
    # uses event ordering, never a race probability or a wall-time threshold.
    events, repacks = _wait_for_repacks(trace, temporary)
    assert repacks, "negative input did not trigger actual automatic repacking"
    for repack in repacks:
        gc_sid = repack["sid"].rsplit("/", 1)[0]
        assert any(row.get("event") == "start" and row.get("sid") == gc_sid
                   and row.get("argv", [None])[1:2] == ["gc"] for row in events)
        gc_exits = [i for i, row in enumerate(events)
                    if row.get("event") == "exit" and row.get("sid") == gc_sid]
        repack_exits = [i for i, row in enumerate(events)
                        if row.get("event") == "exit" and row.get("sid") == repack["sid"]]
        assert gc_exits and repack_exits, "maintenance completion was not observed"
        assert min(gc_exits) > max(repack_exits), (
            "control fixture detached automatic GC before its repack finished")
    assert result.returncode == (1 if subject == "gate" else 0), result.stdout + result.stderr
    if subject == "gate":
        assert "HOST_UPDATE: failure" in result.stderr
        assert json.loads(result.stdout)["exit_code"] == 1
    else:
        assert "HOST_UPDATE: current (constructed blind verifier)" in result.stderr


def test_a_completed_trace_without_repacks_fails_without_polling(tmp_path, monkeypatch):
    trace = tmp_path / "trace.jsonl"
    trace.write_text('\n'.join(json.dumps(row) for row in [
        {"event": "start", "sid": "commit", "argv": ["git", "commit"]},
        {"event": "exit", "sid": "commit"},
    ]) + '\n')

    def forbidden_sleep(_seconds):
        pytest.fail("completed Git trace unnecessarily entered the polling loop")

    monkeypatch.setattr(time, "sleep", forbidden_sleep)
    with pytest.raises(AssertionError, match="negative input did not trigger actual automatic repacking"):
        _wait_for_repacks(trace, tmp_path)


def test_an_inflight_git_process_is_allowed_to_finish_before_missing_repack_failure(tmp_path, monkeypatch):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(json.dumps({"event": "start", "sid": "commit", "argv": ["git", "commit"]}) + "\n")
    polls = []

    def finish(_seconds):
        polls.append(1)
        with trace.open("a") as output:
            output.write(json.dumps({"event": "exit", "sid": "commit"}) + "\n")

    monkeypatch.setattr(time, "sleep", finish)
    with pytest.raises(AssertionError, match="negative input did not trigger actual automatic repacking"):
        _wait_for_repacks(trace, tmp_path)
    assert polls == [1], "an in-flight trace must wait once, then fail promptly once complete"


def test_control_gc_is_enrolled_in_maintained_lanes():
    from lib import ci_shape_check as shape

    makefile = (ROOT / "Makefile").read_text()
    for variable in ("HOST_ADAPTER_TESTS", "CI_SHAPE_REVIEW_TESTS"):
        row = next(line for line in makefile.splitlines() if line.startswith(variable + " ?="))
        assert "tests/test_host_update_control_gc.py" in row.split(), variable
    assert "tests/test_host_update_control_gc.py" in shape.SELECTORS
    for subject in ("gate", "anchor"):
        assert ("tests/test_host_update_control_gc.py::"
                f"test_copy_adapter_control_joins_automatic_gc[{subject}]") in shape.REQUIRED_WITNESSES.values()


def test_default_copy_control_does_not_create_packfiles(tmp_path):
    real_git = shutil.which("git")
    assert real_git is not None
    tools = tmp_path / "tools"
    tools.mkdir()
    observations = tmp_path / "packs.jsonl"
    wrapper = tools / "git"
    # Observe real packfiles after each Git call, before the control removes
    # its owned source. This wrapper changes no Git configuration.
    wrapper.write_text(
        f"#!{sys.executable}\nimport json, subprocess, sys\nfrom pathlib import Path\n"
        f"result = subprocess.run([{real_git!r}, *sys.argv[1:]])\n"
        "if '-C' in sys.argv:\n"
        "    root = Path(sys.argv[sys.argv.index('-C') + 1])\n"
        "    if root.name == 'source' and (root / '.git').is_dir():\n"
        "        row = dict(commit='commit' in sys.argv, "
        "packs=sorted(p.name for p in (root / '.git/objects/pack').glob('*.pack')))\n"
        f"        with open({str(observations)!r}, 'a') as output:\n"
        "            output.write(json.dumps(row) + '\\n')\n"
        "raise SystemExit(result.returncode)\n")
    wrapper.chmod(0o755)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"])
    assert shutil.which("git", path=env["PATH"]) == str(wrapper) and not observations.exists()
    manifest = json.loads((CONTROL / "control.json").read_text())
    gate = CONTROL / manifest["anchors"][0]["path"]
    case = CONTROL / "cases/bad-stale"
    argv = [word.format(gate=str(gate), case=str(case)) for word in manifest["invocation"]]
    result = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    rows = [json.loads(line) for line in observations.read_text().splitlines()]
    assert any(row["commit"] for row in rows), "observer did not see the owned source commit"
    assert all(not row["packs"] for row in rows), "default disposable source unnecessarily wrote packfiles"
