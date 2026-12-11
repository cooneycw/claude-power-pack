"""Committed negative controls for tests/negative_control_structure.py (#2041).

The structural check replaced six full real-control harness runs. A check that
cannot fail is not evidence, so each defect it exists to catch is constructed
here against a copy of a real registration, and the check must name it.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from tests.negative_control_structure import ROOT, structure_problems

FILE_CONTROL = "controls/check-test-binary-guards"
FILE_SOURCE = "scripts/check-test-binary-guards.py"
NEIGHBOUR_SOURCE = "scripts/check-negative-controls.py"
MAKE_CONTROL = "controls/cpp-update-host-refresh"
MAKE_TARGET = "host-update-command-check"


def _copy_registration(tmp_path: Path, control: str, sources: list[str]) -> Path:
    root = tmp_path / "tree"
    shutil.copytree(ROOT / control, root / control)
    for rel in sources:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    return root


def _rewrite_manifest(root: Path, control: str, **changes) -> None:
    path = root / control / "control.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    spec.update(changes)
    path.write_text(json.dumps(spec), encoding="utf-8")


def test_an_intact_copy_is_sound(tmp_path: Path) -> None:
    """The positive half: without it every red below could be a broken copy."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE) == []
    root = _copy_registration(tmp_path / "make", MAKE_CONTROL, ["Makefile"])
    assert structure_problems(root, MAKE_CONTROL, "Makefile", make_target=MAKE_TARGET) == []


def test_a_deleted_marker_fails_although_control_json_is_still_on_disk(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    source = root / FILE_SOURCE
    text = source.read_text(encoding="utf-8")
    marker = f"#: NEGATIVE-CONTROL: {FILE_CONTROL}\n"
    assert text.count(marker) == 1, "precondition: exactly one marker to delete"
    source.write_text(text.replace(marker, ""), encoding="utf-8")
    assert (root / FILE_CONTROL / "control.json").is_file(), "precondition: manifest still present"

    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE)
    assert len(problems) == 1 and problems[0].startswith(f"no registration for {FILE_CONTROL}"), problems


def test_a_manifest_bound_to_a_neighbouring_gate_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE, NEIGHBOUR_SOURCE])
    _rewrite_manifest(root, FILE_CONTROL, gate=NEIGHBOUR_SOURCE)
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE)
    assert problems == [
        f"manifest binds gate {NEIGHBOUR_SOURCE}, but the registration lives in {FILE_SOURCE}"
    ], problems


def test_a_marker_moved_to_the_neighbouring_source_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE, NEIGHBOUR_SOURCE])
    marker = f"#: NEGATIVE-CONTROL: {FILE_CONTROL}\n"
    gate = root / FILE_SOURCE
    gate.write_text(gate.read_text(encoding="utf-8").replace(marker, ""), encoding="utf-8")
    neighbour = root / NEIGHBOUR_SOURCE
    neighbour.write_text(marker + neighbour.read_text(encoding="utf-8"), encoding="utf-8")
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE)
    assert any(p.startswith(f"{FILE_CONTROL} is registered in ['{NEIGHBOUR_SOURCE}']") for p in problems), problems


def test_a_manifest_naming_the_wrong_make_target_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, MAKE_CONTROL, ["Makefile"])
    _rewrite_manifest(root, MAKE_CONTROL,
                      gate={"kind": "make-target", "file": "Makefile", "target": "host-update-check"})
    problems = structure_problems(root, MAKE_CONTROL, "Makefile", make_target=MAKE_TARGET)
    assert problems == [
        f"manifest names make target 'host-update-check', expected '{MAKE_TARGET}'"
    ], problems


def test_a_marker_no_longer_directly_above_its_make_rule_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, MAKE_CONTROL, ["Makefile"])
    makefile = root / "Makefile"
    text = makefile.read_text(encoding="utf-8")
    above = f"#: NEGATIVE-CONTROL: {MAKE_CONTROL}\n{MAKE_TARGET}:"
    assert text.count(above) == 1, "precondition: the marker sits directly above its rule"
    makefile.write_text(
        text.replace(above, f"#: NEGATIVE-CONTROL: {MAKE_CONTROL}\nunrelated-target:\n\n{MAKE_TARGET}:"),
        encoding="utf-8")
    problems = structure_problems(root, MAKE_CONTROL, "Makefile", make_target=MAKE_TARGET)
    assert problems == [
        f"the marker for {MAKE_CONTROL} sits above ['unrelated-target'], not '{MAKE_TARGET}'"
    ], problems


def test_a_renamed_or_flipped_pinned_case_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    pinned = {"bad-direct-invocation": "BAD", "good-direct-invocation": "GOOD"}
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=pinned) == []
    flipped = dict(pinned, **{"good-direct-invocation": "BAD"})
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=flipped) == [
        "case good-direct-invocation expects GOOD, pinned BAD"
    ]
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases={"bad-gone": "BAD"}) == [
        "case bad-gone is not declared"
    ]


def test_a_missing_anchor_and_an_empty_matching_signal_fail(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    _rewrite_manifest(root, FILE_CONTROL, anchors=[], detect_signal="x*")
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE)
    assert "control.json declares no anchor, so nothing proves the control can fail" in problems
    assert "detect_signal /x*/ matches empty output" in problems
