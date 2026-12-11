"""A fast, in-process structural check of one registered negative control (#2041).

Six pytest nodes used to run `scripts/check-negative-controls.py` against an
UNMODIFIED real control and assert only its PASS verdict. The maintained gate
(`make negative-controls`, run by `make verify`, and Woodpecker's strict
`negative-controls` step) already runs every registration with the same
invocation, and its PASS already means every case scored as expected and every
anchor missed every known-bad case. Those nodes were retired in favour of this
check, which asks what the gate's PASS does NOT tell a focused `pytest` run:
that the control is still REGISTERED where it should be, and still bound to
the gate it claims.

What this checks, per control:

* the registration marker is discovered by the harness's own `discover(root)`
  in exactly the expected source file under `scripts/` or `lib/` -
  `control.json` on disk is not enough, because a deleted marker silently
  drops the control from the gate's population (162 -> 161) with no red;
* the manifest's `gate` resolves, through the census rule's `parse_gate`, to
  that same source file, as a file gate;
* it declares an `invocation`, a non-empty `cases` list whose inputs exist and
  are distinct after path resolution (a case redirected to a sibling's input,
  even spelled `cases/./x`, keeps its name and expectation but is never run),
  and at least one anchor whose file exists;
* `detect_signal` and any `good_signal` compile and do not match empty output;
  with `good_signal=True` the manifest must still declare one;
* optionally, the named cases carry the named expectations.

Makefile registrations are OUT OF SCOPE and refused by name: none of the six
converted controls is one, and checking them means re-implementing the
harness's rule-adjacency and invocation validation here. A Makefile control
keeps its scoped harness run.

What it does NOT check: whether the control DISCRIMINATES. That is behaviour,
and it is the gate's job; this check cannot see a gate that stopped catching
its known-bad case. Run `check-negative-controls.py --control <dir> --strict`
for that (docs/scripts/check-negative-controls.md).

`tests/test_negative_control_structure.py` holds the committed negative
controls for this check: each defect above fails it for the named reason.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _harness():
    from tests.test_negative_controls import _load_harness_module

    return _load_harness_module()


def structure_problems(
    root: Path,
    control_rel: str,
    source_rel: str,
    *,
    good_signal: bool = False,
    cases: dict[str, str] | None = None,
) -> list[str]:
    """Every structural defect of `control_rel` under `root`; empty means sound.

    `source_rel` is the `scripts/` or `lib/` file the registration marker must
    live in. `good_signal=True` requires the manifest to declare one. `cases`
    maps case names to the expectation each must still declare (a subset;
    other cases may exist).
    """
    if source_rel == "Makefile":
        return [f"{control_rel}: a Makefile registration is out of scope for this check; "
                "keep its scoped harness run (`--control`)"]
    harness = _harness()
    rule = harness._census_rule()
    if rule is None:
        return ["the census rule could not be loaded, so `gate` cannot be read - UNCHECKED"]

    sources = sorted(
        str(path.resolve().relative_to(root.resolve()))
        for path, control in harness.discover(root)
        if control == control_rel
    )
    if not sources:
        return [f"no registration for {control_rel} is discovered under {root} - "
                f"its control.json alone does not put it in the gate's population"]
    problems: list[str] = []
    if sources != [source_rel]:
        problems.append(f"{control_rel} is registered in {sources}, expected exactly [{source_rel}]")

    manifest = root / control_rel / "control.json"
    try:
        spec = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return problems + [f"control.json unreadable: {exc}"]
    if not isinstance(spec, dict):
        return problems + ["control.json is not a JSON object"]

    gate_ref, why = rule.parse_gate(spec.get("gate", ""))
    if gate_ref is None:
        problems.append(f"gate unreadable: {why}")
    else:
        if gate_ref.file != source_rel:
            problems.append(
                f"manifest binds gate {gate_ref.file}, but the registration lives in {source_rel}"
            )
        if gate_ref.kind != "file":
            problems.append(f"expected a file gate, got {gate_ref.kind}")

    if not spec.get("invocation"):
        problems.append("control.json names no invocation")
    declared = spec.get("cases")
    if not isinstance(declared, list) or not declared:
        problems.append("control.json declares no cases")
        declared = []
    seen: dict[Path, str] = {}
    for case in declared:
        target = root / control_rel / str(case.get("input", "\0"))
        if not target.is_dir():
            problems.append(f"case input missing: {case.get('input')}")
        other = seen.setdefault(target.resolve(), str(case.get("name")))
        if other != case.get("name"):
            problems.append(
                f"cases {other} and {case.get('name')} share input {case.get('input')}, so one "
                "known input is scored twice and the other is never run"
            )
    anchors = spec.get("anchors") or []
    if not anchors:
        problems.append("control.json declares no anchor, so nothing proves the control can fail")
    for anchor in anchors:
        if not (root / control_rel / anchor.get("path", "\0")).is_file():
            problems.append(f"anchor missing: {anchor.get('path')}")

    signal = spec.get("detect_signal")
    if spec.get("subject_kind", "gate") == "gate" or signal is not None:
        try:
            if re.compile(signal or "", re.MULTILINE).search(""):
                problems.append(f"detect_signal /{signal}/ matches empty output")
        except re.error as exc:
            problems.append(f"detect_signal is not a usable regex: {exc}")
    if good_signal and "good_signal" not in spec:
        problems.append("control.json no longer declares the good_signal this caller requires")
    if "good_signal" in spec:
        good = spec["good_signal"]
        try:
            if not isinstance(good, str) or not good.strip():
                problems.append("good_signal is not a usable pattern")
            elif re.compile(good, re.MULTILINE).search(""):
                problems.append(f"good_signal /{good}/ matches empty output")
        except re.error as exc:
            problems.append(f"good_signal is not a usable regex: {exc}")

    have = {case.get("name"): case.get("expect") for case in declared}
    for name, expect in (cases or {}).items():
        if name not in have:
            problems.append(f"case {name} is not declared")
        elif have[name] != expect:
            problems.append(f"case {name} expects {have[name]}, pinned {expect}")
    return problems


def assert_structure(control_rel: str, source_rel: str, **kwargs) -> None:
    """Assert the REAL tree's `control_rel` is structurally sound (see module docstring)."""
    problems = structure_problems(ROOT, control_rel, source_rel, **kwargs)
    assert not problems, "\n".join(problems)
