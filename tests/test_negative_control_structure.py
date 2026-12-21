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
MARKER = f"#: NEGATIVE-CONTROL: {FILE_CONTROL}\n"

PINS = {
    **dict.fromkeys(("bad-direct-invocation", "bad-shifted-exemption", "bad-heredoc-quoted-string",
                     "bad-heredoc-comment-boundary", "bad-if-bang-preflight",
                     "bad-hard-and-unrelated-degrading"), "BAD"),
    **dict.fromkeys(("good-direct-invocation", "good-elif-conditional-preflight",
                     "good-separator-shift", "good-degrading-only"), "GOOD"),
}
SIGNAL_PINS = {
    **dict.fromkeys(("good-complete", "good-declined", "good-repaired-nonzero", "good-repaired-offered",
                     "good-repaired-write", "good-repaired-summary", "good-repaired-antigravity",
                     "good-repaired-qwen", "good-absent-agy"), "GOOD"),
    **dict.fromkeys(("bad-nonzero", "bad-missing-offered", "bad-old-green-write-fails",
                     "bad-summary-read", "bad-antigravity-incomplete",
                     "bad-antigravity-missing-dependency", "bad-antigravity-missing-step",
                     "bad-antigravity-missing-reference", "bad-qwen-incomplete",
                     "bad-qwen-missing-dependency", "bad-qwen-missing-step",
                     "bad-qwen-missing-reference", "bad-claimed-absent-agy"), "BAD"),
    **dict.fromkeys(("unknown-absent", "unknown-invalid"), "UNKNOWN"),
}


def _copy_registration(tmp_path: Path, control: str, sources: list[str]) -> Path:
    root = tmp_path / "tree"
    shutil.copytree(ROOT / control, root / control)
    for rel in sources:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    return root


def _manifest(root: Path, control: str) -> dict:
    return json.loads((root / control / "control.json").read_text(encoding="utf-8"))


def _write_manifest(root: Path, control: str, spec: dict) -> None:
    (root / control / "control.json").write_text(json.dumps(spec), encoding="utf-8")


def _file_problems(root: Path) -> list[str]:
    return structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=PINS)


def test_an_intact_copy_is_sound(tmp_path: Path) -> None:
    """The positive half: without it every red below could be a broken copy."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    assert _file_problems(root) == []
    root = _copy_registration(tmp_path / "signal", SIGNAL_CONTROL, [SIGNAL_SOURCE])
    assert structure_problems(root, SIGNAL_CONTROL, SIGNAL_SOURCE, cases=SIGNAL_PINS,
                              good_signal=True) == []


def test_a_deleted_marker_fails_although_control_json_is_still_on_disk(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    source = root / FILE_SOURCE
    text = source.read_text(encoding="utf-8")
    assert text.count(MARKER) == 1, "precondition: exactly one marker to delete"
    source.write_text(text.replace(MARKER, ""), encoding="utf-8")
    assert (root / FILE_CONTROL / "control.json").is_file(), "precondition: manifest still present"

    problems = _file_problems(root)
    assert len(problems) == 1 and problems[0].startswith(f"no registration for {FILE_CONTROL}"), problems


def test_a_manifest_bound_to_a_neighbouring_gate_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE, NEIGHBOUR_SOURCE])
    _write_manifest(root, FILE_CONTROL, dict(_manifest(root, FILE_CONTROL), gate=NEIGHBOUR_SOURCE))
    assert _file_problems(root) == [
        f"manifest binds gate {NEIGHBOUR_SOURCE}, but the registration lives in {FILE_SOURCE}"
    ]


def test_a_marker_moved_to_the_neighbouring_source_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE, NEIGHBOUR_SOURCE])
    gate = root / FILE_SOURCE
    gate.write_text(gate.read_text(encoding="utf-8").replace(MARKER, ""), encoding="utf-8")
    neighbour = root / NEIGHBOUR_SOURCE
    neighbour.write_text(MARKER + neighbour.read_text(encoding="utf-8"), encoding="utf-8")
    problems = _file_problems(root)
    assert any(p.startswith(f"{FILE_CONTROL} is registered 1 time(s), in ['{NEIGHBOUR_SOURCE}']")
               for p in problems), problems


def test_a_second_marker_spelled_with_a_trailing_slash_fails(tmp_path: Path) -> None:
    """The harness strips the slash for `--control`, so both markers select the
    same control and it runs twice (third review)."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    source = root / FILE_SOURCE
    text = source.read_text(encoding="utf-8")
    assert text.count(MARKER) == 1, "precondition: one marker to duplicate"
    source.write_text(text.replace(MARKER, MARKER + f"#: NEGATIVE-CONTROL: {FILE_CONTROL}/\n"),
                      encoding="utf-8")
    assert _file_problems(root) == [
        f"{FILE_CONTROL} is registered 2 time(s), in {[FILE_SOURCE, FILE_SOURCE]}; "
        f"expected once, in {FILE_SOURCE}"
    ]


def test_a_flipped_pinned_case_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    flipped = dict(PINS, **{"good-direct-invocation": "BAD"})
    assert structure_problems(root, FILE_CONTROL, FILE_SOURCE, cases=flipped) == [
        "case good-direct-invocation expects GOOD, pinned BAD"
    ]


def test_a_case_renamed_in_the_manifest_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = _manifest(root, FILE_CONTROL)
    for case in spec["cases"]:
        if case["name"] == "bad-direct-invocation":
            case["name"] = "bad-renamed"
    _write_manifest(root, FILE_CONTROL, spec)
    assert "bad-renamed" in {c["name"] for c in _manifest(root, FILE_CONTROL)["cases"]}, "precondition"
    assert _file_problems(root) == [
        "case bad-renamed is declared but not pinned",
        "case bad-direct-invocation is not declared",
    ]


def test_a_case_replaced_by_a_duplicate_of_its_sibling_fails(tmp_path: Path) -> None:
    """Both pinned names still declared BAD, one scenario silently gone (third review)."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = _manifest(root, FILE_CONTROL)
    direct = next(c for c in spec["cases"] if c["name"] == "bad-direct-invocation")
    spec["cases"] = [dict(direct) if c["name"] == "bad-shifted-exemption" else c for c in spec["cases"]]
    _write_manifest(root, FILE_CONTROL, spec)
    assert [c["name"] for c in _manifest(root, FILE_CONTROL)["cases"]].count(
        "bad-direct-invocation") == 2, "precondition: the duplicate landed"
    assert _file_problems(root) == [
        "case bad-direct-invocation is declared 2 times",
        "case bad-shifted-exemption is not declared",
    ]


def test_a_pinned_case_redirected_to_a_copy_of_a_sibling_fixture_fails(tmp_path: Path) -> None:
    """Name and expectation unchanged, input pointed at a NEW directory holding a
    copy of another BAD fixture: distinct on disk, the failed-write scenario
    never runs, and the gate can still PASS (third review)."""
    root = _copy_registration(tmp_path, SIGNAL_CONTROL, [SIGNAL_SOURCE])
    control = root / SIGNAL_CONTROL
    shutil.copytree(control / "cases" / "bad-nonzero", control / "cases" / "bad-nonzero-copy")
    spec = _manifest(root, SIGNAL_CONTROL)
    for case in spec["cases"]:
        if case["name"] == "bad-old-green-write-fails":
            case["input"] = "cases/bad-nonzero-copy"
    _write_manifest(root, SIGNAL_CONTROL, spec)
    assert (control / "cases" / "bad-nonzero-copy").is_dir(), "precondition: the copy is a real directory"
    assert structure_problems(root, SIGNAL_CONTROL, SIGNAL_SOURCE, cases=SIGNAL_PINS, good_signal=True) == [
        "case bad-old-green-write-fails reads 'cases/bad-nonzero-copy', pinned 'cases/bad-old-green-write-fails'"
    ]


def test_a_pinned_input_spelled_through_a_dot_segment_fails(tmp_path: Path) -> None:
    """`cases/./x` names a real directory, but not the pinned spelling (second review)."""
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = _manifest(root, FILE_CONTROL)
    for case in spec["cases"]:
        if case["name"] == "bad-direct-invocation":
            case["input"] = "cases/./bad-shifted-exemption"
    _write_manifest(root, FILE_CONTROL, spec)
    assert (root / FILE_CONTROL / "cases/./bad-shifted-exemption").is_dir(), "precondition: alias resolves"
    assert _file_problems(root) == [
        "case bad-direct-invocation reads 'cases/./bad-shifted-exemption', pinned 'cases/bad-direct-invocation'"
    ]


def test_an_added_unpinned_case_fails(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, FILE_CONTROL, [FILE_SOURCE])
    spec = _manifest(root, FILE_CONTROL)
    spec["cases"].append({"name": "bad-extra", "input": "cases/bad-direct-invocation", "expect": "BAD"})
    _write_manifest(root, FILE_CONTROL, spec)
    assert _file_problems(root) == ["case bad-extra is declared but not pinned"]


def test_a_deleted_good_signal_fails_a_caller_that_requires_one(tmp_path: Path) -> None:
    root = _copy_registration(tmp_path, SIGNAL_CONTROL, [SIGNAL_SOURCE])
    spec = _manifest(root, SIGNAL_CONTROL)
    assert "good_signal" in spec, "precondition: the real control declares a good_signal"
    del spec["good_signal"]
    _write_manifest(root, SIGNAL_CONTROL, spec)
    assert structure_problems(root, SIGNAL_CONTROL, SIGNAL_SOURCE, cases=SIGNAL_PINS, good_signal=True) == [
        "control.json no longer declares the good_signal this caller requires"
    ]


def test_a_makefile_registration_is_refused_as_out_of_scope(tmp_path: Path) -> None:
    """Make registrations keep their scoped harness run; this check must say
    so rather than report a sound control it did not examine."""
    root = _copy_registration(tmp_path, MAKE_CONTROL, ["Makefile"])
    problems = structure_problems(root, MAKE_CONTROL, "Makefile", cases={})
    assert len(problems) == 1 and "out of scope" in problems[0], problems
