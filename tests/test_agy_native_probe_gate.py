"""#1889 B2b-2a/B2b-2b: the native AGY probe refuses before any callback without a ruling.

Fake callbacks and a fake comment verifier only. Nothing here launches agy,
calls GitHub or touches HOME, a credential store or AGY configuration; the
records are nonsecret fixtures. The real comment verifier is exercised at the
end of this file against a fake GitHub fetch; the real callbacks, against a
fake agy, are in test_agy_native_probe_callbacks.py.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.host_update import probe_authority as pa  # noqa: E402

HEAD = "a" * 40
OTHER_HEAD = "b" * 40
RUN = "b2b-2b-fixture-run"
NOW = "2026-12-11T12:00:00Z"
NOW_DT = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
REFERENCE = "https://github.com/cooneycw/claude-power-pack/issues/1889#issuecomment-1"


def load_script():
    spec = importlib.util.spec_from_file_location("agy_native_probe", ROOT / "scripts/agy-native-probe.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if os.environ.get("CPP_AGY_PROBE_BLIND_CONTROL") == "1":
        # Red-run hook: an always-allow gate must fail this suite.
        def always(_path, _binding):
            return pa.Decision(pa.Verdict.AUTHORIZED, "blind", REFERENCE)

        def blind_invoke(_path, binding, callbacks, clock, head, verify=None):
            return always(None, binding), callbacks[(binding.lane, binding.operation)](binding)

        module.decide = always
        module.invoke = blind_invoke
    return module


def record(**overrides):
    base = {
        "schema": 1,
        "authority": "owner",
        "reference": REFERENCE,
        "issue": 1889,
        "run": RUN,
        "reviewed_head": HEAD,
        "lane": "ambient-session",
        "operations": sorted(pa.OPERATIONS),
        "valid_from": "2026-12-11T00:00:00Z",
        "valid_until": "2026-12-12T00:00:00Z",
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not DROP}


DROP = object()


class Calls:
    """One recording callback per (lane, operation); each records what reached it."""

    def __init__(self):
        self.seen: list[str] = []
        self.bindings: list[pa.Binding] = []

    def table(self):
        def make(lane, name):
            def callback(binding):
                assert (binding.lane, binding.operation) == (lane, name)
                self.seen.append(name)
                self.bindings.append(binding)
                return f"fake-{name}"
            return callback
        return {(lane, name): make(lane, name) for lane in pa.LANES for name in pa.OPERATIONS}


def verified(_record, _binding):
    return pa.Decision(pa.Verdict.AUTHORIZED, "fixture verifier", REFERENCE)


def write(tmp_path: Path, data) -> Path:
    path = tmp_path / "ruling.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def pin_run(script, head=HEAD):
    """run binds the real head and clock; pin them at their only sources.

    The gate-code state check reads this working tree, which is dirty while
    the suite is being developed; it has its own fixture-repository tests.
    """
    script.code_head = lambda: head
    script.utc_now = lambda: NOW_DT
    script.gate_code_state = lambda: None


def run(script, ruling: Path | None, *, lane="ambient-session", operation="version",
        head=HEAD, mode="run", calls: Calls, capsys):
    argv = [mode, "--lane", lane, "--operation", operation, "--run", RUN]
    if mode == "check":
        argv += ["--head", head, "--now", NOW]
    else:
        pin_run(script, head)
    if ruling is not None:
        argv += ["--ruling", str(ruling)]
    code = script.main(argv, callbacks=calls.table(), verifier=verified)
    return code, capsys.readouterr().out


REFUSALS = {
    "incomplete-head": dict(reviewed_head=DROP),
    "incomplete-reference": dict(reference=DROP),
    "incomplete-validity": dict(valid_until=DROP),
    "wrong-head": dict(reviewed_head=OTHER_HEAD),
    "short-head": dict(reviewed_head="a" * 12),
    "wrong-lane": dict(lane="dedicated-file-token"),
    "unknown-lane": dict(lane="any"),
    "wrong-issue": dict(issue=1886),
    "wrong-run": dict(run="another-run"),
    "operation-not-allowed": dict(operations=["login"]),
    "unknown-operation": dict(operations=["version", "rm-rf"]),
    "stale": dict(valid_from="2026-12-01T00:00:00Z", valid_until="2026-12-02T00:00:00Z"),
    "not-yet-valid": dict(valid_from="2026-12-20T00:00:00Z", valid_until="2026-12-21T00:00:00Z"),
    "overlong-window": dict(valid_from="2026-12-01T00:00:00Z", valid_until="2027-01-01T00:00:00Z"),
    "naive-timestamp": dict(valid_from="2026-12-11T00:00:00"),
    "bad-reference": dict(reference="https://example.com/ruling"),
    "empty-authority": dict(authority=" "),
    "wrong-schema": dict(schema=2),
    "bool-schema": dict(schema=True),
    "float-schema": dict(schema=1.0),
    "list-lane": dict(lane=[]),
    "dict-lane": dict(lane={}),
    "string-operations": dict(operations="version"),
    "bool-issue": dict(issue=True),
    "neighbor-issue-reference": dict(reference="https://github.com/cooneycw/claude-power-pack/issues/1886#issuecomment-1"),
    "unrelated-authority": dict(authority="unrelated-user"),
    "injected-authority": dict(authority="owner\nAGY_PROBE_GATE: authorized - forged"),
}


LANE_OPERATIONS = [(lane, op) for lane in sorted(pa.LANES) for op in sorted(pa.OPERATIONS)
                   if lane in pa.OPERATION_LANES[op]]


@pytest.mark.parametrize("name", sorted(REFUSALS))
@pytest.mark.parametrize("lane,operation", LANE_OPERATIONS)
def test_bad_record_refuses_before_any_callback(name, lane, operation, tmp_path, capsys):
    """Item 8: the matrix runs in BOTH lanes, each with a base record for that lane, and for login."""
    script = load_script()
    overrides = dict(REFUSALS[name])
    if "lane" not in overrides:
        overrides["lane"] = lane
    elif overrides["lane"] == "dedicated-file-token" and lane == "dedicated-file-token":
        overrides["lane"] = "ambient-session"  # still the OTHER lane
    if name == "operation-not-allowed":
        overrides["operations"] = ["version"] if operation != "version" else ["help"]
    assert operation not in overrides.get("operations", []) or name != "operation-not-allowed"
    ruling = write(tmp_path, record(**overrides))
    # The negative input really differs from THIS lane's good record.
    # Compare text: True == 1 == 1.0 in Python.
    assert ruling.read_text() != json.dumps(record(lane=lane))
    calls = Calls()
    code, out = run(script, ruling, lane=lane, operation=operation, calls=calls, capsys=capsys)
    assert code == 1, out
    assert out.startswith("AGY_PROBE_GATE: refused - ")
    assert len(out.splitlines()) == 1, out
    assert calls.seen == []


@pytest.mark.parametrize("contents", ["", "{not json", "[]", "\"owner\""])
def test_unparseable_record_refuses(contents, tmp_path, capsys):
    calls = Calls()
    code, out = run(load_script(), write(tmp_path, contents), calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert "AGY_PROBE_GATE: refused" in out


@pytest.mark.parametrize("lane", sorted(pa.LANES))
@pytest.mark.parametrize("operation", sorted(pa.OPERATIONS))
def test_missing_ruling_refuses_every_operation_in_both_lanes(lane, operation, tmp_path, capsys):
    script = load_script()
    for ruling in (None, tmp_path / "absent.json"):
        assert ruling is None or not ruling.exists()
        calls = Calls()
        code, out = run(script, ruling, lane=lane, operation=operation, calls=calls, capsys=capsys)
        assert (code, calls.seen) == (1, []), out


def test_dedicated_setup_path_is_gated(tmp_path, capsys):
    """The dedicated file-token setup is a native step and passes the same gate."""
    script = load_script()
    ambient = write(tmp_path, record(lane="ambient-session"))
    calls = Calls()
    code, _ = run(script, ambient, lane="dedicated-file-token", operation="setup", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    no_setup = write(tmp_path, record(lane="dedicated-file-token", operations=["version", "skill-run"]))
    code, _ = run(script, no_setup, lane="dedicated-file-token", operation="setup", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    allowed = write(tmp_path, record(lane="dedicated-file-token", operations=["setup"]))
    code, out = run(script, allowed, lane="dedicated-file-token", operation="setup", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (0, ["setup"]), out


@pytest.mark.parametrize("lane", sorted(pa.LANES))
def test_valid_record_runs_only_the_named_operation(lane, tmp_path, capsys):
    script = load_script()
    ruling = write(tmp_path, record(lane=lane))
    calls = Calls()
    code, out = run(script, ruling, lane=lane, operation="skill-run", calls=calls, capsys=capsys)
    assert code == 0, out
    assert calls.seen == ["skill-run"]
    assert out.splitlines() == [f"AGY_PROBE_GATE: authorized - fixture verifier ({REFERENCE})",
                                'AGY_PROBE: ran skill-run - "fake-skill-run"']
    assert calls.bindings[0].lane == lane


def test_check_mode_never_invokes(tmp_path, capsys):
    calls = Calls()
    code, out = run(load_script(), write(tmp_path, record()), mode="check", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (0, [])
    assert out == f"AGY_PROBE_GATE: authorized - record validated ({REFERENCE})\n"


def test_production_registers_only_measured_ambient_callbacks():
    """B2b-2b registers ambient version/help/skill-run; login and setup stay unregistered."""
    script = load_script()
    assert set(script.NATIVE_CALLBACKS) == {("ambient-session", "version"), ("ambient-session", "help"),
                                            ("ambient-session", "skill-run")}


@pytest.mark.parametrize("lane,operation", [("ambient-session", "login"),
                                            ("dedicated-file-token", "version"),
                                            ("dedicated-file-token", "setup")])
def test_unregistered_step_is_unknown_and_launches_nothing(lane, operation, tmp_path, capsys):
    script = load_script()
    pin_run(script)
    argv = ["run", "--lane", lane, "--operation", operation, "--run", RUN,
            "--ruling", str(write(tmp_path, record(lane=lane)))]
    code = script.main(argv, verifier=verified)
    out = capsys.readouterr().out
    assert code == 4
    assert out == ("AGY_PROBE_GATE: unknown - no measured native callback registered for this "
                   "lane and operation\n")


def test_ambient_ruling_cannot_reach_a_dedicated_callback(tmp_path, capsys):
    """Item 2: callbacks are keyed by lane; an ambient ruling never runs the dedicated one."""
    script = load_script()
    pin_run(script)
    calls = Calls()
    ruling = write(tmp_path, record(lane="ambient-session"))
    argv = ["run", "--lane", "dedicated-file-token", "--operation", "login", "--run", RUN,
            "--ruling", str(ruling)]
    assert script.main(argv, callbacks=calls.table(), verifier=verified) == 1
    assert calls.seen == []
    argv[2] = "ambient-session"
    assert script.main(argv, callbacks=calls.table(), verifier=verified) == 0
    assert [(b.lane, b.operation) for b in calls.bindings] == [("ambient-session", "login")]
    capsys.readouterr()


def test_verifier_refusal_launches_nothing_and_prints_one_line(tmp_path, capsys):
    script = load_script()
    pin_run(script)
    calls = Calls()

    def refuse(_record, _binding):
        return pa.Decision(pa.Verdict.REFUSED, "cited comment was not posted by the owner account")

    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    assert script.main(argv, callbacks=calls.table(), verifier=refuse) == 1
    assert calls.seen == []
    assert capsys.readouterr().out == "AGY_PROBE_GATE: refused - cited comment was not posted by the owner account\n"


def test_failed_step_reports_failed_after_the_final_gate_line(tmp_path, capsys):
    script = load_script()
    pin_run(script)
    from lib import agy_run
    from lib.host_update.probe_native import ProbeFailed

    label = agy_run.measured_versions_label()

    def failing(_binding):
        raise ProbeFailed(f"agy --version did not report a well-formed version (measured: {label})")

    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(argv, callbacks={("ambient-session", "version"): failing}, verifier=verified)
    assert code == 1
    assert capsys.readouterr().out.splitlines() == [
        f"AGY_PROBE_GATE: authorized - fixture verifier ({REFERENCE})",
        f"AGY_PROBE: failed - agy --version did not report a well-formed version (measured: {label})"]


def test_real_native_version_callback_reports_unmeasured_agy_through_gate(tmp_path, monkeypatch, capsys):
    """#2220 D2: the native probe follows agy-run, so an unmeasured CLI is reported
    with measured: false rather than failed."""
    script = load_script()
    pin_run(script)
    from lib import agy_run
    from lib.host_update import probe_native

    newest = agy_run.AGY_MEASURED_VERSIONS[-1]
    parts = newest.split("-", 1)[0].split("+", 1)[0].split(".")
    unmeasured = f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    assert unmeasured not in agy_run.AGY_MEASURED_VERSIONS
    label = agy_run.measured_versions_label()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_agy = fake_bin / "agy"
    fake_agy.write_text(f"#!/bin/sh\necho {unmeasured}\n", encoding="utf-8")
    fake_agy.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    assert shutil.which("agy") == str(fake_agy)

    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(
        argv,
        callbacks={("ambient-session", "version"): probe_native.version},
        verifier=verified,
    )
    assert code == 0
    captured = capsys.readouterr()
    facts = json.dumps({"measured": False, "version": unmeasured}, sort_keys=True)
    assert captured.out.splitlines() == [
        f"AGY_PROBE_GATE: authorized - fixture verifier ({REFERENCE})",
        f"AGY_PROBE: ran version - {facts}",
    ]
    assert f"is not in measured versions ({label})" in captured.err


@pytest.mark.parametrize(("printed", "exit_code", "diagnostic"), [
    ("@measured", 1, "agy --version exited non-zero"),
    ("agy version PLANTED-RAW-OUTPUT", 0, "agy --version did not report a well-formed version"),
], ids=["measured-version-nonzero-exit", "malformed-output"])
def test_real_native_version_callback_names_each_failure_through_gate(
        tmp_path, monkeypatch, capsys, printed, exit_code, diagnostic):
    """#2220 Codex pass 2: the REAL callback, through the gate, keeps a failing run and
    format drift apart, prints neither's raw output, and exits 1."""
    script = load_script()
    pin_run(script)
    from lib import agy_run
    from lib.host_update import probe_native

    printed = printed.replace("@measured", agy_run.AGY_MEASURED_VERSIONS[-1])
    label = agy_run.measured_versions_label()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_agy = fake_bin / "agy"
    fake_agy.write_text(f"#!/bin/sh\necho '{printed}'\nexit {exit_code}\n", encoding="utf-8")
    fake_agy.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    assert shutil.which("agy") == str(fake_agy)

    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(
        argv, callbacks={("ambient-session", "version"): probe_native.version}, verifier=verified,
    )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        f"AGY_PROBE_GATE: authorized - fixture verifier ({REFERENCE})",
        f"AGY_PROBE: failed - {diagnostic} (measured: {label})",
    ]
    assert "PLANTED-RAW-OUTPUT" not in captured.out + captured.err


def test_head_moved_between_checks_refuses_at_invoke(tmp_path, capsys):
    """Item 4: invoke re-reads the head; code that moved after the first check refuses."""
    script = load_script()
    pin_run(script)
    heads = iter([HEAD, OTHER_HEAD])
    script.code_head = lambda: next(heads)
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    assert script.main(argv, callbacks=calls.table(), verifier=verified) == 1
    assert calls.seen == []
    assert capsys.readouterr().out == "AGY_PROBE_GATE: refused - record reviewed a different code head\n"


def test_invoke_requires_clock_and_head():
    """Item 4: no default clock or head; reuse of the binding's earlier values is impossible."""
    import inspect
    params = inspect.signature(pa.invoke).parameters
    assert params["clock"].default is inspect.Parameter.empty
    assert params["head"].default is inspect.Parameter.empty


def test_record_replaced_after_check_refuses_at_invoke(tmp_path):
    """invoke() re-validates: a record swapped between check and launch refuses."""
    ruling = write(tmp_path, record())
    binding = pa.Binding(head=HEAD, lane="ambient-session", operation="version", run=RUN,
                         now=datetime(2026, 12, 11, 12, tzinfo=timezone.utc))
    assert pa.decide(ruling, binding).authorized
    write(tmp_path, record(reviewed_head=OTHER_HEAD))
    calls = Calls()
    decision, result = pa.invoke(ruling, binding, calls.table(), clock=lambda: NOW_DT, head=lambda: HEAD)
    assert decision.verdict is pa.Verdict.REFUSED and result is None and calls.seen == []


def test_symlinked_and_oversize_records_refuse(tmp_path, capsys):
    real = write(tmp_path, record())
    link = tmp_path / "link.json"
    link.symlink_to(real)
    assert link.is_symlink()
    calls = Calls()
    code, _ = run(load_script(), link, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    big = tmp_path / "big.json"
    big.write_text(json.dumps(record(padding="x" * (pa.MAX_RECORD_BYTES + 1))))
    assert big.stat().st_size > pa.MAX_RECORD_BYTES
    code, _ = run(load_script(), big, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])


def test_unavailable_head_is_unknown_not_authorized(tmp_path, capsys, monkeypatch):
    script = load_script()
    monkeypatch.setattr(script, "code_head", lambda: None)
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(argv, callbacks=calls.table(), verifier=verified)
    assert (code, calls.seen) == (4, [])
    assert capsys.readouterr().out.startswith("AGY_PROBE_GATE: unknown - code head unavailable")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_default_head_is_this_checkout(tmp_path):
    """Run from another directory: the default head is the CPP checkout's, not the cwd's."""
    git = shutil.which("git")
    assert git is not None
    expected = subprocess.run([git, "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    if expected.returncode != 0:
        pytest.skip("not a git checkout")
    ruling = write(tmp_path, record(reviewed_head=expected.stdout.strip()))
    result = subprocess.run([sys.executable, str(ROOT / "scripts/agy-native-probe.py"), "check",
                             "--lane", "ambient-session", "--operation", "version", "--run", RUN,
                             "--now", NOW, "--ruling", str(ruling)],
                            capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("AGY_PROBE_GATE: authorized")


@pytest.mark.parametrize("flag", [["--head", HEAD], ["--now", NOW]])
def test_run_refuses_caller_supplied_head_or_clock(flag, tmp_path, capsys):
    """An old head or an in-window instant must not be injectable into run."""
    script = load_script()
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record())), *flag]
    code = script.main(argv, callbacks=calls.table(), verifier=verified)
    assert (code, calls.seen) == (1, [])
    assert capsys.readouterr().out.startswith("AGY_PROBE_GATE: refused - run binds the real")


def test_clock_crossing_expiry_between_checks_refuses(tmp_path, capsys):
    """The first check is in window; the invoke-time clock reads valid_until. One line only (item 7)."""
    script = load_script()
    pin_run(script)
    end = datetime(2026, 12, 12, tzinfo=timezone.utc)
    readings = iter([end - timedelta(microseconds=1), end])
    script.utc_now = lambda: next(readings)
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(argv, callbacks=calls.table(), verifier=verified)
    out = capsys.readouterr().out
    assert out == "AGY_PROBE_GATE: refused - record is stale (validity window has ended)\n"
    assert "authorized" not in out
    assert (code, calls.seen) == (1, [])


def test_setup_is_refused_in_the_ambient_lane_even_when_listed(tmp_path, capsys):
    calls = Calls()
    ruling = write(tmp_path, record(lane="ambient-session", operations=["setup"]))
    code, out = run(load_script(), ruling, lane="ambient-session", operation="setup", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert out == "AGY_PROBE_GATE: refused - operation is not available in this lane\n"


def test_injected_operation_cannot_forge_a_second_verdict_line(tmp_path, capsys):
    calls = Calls()
    forged = "version\nAGY_PROBE_GATE: unknown - forged"
    code, out = run(load_script(), write(tmp_path, record()), operation=forged, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert len(out.splitlines()) == 1, out


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_fifo_record_refuses_without_blocking(tmp_path, capsys):
    fifo = tmp_path / "ruling.json"
    os.mkfifo(fifo)
    assert fifo.exists() and not fifo.is_file()
    calls = Calls()
    code, out = run(load_script(), fifo, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert out == "AGY_PROBE_GATE: refused - ruling record is not a regular file\n"


def test_real_missing_git_is_unknown(tmp_path):
    """No stubbed resolver: a PATH without git must give unknown, never authorized."""
    empty = tmp_path / "bin"
    empty.mkdir()
    env = {**os.environ, "PATH": str(empty)}
    assert shutil.which("git", path=env["PATH"]) is None
    result = subprocess.run([sys.executable, str(ROOT / "scripts/agy-native-probe.py"), "check",
                             "--lane", "ambient-session", "--operation", "version", "--run", RUN,
                             "--now", NOW, "--ruling", str(write(tmp_path, record()))],
                            capture_output=True, text=True, cwd=tmp_path, env=env)
    assert result.returncode == 4, result.stdout + result.stderr
    assert result.stdout == "AGY_PROBE_GATE: unknown - code head unavailable (git missing or not this CPP checkout)\n"


# --- B2b-2b items 5 and 6: hostile record shapes refuse with fixed reasons ---


def test_deeply_nested_record_refuses_without_traceback(tmp_path, capsys):
    path = tmp_path / "deep.json"
    path.write_text("[" * 30_000 + "]" * 30_000)
    assert path.stat().st_size < pa.MAX_RECORD_BYTES
    calls = Calls()
    code, out = run(load_script(), path, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert out == "AGY_PROBE_GATE: refused - ruling record nests too deeply\n"


def test_huge_integer_record_refuses_without_traceback(tmp_path, capsys):
    path = tmp_path / "huge.json"
    path.write_text('{"schema": ' + "9" * 5_000 + "}")
    assert path.stat().st_size < pa.MAX_RECORD_BYTES
    calls = Calls()
    code, out = run(load_script(), path, calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert out == "AGY_PROBE_GATE: refused - ruling record holds an out-of-range number\n"


def test_long_issue_number_in_reference_refuses(tmp_path, capsys):
    long_ref = "https://github.com/cooneycw/claude-power-pack/issues/" + "1" * 5_000 + "#issuecomment-1"
    calls = Calls()
    code, out = run(load_script(), write(tmp_path, record(reference=long_ref)), calls=calls, capsys=capsys)
    assert (code, calls.seen) == (1, [])
    assert out == "AGY_PROBE_GATE: refused - reference is not a claude-power-pack issue comment URL\n"


def test_symlinked_parent_resolves_to_the_file_actually_read(tmp_path, capsys):
    """Item 6: a symlinked parent is resolved once; the read is the resolved file."""
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    write(real_dir, record())
    alias = tmp_path / "alias"
    alias.symlink_to(real_dir, target_is_directory=True)
    assert alias.is_symlink() and (alias / "ruling.json").is_file()
    calls = Calls()
    code, _ = run(load_script(), alias / "ruling.json", calls=calls, capsys=capsys)
    assert (code, calls.seen) == (0, ["version"])


def test_parent_swapped_for_symlink_after_resolution_refuses(tmp_path, monkeypatch):
    """Item 6: a directory replaced by a symlink between resolve and open is never followed."""
    good = tmp_path / "good"
    good.mkdir()
    write(good, record())
    evil = tmp_path / "evil"
    evil.mkdir()
    write(evil, record(run="evil"))
    real_realpath = os.path.realpath

    def swap_then_resolve(path, *args, **kwargs):
        resolved = real_realpath(path, *args, **kwargs)
        if resolved == str(good):
            good.rename(tmp_path / "moved")
            good.symlink_to(evil, target_is_directory=True)
        return resolved

    monkeypatch.setattr(pa.os.path, "realpath", swap_then_resolve)
    loaded = pa.read_record(good / "ruling.json")
    assert good.is_symlink()  # precondition: the swap happened
    assert isinstance(loaded, pa.Decision)
    assert loaded.verdict is pa.Verdict.REFUSED
    assert loaded.reason == "ruling record path changed to a symlink while opening"


# --- B2b-2b items 3 and 10: the real resolver in fixture-owned checkouts ---

GATE_FILES = ("scripts/agy-native-probe.py", "lib/agy_run.py", "lib/source_fingerprint.py",
              "lib/host_update/__init__.py", "lib/host_update/probe_authority.py",
              "lib/host_update/probe_ruling.py", "lib/host_update/probe_native.py")


def _git(*args, cwd):
    git = shutil.which("git")
    assert git is not None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    result = subprocess.run([git, *args], cwd=cwd, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def gate_repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    repo = tmp_path / "cpp"
    for name in GATE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("add", "-A", cwd=repo)
    _git("commit", "-q", "-m", "fixture", cwd=repo)
    return repo


def _check(checkout: Path, ruling: Path, cwd: Path):
    return subprocess.run([sys.executable, str(checkout / "scripts/agy-native-probe.py"), "check",
                           "--lane", "ambient-session", "--operation", "version", "--run", RUN,
                           "--now", NOW, "--ruling", str(ruling)],
                          capture_output=True, text=True, cwd=cwd)


def test_default_head_from_a_linked_worktree(gate_repo, tmp_path):
    linked = tmp_path / "linked"
    _git("worktree", "add", "-q", "-b", "side", str(linked), cwd=gate_repo)
    (linked / "extra.txt").write_text("x")
    _git("add", "extra.txt", cwd=linked)
    _git("commit", "-q", "-m", "side", cwd=linked)
    head = _git("rev-parse", "HEAD", cwd=linked)
    assert head != _git("rev-parse", "HEAD", cwd=gate_repo)  # precondition: distinct heads
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    good = _check(linked, write(tmp_path, record(reviewed_head=head)), outside)
    assert good.returncode == 0, good.stdout + good.stderr
    main_head = _git("rev-parse", "HEAD", cwd=gate_repo)
    bad = _check(linked, write(tmp_path, record(reviewed_head=main_head)), outside)
    assert bad.stdout == "AGY_PROBE_GATE: refused - record reviewed a different code head\n"


def test_default_head_from_a_depth1_tree0_partial_clone(gate_repo, tmp_path):
    _git("config", "uploadpack.allowFilter", "true", cwd=gate_repo)
    clone = tmp_path / "partial"
    _git("clone", "-q", "--depth=1", "--filter=tree:0", f"file://{gate_repo}", str(clone), cwd=tmp_path)
    assert _git("rev-parse", "--is-shallow-repository", cwd=clone) == "true"
    assert _git("config", "remote.origin.partialclonefilter", cwd=clone) == "tree:0"
    head = _git("rev-parse", "HEAD", cwd=clone)
    result = _check(clone, write(tmp_path, record(reviewed_head=head)), tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_copy_inside_another_repository_has_no_head(gate_repo, tmp_path):
    """Item 3: a nested export must not borrow the enclosing repository's HEAD."""
    outer = tmp_path / "outer"
    shutil.copytree(gate_repo, outer / "vendored", ignore=shutil.ignore_patterns(".git"))
    _git("init", "-q", "-b", "main", cwd=outer)
    _git("add", "-A", cwd=outer)
    _git("commit", "-q", "-m", "outer", cwd=outer)
    head = _git("rev-parse", "HEAD", cwd=outer)
    assert not (outer / "vendored" / ".git").exists()  # precondition: nested copy, not a checkout
    result = _check(outer / "vendored", write(tmp_path, record(reviewed_head=head)), tmp_path)
    assert result.returncode == 4
    assert result.stdout == "AGY_PROBE_GATE: unknown - code head unavailable (git missing or not this CPP checkout)\n"


def _load_from(checkout: Path):
    spec = importlib.util.spec_from_file_location("agy_probe_fixture", checkout / "scripts/agy-native-probe.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("edit", ["lib/host_update/probe_authority.py", "lib/agy_run.py",
                                  "scripts/agy-native-probe.py", "lib/host_update/probe_native.py",
                                  "lib/source_fingerprint.py"])
def test_run_refuses_when_gate_code_differs_from_head(gate_repo, edit, tmp_path, capsys):
    """Item 3: HEAD alone does not prove the executing gate files are HEAD's."""
    module = _load_from(gate_repo)
    assert module.ROOT == gate_repo.resolve()
    assert module.gate_code_state() is None  # precondition: clean fixture
    target = gate_repo / edit
    target.write_text((target.read_text() if target.exists() else "") + "\n# drift\n")
    head = _git("rev-parse", "HEAD", cwd=gate_repo)
    module.utc_now = lambda: NOW_DT
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record(reviewed_head=head)))]
    code = module.main(argv, callbacks=calls.table(), verifier=verified)
    assert (code, calls.seen) == (1, [])
    assert capsys.readouterr().out == f"AGY_PROBE_GATE: refused - gate code differs from HEAD ({edit})\n"


def test_run_in_clean_fixture_checkout_reaches_the_callback(gate_repo, tmp_path, capsys):
    """The other verdict of the state check: a clean checkout at the ruled head runs."""
    module = _load_from(gate_repo)
    head = _git("rev-parse", "HEAD", cwd=gate_repo)
    module.utc_now = lambda: NOW_DT
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record(reviewed_head=head)))]
    assert module.main(argv, callbacks=calls.table(), verifier=verified) == 0
    assert calls.seen == ["version"]
    capsys.readouterr()


# --- B2b-2b item 1: the cited comment is a current owner-account ruling ---

from lib.host_update import probe_ruling as pr  # noqa: E402

BINDING = pa.Binding(head=HEAD, lane="ambient-session", operation="version", run=RUN, now=NOW_DT)
RULING_LINE = (f"AGY-PROBE-RULING: run={RUN} head={HEAD} lane=ambient-session "
               f"operations={','.join(sorted(pa.OPERATIONS))} valid_until=2026-12-12T00:00:00Z")


def comment(**overrides):
    base = {"id": 1, "issue_url": "https://api.github.com/repos/cooneycw/claude-power-pack/issues/1889",
            "user": {"login": "cooneycw"}, "author_association": "OWNER",
            "created_at": "2026-12-11T10:00:00Z", "body": f"Ruling for the live probe.\n\n{RULING_LINE}\n"}
    base.update(overrides)
    return base


def fetcher(cited, later=()):
    def fetch(endpoint, paginate):
        if endpoint.endswith("/issues/comments/1"):
            assert not paginate
            return cited
        assert endpoint.endswith("/issues/1889/comments?per_page=100") and paginate
        return [cited, *later]
    return fetch


def test_verifier_accepts_the_matching_owner_comment():
    decision = pr.verify(record(), BINDING, fetch=fetcher(comment()))
    assert decision.verdict is pa.Verdict.AUTHORIZED
    assert decision.reason == pr.VERIFIED


VERIFIER_REFUSALS = {
    "other-issue": (dict(issue_url="https://api.github.com/repos/cooneycw/claude-power-pack/issues/1886"),
                    "cited comment is not on issue #1889"),
    "other-repo": (dict(issue_url="https://api.github.com/repos/someone/fork/issues/1889"),
                   "cited comment is not on issue #1889"),
    "other-author": (dict(user={"login": "someone-else"}), "cited comment was not posted by the owner account"),
    "not-owner-association": (dict(author_association="COLLABORATOR"),
                              "cited comment was not posted by the owner account"),
    "no-ruling-line": (dict(body="approved"), "cited comment does not carry exactly one ruling line"),
    "two-ruling-lines": (dict(body=RULING_LINE + "\n" + RULING_LINE),
                         "cited comment does not carry exactly one ruling line"),
    "other-run": (dict(body=RULING_LINE.replace(f"run={RUN}", "run=another")),
                  "cited comment's ruling line does not match the record's run"),
    "other-head": (dict(body=RULING_LINE.replace(HEAD, OTHER_HEAD)),
                   "cited comment's ruling line does not match the record's head"),
    "other-lane": (dict(body=RULING_LINE.replace("lane=ambient-session", "lane=dedicated-file-token")),
                   "cited comment's ruling line does not match the record's lane"),
    "fewer-operations": (dict(body=RULING_LINE.replace(f"operations={','.join(sorted(pa.OPERATIONS))}",
                                                       "operations=version")),
                         "cited comment's ruling line does not match the record's operations"),
    "other-end": (dict(body=RULING_LINE.replace("2026-12-12T00:00:00Z", "2026-12-18T00:00:00Z")),
                  "cited comment's ruling line does not match the record's valid_until"),
}


@pytest.mark.parametrize("name", sorted(VERIFIER_REFUSALS))
def test_verifier_refuses_a_comment_that_is_not_this_ruling(name):
    overrides, reason = VERIFIER_REFUSALS[name]
    assert comment(**overrides) != comment()  # precondition: the input differs
    decision = pr.verify(record(), BINDING, fetch=fetcher(comment(**overrides)))
    assert (decision.verdict, decision.reason) == (pa.Verdict.REFUSED, reason)


@pytest.mark.parametrize("body", [f"AGY-PROBE-REVOKE: run={RUN}",
                                  RULING_LINE.replace("operations=", "operations=version")])
def test_verifier_refuses_a_superseded_ruling(body):
    later = comment(id=2, created_at="2026-12-11T11:00:00Z", body=body)
    decision = pr.verify(record(), BINDING, fetch=fetcher(comment(), [later]))
    assert decision.reason == "a later owner comment supersedes or revokes this run's ruling"


@pytest.mark.parametrize("later", [
    comment(id=2, created_at="2026-12-11T09:00:00Z", body=f"AGY-PROBE-REVOKE: run={RUN}"),
    comment(id=2, created_at="2026-12-11T11:00:00Z", body="AGY-PROBE-REVOKE: run=another-run"),
    comment(id=2, created_at="2026-12-11T11:00:00Z", user={"login": "x"}, author_association="NONE",
            body=f"AGY-PROBE-REVOKE: run={RUN}"),
])
def test_verifier_ignores_earlier_unrelated_or_foreign_comments(later):
    assert pr.verify(record(), BINDING, fetch=fetcher(comment(), [later])).authorized


def test_verifier_unreachable_github_is_unknown_never_verified():
    def down(_endpoint, _paginate):
        raise pr.FetchError("gh api exited 1")
    decision = pr.verify(record(), BINDING, fetch=down)
    assert decision.verdict is pa.Verdict.UNKNOWN


def test_verifier_supersession_listing_unreadable_is_unknown():
    def half(endpoint, paginate):
        if paginate:
            raise pr.FetchError("gh api exited 1")
        return comment()
    assert pr.verify(record(), BINDING, fetch=half).verdict is pa.Verdict.UNKNOWN


def test_gh_fetch_failure_is_a_fetch_error(tmp_path, monkeypatch):
    """The real fetch with a fixture gh on PATH (no real gh is run): failure raises FetchError."""
    fake = tmp_path / "bin"
    fake.mkdir()
    gh = fake / "gh"
    gh.write_text("#!/bin/sh\necho 'HTTP 502' >&2\nexit 1\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake))
    assert shutil.which("gh") == str(gh)
    with pytest.raises(pr.FetchError):
        pr.gh_fetch("repos/cooneycw/claude-power-pack/issues/comments/1", False)


# --- B2b-2b item 9: each committed BAD control case refuses for ITS reason ---

CONTROL = ROOT / "controls" / "agy-native-probe-gate"
CONTROL_REASONS = {
    "bad-missing-ruling": "no recorded ruling at the given path",
    "bad-wrong-head": "record reviewed a different code head",
    "bad-stale": "record is stale (validity window has ended)",
    "bad-wrong-lane": "record authorizes a different lane",
    "bad-operation-not-authorized": "operation is not authorized",
    "bad-nested-json": "ruling record nests too deeply",
}


def test_every_bad_control_case_refuses_with_its_own_reason():
    spec = json.loads((CONTROL / "control.json").read_text())
    bad = {case["name"]: case for case in spec["cases"] if case["expect"] == "BAD"}
    assert set(bad) == set(CONTROL_REASONS), "a BAD case without a pinned reason, or a stale pin"
    for name, case in bad.items():
        assert case.get("expected_exit") == 1, name
        argv = [part.replace("{gate}", str(ROOT / spec["gate"])).replace("{case}", str(CONTROL / case["input"]))
                for part in spec["invocation"]]
        result = subprocess.run([sys.executable, *argv[1:]], capture_output=True, text=True)
        assert (result.returncode, result.stdout) == (1, f"AGY_PROBE_GATE: refused - {CONTROL_REASONS[name]}\n"), name


# --- counter-model pass 1 fixes ---


def test_neighbour_adapter_change_is_not_gate_code(gate_repo, tmp_path, capsys):
    """F3: a change to a non-gate file in lib/host_update must not refuse the probe."""
    neighbour = gate_repo / "lib/host_update/pi_adapter.py"
    neighbour.write_text("X = 1\n")
    _git("add", "-A", cwd=gate_repo)
    _git("commit", "-q", "-m", "neighbour", cwd=gate_repo)
    neighbour.write_text("X = 2\n")
    (gate_repo / "lib/host_update/untracked_neighbour.py").write_text("")
    module = _load_from(gate_repo)
    assert module.gate_code_state() is None


def test_skip_worktree_cannot_hide_a_gate_change(gate_repo):
    """F3: bytes are compared with HEAD's blob, so index flags hide nothing."""
    target = "lib/host_update/probe_authority.py"
    _git("update-index", "--skip-worktree", target, cwd=gate_repo)
    (gate_repo / target).write_text((gate_repo / target).read_text() + "\n# hidden\n")
    assert _git("status", "--porcelain", cwd=gate_repo) == ""  # precondition: status sees nothing
    decision = _load_from(gate_repo).gate_code_state()
    assert decision is not None and decision.reason == f"gate code differs from HEAD ({target})"


def test_expiry_during_comment_verification_refuses(tmp_path):
    """F1: the clock is re-read AFTER the slow verifier, before the launch."""
    end = datetime(2026, 12, 12, tzinfo=timezone.utc)
    readings = iter([end - timedelta(seconds=1), end])
    calls = Calls()
    decision, _ = pa.invoke(write(tmp_path, record()), BINDING, calls.table(), clock=lambda: next(readings),
                            head=lambda: HEAD, verify=verified)
    assert decision.reason == "record is stale (validity window has ended)" and calls.seen == []


def test_record_changed_during_comment_verification_refuses(tmp_path):
    ruling = write(tmp_path, record())

    def swap(_record, _binding):
        write(tmp_path, record(operations=["version", "help"]))
        return verified(_record, _binding)

    calls = Calls()
    decision, _ = pa.invoke(ruling, BINDING, calls.table(), clock=lambda: NOW_DT, head=lambda: HEAD, verify=swap)
    assert decision.reason == "ruling record changed while its comment was verified" and calls.seen == []


def test_verifier_listing_without_the_cited_comment_is_unknown():
    def fetch(endpoint, paginate):
        return [] if paginate else comment()
    decision = pr.verify(record(), BINDING, fetch=fetch)
    assert (decision.verdict, decision.reason) == (pa.Verdict.UNKNOWN,
                                                   "issue comment listing does not contain the cited comment")


@pytest.mark.parametrize("bad", [{"id": 3, "body": f"AGY-PROBE-REVOKE: run={RUN}"},
                                 {"created_at": "2026-12-11T11:00:00Z", "body": "x"},
                                 # pass-2 F2: a later OWNER comment we cannot read
                                 comment(id=2, created_at="2026-12-11T11:00:00Z", body=None),
                                 comment(id=2, created_at="2026-12-11T11:00:00Z", user=None),
                                 comment(id=2, created_at="", body=f"AGY-PROBE-REVOKE: run={RUN}"),
                                 comment(id=2, created_at="2026-12-11T11:00:00Z", author_association=None)])
def test_verifier_unplaceable_comment_is_unknown(bad):
    decision = pr.verify(record(), BINDING, fetch=fetcher(comment(), [bad]))
    assert decision.reason == "an issue comment has an unexaminable id, author, body or creation time"


def test_verifier_cited_comment_edited_between_reads_refuses():
    def fetch(endpoint, paginate):
        return [comment(body="edited")] if paginate else comment()
    assert pr.verify(record(), BINDING, fetch=fetch).reason == "cited comment changed between the two reads"


@pytest.mark.parametrize("other_id,authorized", [(0, True), (2, False)])
def test_verifier_same_second_order_uses_comment_id(other_id, authorized):
    """F6: same creation second; only a HIGHER id is later."""
    same = comment(id=other_id, body=f"AGY-PROBE-REVOKE: run={RUN}")
    assert pr.verify(record(), BINDING, fetch=fetcher(comment(), [same])).authorized is authorized


def test_script_runs_directly_by_its_shebang(tmp_path):
    """F7: the executable script keeps a working shebang."""
    script = ROOT / "scripts/agy-native-probe.py"
    assert os.access(script, os.X_OK)
    result = subprocess.run([str(script), "check", "--lane", "ambient-session", "--operation", "version",
                             "--run", RUN, "--head", HEAD, "--now", NOW], capture_output=True, text=True)
    assert (result.returncode, result.stdout) == (1, "AGY_PROBE_GATE: refused - no recorded ruling supplied\n")


# --- counter-model pass 2 fixes ---


def test_verifier_requires_the_exact_github_issue_url():
    """Pass-2 F1: a suffix match would accept an Enterprise host's same-named issue."""
    enterprise = comment(issue_url="https://ghe.example.invalid/api/v3/repos/cooneycw/claude-power-pack/issues/1889")
    assert enterprise["issue_url"].endswith("/repos/cooneycw/claude-power-pack/issues/1889")  # precondition
    assert pr.verify(record(), BINDING, fetch=fetcher(enterprise)).reason == "cited comment is not on issue #1889"


def test_gh_fetch_pins_github_com_and_drops_an_inherited_gh_host(tmp_path, monkeypatch):
    """Pass-2 F1: the real fetch with a fixture gh records the argv and GH_HOST it receives."""
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "gh.log"
    gh = fake / "gh"
    gh.write_text(f"#!/bin/sh\necho \"$* GH_HOST=${{GH_HOST:-unset}}\" > {log}\necho '{{}}'\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake))
    assert shutil.which("gh") == str(gh)  # precondition: only the fixture gh is reachable
    monkeypatch.setenv("GH_HOST", "ghe.example.invalid")
    assert pr.gh_fetch("repos/cooneycw/claude-power-pack/issues/comments/1", False) == {}
    assert log.read_text().strip() == ("api --hostname github.com repos/cooneycw/claude-power-pack/issues/comments/1 "
                                       "GH_HOST=unset")


def test_cited_comment_with_unexaminable_fields_is_unknown():
    decision = pr.verify(record(), BINDING, fetch=fetcher(comment(created_at="yesterday")))
    assert decision.verdict is pa.Verdict.UNKNOWN


def test_a_crashing_native_step_still_gives_one_verdict(tmp_path, capsys):
    """Pass-2 F3: an unexpected exception inside a step is a failure line, never a traceback."""
    script = load_script()
    pin_run(script)

    def crashes(_binding):
        raise TypeError("list indices must be integers")

    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record()))]
    code = script.main(argv, callbacks={("ambient-session", "version"): crashes}, verifier=verified)
    assert code == 1
    assert capsys.readouterr().out.splitlines() == [
        f"AGY_PROBE_GATE: authorized - fixture verifier ({REFERENCE})",
        "AGY_PROBE: failed - native step raised TypeError"]


# --- counter-model pass 3 fixes (owner-approved 4th pass) ---


def test_gate_file_changed_during_comment_lookup_refuses(gate_repo, tmp_path, capsys):
    """Pass-3 F1: the gate-file comparison is repeated at launch, after the slow lookup."""
    module = _load_from(gate_repo)
    head = _git("rev-parse", "HEAD", cwd=gate_repo)
    module.utc_now = lambda: NOW_DT
    target = gate_repo / "lib/host_update/probe_native.py"

    def edits_during_lookup(record_, binding):
        target.write_text(target.read_text() + "\n# edited mid-lookup\n")
        return verified(record_, binding)

    assert module.gate_code_state() is None  # precondition: clean before the lookup
    calls = Calls()
    argv = ["run", "--lane", "ambient-session", "--operation", "version", "--run", RUN,
            "--ruling", str(write(tmp_path, record(reviewed_head=head)))]
    assert module.main(argv, callbacks=calls.table(), verifier=edits_during_lookup) == 1
    assert calls.seen == []
    assert capsys.readouterr().out == ("AGY_PROBE_GATE: refused - gate code differs from HEAD "
                                       "(lib/host_update/probe_native.py)\n")


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_gh_fetch_undecodable_output_is_a_fetch_error(stream, tmp_path, monkeypatch):
    """Pass-3 F3: non-UTF-8 bytes from gh become FetchError (unknown), never a traceback."""
    fake = tmp_path / "bin"
    fake.mkdir()
    gh = fake / "gh"
    redirect = "" if stream == "stdout" else " >&2"
    gh.write_text(f"#!/bin/sh\nprintf '\\377\\376'{redirect}\nexit 0\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake))
    assert shutil.which("gh") == str(gh)  # precondition: only the fixture gh is reachable
    raw = subprocess.run([str(gh)], capture_output=True).__getattribute__(stream)
    assert raw == b"\xff\xfe"  # precondition: the fixture really emits invalid UTF-8
    with pytest.raises(pr.FetchError):
        pr.gh_fetch("repos/cooneycw/claude-power-pack/issues/comments/1", False)
