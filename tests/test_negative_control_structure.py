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
SIGNAL_CONTROL = "controls/cpp-install-receipt"
SIGNAL_SOURCE = "scripts/cpp-install-receipt.py"
MAKE_CONTROL = "controls/cpp-update-host-refresh"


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
    root = _copy_registration(tmp_path / "signal", SIGNAL_CONTROL, [SIGNAL_SOURCE])
    assert structure_problems(root, SIGNAL_CONTROL, SIGNAL_SOURCE, good_signal=True) == []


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


PINNED = {"bad-direct-invocation": "BAD", "good-direct-invocation": "GOOD"}


def test_a_flipped_pinned_case_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=PINNED) == []
    flipped = dict(PINNED, **{"good-direct-invocation": "BAD"})
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=flipped) == [
        "case good-direct-invocation expects GOOD, pinned BAD"
    ]


def test_a_case_renamed_in_the_manifest_fails_the_original_pin(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = json.loads((root / FILE_CONTROL / "control.json").read_text(encoding="utf-8"))
    for case in spec["cases"]:
        if case["name"] == "bad-direct-invocation":
            case["name"] = "bad-renamed"
    _rewrite_manifest(root, FILE_CONTROL, cases=spec["cases"])
    renamed = json.loads((root / FILE_CONTROL / "control.json").read_text(encoding="utf-8"))
    assert "bad-renamed" in {c["name"] for c in renamed["cases"]}, "precondition: the rename landed"
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=PINNED) == [
        "case bad-direct-invocation is not declared"
    ]


def test_a_pinned_case_redirected_to_a_sibling_input_fails(tmp_path: Path) -> None:
    """Name and expectation unchanged, input pointed at another BAD fixture:
    the gate would score that fixture twice and never run this one (review)."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = json.loads((root / FILE_CONTROL / "control.json").read_text(encoding="utf-8"))
    inputs = {c["name"]: c["input"] for c in spec["cases"]}
    assert inputs["bad-direct-invocation"] != inputs["bad-shifted-exemption"], "precondition"
    for case in spec["cases"]:
        if case["name"] == "bad-direct-invocation":
            case["input"] = inputs["bad-shifted-exemption"]
    _rewrite_manifest(root, FILE_CONTROL, cases=spec["cases"])
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=PINNED)
    assert problems == [
        f"cases bad-direct-invocation and bad-shifted-exemption share input "
        f"{inputs['bad-shifted-exemption']}, so one known input is scored twice and the other "
        "is never run"
    ], problems


def test_a_sibling_input_spelled_through_a_dot_segment_still_fails(tmp_path: Path) -> None:
    """`cases/./x` names the same directory as `cases/x`; a string comparison
    would let the redirect through (second review)."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = json.loads((root / FILE_CONTROL / "control.json").read_text(encoding="utf-8"))
    inputs = {c["name"]: c["input"] for c in spec["cases"]}
    alias = inputs["bad-shifted-exemption"].replace("cases/", "cases/./", 1)
    assert alias != inputs["bad-shifted-exemption"], "precondition: the alias is a different string"
    for case in spec["cases"]:
        if case["name"] == "bad-direct-invocation":
            case["input"] = alias
    _rewrite_manifest(root, FILE_CONTROL, cases=spec["cases"])
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=PINNED)
    assert len(problems) == 1 and problems[0].startswith(
        "cases bad-direct-invocation and bad-shifted-exemption share input"), problems


def test_a_deleted_good_signal_fails_a_caller_that_requires_one(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, SIGNAL_CONTROL, [SIGNAL_SOURCE])
    path = root / SIGNAL_CONTROL / "control.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    assert "good_signal" in spec, "precondition: the real control declares a good_signal"
    del spec["good_signal"]
    path.write_text(json.dumps(spec), encoding="utf-8")
    assert structure_problems(root, SIGNAL_CONTROL, SIGNAL_SOURCE, good_signal=True) == [
        "control.json no longer declares the good_signal this caller requires"
    ]


def test_a_makefile_registration_is_refused_as_out_of_scope(tmp_path: Path) -> None:
    """Make registrations keep their scoped harness run; this check must say
    so rather than report a sound control it did not examine."""
    root = _copy_registration(tmp_path, MAKE_CONTROL, ["Makefile"])
    problems = structure_problems(root, MAKE_CONTROL, "Makefile")
    assert len(problems) == 1 and "out of scope" in problems[0], problems


def test_a_missing_anchor_and_an_empty_matching_signal_fail(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    _rewrite_manifest(root, FILE_CONTROL, anchors=[], detect_signal="x*", good_signal="y*")
    problems = structure_problems(root, FILE_CONTROL, FILE_SOURCE)
    assert "control.json declares no anchor, so nothing proves the control can fail" in problems
    assert "detect_signal /x*/ matches empty output" in problems
    assert "good_signal /y*/ matches empty output" in problems
