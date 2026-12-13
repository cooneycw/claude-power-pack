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

import re
import shutil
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
        assert announced_root(got.stdout).parent.parent == shared.resolve(), "the fixture parent sits beside the neighbour"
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
