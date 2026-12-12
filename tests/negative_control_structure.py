"""A fast, in-process check that one negative control is still registered (#2041).

Six pytest nodes used to run `scripts/check-negative-controls.py` against an
UNMODIFIED real control and assert only its PASS verdict. The maintained gate
(`make negative-controls`, run by `make verify`, and Woodpecker's strict
`negative-controls` step) already runs every registration with the same
invocation, and its PASS already means every case scored as expected and every
anchor missed every known-bad case. Those nodes were retired in favour of this
check, which asks only what the gate's PASS cannot tell a focused `pytest` run:

* the control is still IN the gate's population: the harness's own
  `discover(root)`, with the harness's own `--control` normalization (a
  trailing `/` is the same control), finds exactly one registration, in the
  expected `scripts/` or `lib/` file. `control.json` on disk is not enough: a
  deleted marker silently drops the control (162 -> 161) with no red, and a
  second marker runs it twice;
* its manifest's `gate` resolves, through the census rule's `parse_gate`, to
  that same file, as a file gate;
* it still declares EXACTLY the pinned cases: the same names, each once, each
  with the pinned expectation, each reading `cases/<name>` (every converted
  control names its input after its case). A case dropped, added, renamed,
  flipped, duplicated or pointed at a sibling's fixture fails here, although
  the gate could still PASS it;
* with `good_signal=True`, the manifest still declares a `good_signal`.

What it deliberately does NOT check: anything the gate validates on every run
(signals compile and are usable, anchors exist, inputs exist and stay inside
the control). Re-implementing that here gave a weaker copy of the harness's
validation, which three review passes kept finding new gaps in. Nor whether
the control DISCRIMINATES: that is behaviour, and it is the gate's job. Run
`check-negative-controls.py --control <dir> --strict` for that
(docs/scripts/check-negative-controls.md).

Makefile registrations are OUT OF SCOPE and refused by name: none of the six
converted controls is one, and checking them means re-implementing the
harness's rule-adjacency and invocation validation. A Makefile control keeps
its scoped harness run.

`tests/test_negative_control_structure.py` holds the committed negative
controls for this check: each defect above fails it for the named reason.
"""
from __future__ import annotations

import json
from collections import Counter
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
    cases: dict[str, str],
    good_signal: bool = False,
) -> list[str]:
    """Every registration or pin defect of `control_rel` under `root`; empty means sound.

    `source_rel` is the `scripts/` or `lib/` file the registration marker must
    live in. `cases` is the COMPLETE case set, name -> expectation.
    `good_signal=True` requires the manifest to declare one.
    """
    if source_rel == "Makefile":
        return [f"{control_rel}: a Makefile registration is out of scope for this check; "
                "keep its scoped harness run (`--control`)"]
    harness = _harness()
    rule = harness._census_rule()
    if rule is None:
        return ["the census rule could not be loaded, so `gate` cannot be read - UNCHECKED"]

    wanted = control_rel.rstrip("/")
    sources = sorted(
        str(path.resolve().relative_to(root.resolve()))
        for path, control in harness.discover(root)
        if control.rstrip("/") == wanted
    )
    if not sources:
        return [f"no registration for {control_rel} is discovered under {root} - "
                f"its control.json alone does not put it in the gate's population"]
    problems: list[str] = []
    if sources != [source_rel]:
        problems.append(f"{control_rel} is registered {len(sources)} time(s), in {sources}; "
                        f"expected once, in {source_rel}")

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

    declared = spec.get("cases")
    if not isinstance(declared, list):
        declared = []
    declared = [case if isinstance(case, dict) else {} for case in declared]
    counts = Counter(case.get("name") for case in declared)
    for name, count in sorted(counts.items(), key=str):
        if count > 1:
            problems.append(f"case {name} is declared {count} times")
    for name in sorted(set(counts) - set(cases), key=str):
        problems.append(f"case {name} is declared but not pinned")
    by_name = {case.get("name"): case for case in declared}
    for name, expect in cases.items():
        case = by_name.get(name)
        if case is None:
            problems.append(f"case {name} is not declared")
            continue
        if case.get("expect") != expect:
            problems.append(f"case {name} expects {case.get('expect')}, pinned {expect}")
        if case.get("input") != f"cases/{name}":
            problems.append(f"case {name} reads {case.get('input')!r}, pinned 'cases/{name}'")

    if good_signal and "good_signal" not in spec:
        problems.append("control.json no longer declares the good_signal this caller requires")
    return problems


def assert_structure(control_rel: str, source_rel: str, **kwargs) -> None:
    """Assert the REAL tree's `control_rel` is registered and pinned (see module docstring)."""
    problems = structure_problems(ROOT, control_rel, source_rel, **kwargs)
    assert not problems, "\n".join(problems)
