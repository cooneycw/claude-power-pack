"""A fixture gate's floor sees only itself (issue #2073).

Nested and parallel fixture gates shared /tmp with real gates, so the
free-space floor charged a no-op fixture for every live neighbour's 20 GiB and
refused it: 63 failures inside #2071's full gate, 58 in a #1972 benchmark run.

Each test plants a LIVE neighbour whose budget no disk can cover, in the parent
the fixture would otherwise share. The control runs the real gate in that
shared parent and must be refused - proving the neighbour is visible, so the
admission that follows is the helper's isolation and not a blind floor.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gate_fixture_tmp
from tests.gate_fixture_tmp import fixture_gate_tmp
from tests.test_gate_tmp import Holder, announced_root, plant_root, run_gate

pytestmark = [
    pytest.mark.skipif(shutil.which("bash") is None, reason="runs the finish gate in bash"),
    pytest.mark.skipif(shutil.which("python3") is None, reason="the gate's scratch library runs python3"),
]

#: More GiB than any filesystem has: charging it always refuses.
_UNCOVERABLE = 10 ** 9
_ROOT = Path(__file__).resolve().parents[1]
_GATE = _ROOT / "scripts/flow-finish-gate.sh"
_REFUSED = re.compile(r"^FLOW_FINISH_GATE_TMP_FLOOR: refused \(.* 2 verified live root\(s\)", re.MULTILINE)
_ADMITTED = re.compile(r"^FLOW_FINISH_GATE_TMP_FLOOR: ok \(.* 1 verified live root\(s\)", re.MULTILINE)


def _shared_parent_with_live_neighbour(parent: Path) -> Holder:
    parent.mkdir(mode=0o700, exist_ok=True)
    neighbour = plant_root(parent, budget=_UNCOVERABLE)
    return Holder(neighbour)


def _assert_neighbour_is_seen(tmp_path: Path, shared: Path) -> None:
    """The negative control: the same gate, sharing the parent, is refused."""
    got, _ = run_gate(tmp_path / "control", TMPDIR=str(shared))
    assert got.returncode == 1, got.stdout + got.stderr
    assert _REFUSED.search(got.stdout), got.stdout
    assert "no gate work started" in got.stdout, got.stdout


def test_a_fixture_gate_is_admitted_beside_a_live_neighbour(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    holder = _shared_parent_with_live_neighbour(shared)
    try:
        (tmp_path / "control").mkdir()
        _assert_neighbour_is_seen(tmp_path, shared)
        (tmp_path / "fixed").mkdir()
        got, _ = run_gate(tmp_path / "fixed", **fixture_gate_tmp(shared))
        assert got.returncode == 0, got.stdout + got.stderr
        assert _ADMITTED.search(got.stdout), got.stdout
        assert announced_root(got.stdout).parent.parent == shared.resolve(), "the parent sits beside the neighbour"
    finally:
        holder.release()


def test_the_default_session_parent_hides_a_neighbour_planted_in_it(tmp_path: Path) -> None:
    """What _gate_env and the raw-environment fixtures use: the per-process
    session directory may hold other fixtures' parents, never their roots."""
    shared = Path(gate_fixture_tmp._session_dir())
    holder = Holder(plant_root(shared, name="cgZ9z", budget=_UNCOVERABLE))
    try:
        (tmp_path / "control").mkdir()
        _assert_neighbour_is_seen(tmp_path, shared)
        (tmp_path / "fixed").mkdir()
        got, _ = run_gate(tmp_path / "fixed", **fixture_gate_tmp())
        assert got.returncode == 0, got.stdout + got.stderr
        assert _ADMITTED.search(got.stdout), got.stdout
        # The gate resolves its parent (pwd -P); a symlinked TMPDIR keeps its spelling here.
        assert announced_root(got.stdout).parent.parent == shared.resolve()
    finally:
        holder.release()
        shutil.rmtree(shared / "cgZ9z", ignore_errors=True)


def test_each_call_gets_its_own_private_parent(tmp_path: Path) -> None:
    first, second = fixture_gate_tmp(tmp_path), fixture_gate_tmp(tmp_path)
    assert first["TMPDIR"] != second["TMPDIR"]
    for env in (first, second):
        parent = Path(env["TMPDIR"])
        assert parent.stat().st_mode & 0o777 == 0o700
        assert list(parent.iterdir()) == []
        assert env["CPP_GATE_TMP_BUDGET_GIB"] == "1" and env["CPP_GATE_TMP_INODE_BUDGET"] == "1000"


def test_a_symlinked_base_still_yields_an_admitted_private_parent(tmp_path: Path) -> None:
    """Counter-model finding (#2073): TMPDIR may name a symlink (macOS /tmp is
    one); the gate reports the resolved path, so comparisons must resolve."""
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    env = fixture_gate_tmp(link)
    assert env["TMPDIR"].startswith(str(link)), "precondition: the helper kept the symlink spelling"
    (tmp_path / "fixed").mkdir()
    got, _ = run_gate(tmp_path / "fixed", **env)
    assert got.returncode == 0, got.stdout + got.stderr
    assert _ADMITTED.search(got.stdout), got.stdout
    root = announced_root(got.stdout)
    assert root.parent.parent == real and root.parent.parent != link


def _invoke_control(control: str, case: str, shared: Path) -> subprocess.CompletedProcess[str]:
    """Run one registered control case under a hostile outer-gate environment:
    a live uncoverable neighbour in TMPDIR, an uncoverable inherited budget,
    and umask 0002 (which would make un-chmodded 0775 parents fail gate-tmp)."""
    spec = json.loads((_ROOT / "controls" / control / "control.json").read_text())
    case_path = str(_ROOT / "controls" / control / "cases" / case)
    cmd = [
        part.replace("{case}", case_path).replace("{gate}", str(_GATE))
        for part in spec["invocation"]
    ]
    env = dict(os.environ)
    env.update(
        TMPDIR=str(shared),
        CPP_GATE_TMP_BUDGET_GIB=str(_UNCOVERABLE),
        CPP_GATE_TMP_INODE_BUDGET=str(_UNCOVERABLE),
    )
    return subprocess.run(
        ["sh", "-c", 'umask 0002; exec "$@"', "--", *cmd],
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    ("control", "case", "expected_rc", "marker"),
    [
        pytest.param(
            "counter-model-enrolment",
            "good-receipt-at-head",
            4,
            "FLOW_FINISH_GATE_TMP_FLOOR: ok",
            marks=pytest.mark.skipif(
                shutil.which("git") is None,
                reason="counter-model-enrolment control requires git",
            ),
        ),
        pytest.param(
            "counter-model-enrolment-selection",
            "good-late-file-for-an-older-head",
            4,
            "FLOW_FINISH_GATE_TMP_FLOOR: ok",
            marks=pytest.mark.skipif(
                shutil.which("git") is None,
                reason="counter-model-enrolment-selection control requires git",
            ),
        ),
        ("flow-finish-gate", "good-all-green", 0, "FLOW_FINISH_GATE_TMP_FLOOR: ok"),
        ("flow-finish-gate", "bad-verify-reds-ON-THE-REAL-REPO-PATH", 1, "FLOW_FINISH_GATE_TMP_FLOOR: ok"),
        pytest.param(
            "flow-cpp-runtime",
            "good-make-only",
            0,
            "FLOW_CPP_RUNTIME_CONTROL: ready",
            marks=pytest.mark.skipif(
                shutil.which("jq") is None,
                reason="flow-cpp-runtime control requires jq",
            ),
        ),
        ("flow-finish-coordination", "good-held", 0, "CPP_COORDINATION_CONTROL: gate ran"),
        ("flow-finish-gate-interrupted", "bad-killed-mid-run", 1, "FLOW_FINISH_GATE_INTERRUPTED_CONTROL: unannounced"),
    ],
)
def test_mode_gate_controls_isolate_scratch_parent_and_budget(
    tmp_path: Path, control: str, case: str, expected_rc: int, marker: str
) -> None:
    """Every MODE=gate negative-control runner must survive a held outer gate,
    an uncoverable inherited budget, and umask 0002 (issue #2073)."""
    shared = tmp_path / "shared"
    holder = _shared_parent_with_live_neighbour(shared)
    try:
        got = _invoke_control(control, case, shared)
        out = got.stdout + got.stderr
        assert got.returncode == expected_rc, out
        assert marker in out, out
        assert "tmp floor:" not in out, out
    finally:
        holder.release()


def test_owner_control_isolates_scratch_parent_and_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """controls/flow-finish-gate-owner must pass a private 0700 TMPDIR (never
    stripping it back to /tmp) and survive beside a live neighbour (#2073)."""
    shared = tmp_path / "shared"
    holder = _shared_parent_with_live_neighbour(shared)
    try:
        # Prove run-case.py passes a private 0700 TMPDIR under shared (not /tmp).
        owner_script = _ROOT / "controls/flow-finish-gate-owner/run-case.py"
        spec = importlib.util.spec_from_file_location("owner_control_tmp_check", owner_script)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        captured_owned: Path | None = None
        captured_tmpdir: Path | None = None
        captured_mode: int | None = None
        captured_budget: tuple[str, str] | None = None

        def _capture_run(
            _self: object, owned: Path, _gate: Path, env: dict[str, str], _started: Path, _sig: int
        ) -> str:
            nonlocal captured_owned, captured_tmpdir, captured_mode, captured_budget
            captured_owned = owned
            captured_tmpdir = Path(env["TMPDIR"])
            captured_mode = captured_tmpdir.stat().st_mode & 0o777
            captured_budget = (env["CPP_GATE_TMP_BUDGET_GIB"], env["CPP_GATE_TMP_INODE_BUDGET"])
            return "FLOW_FINISH_GATE_EXIT=128\n"

        monkeypatch.setenv("TMPDIR", str(shared))
        monkeypatch.setattr(module.tempfile, "tempdir", None)
        monkeypatch.setattr(module.Tracer, "run", _capture_run)
        try:
            rc = module.run(_ROOT / "controls/flow-finish-gate-owner/cases/bad-fork-sigterm", _GATE)
        except module.Unavailable as exc:
            pytest.skip(str(exc))
        assert rc == 1
        assert captured_owned is not None and captured_tmpdir == captured_owned / "t"
        assert captured_tmpdir.resolve().parent.parent == shared.resolve()
        assert captured_mode == 0o700
        assert captured_budget == ("1", "1000")

        # Also exercise the real registered invocation under umask 0002.
        got = _invoke_control("flow-finish-gate-owner", "bad-fork-sigterm", shared)
        out = got.stdout + got.stderr
        if got.returncode == 3 and "FLOW_FINISH_GATE_OWNER_CONTROL: unavailable - " in out:
            pytest.skip(out.strip())
        assert got.returncode == 1, out
        assert "FLOW_FINISH_GATE_OWNER_CONTROL: child-refused" in out, out
    finally:
        holder.release()
