# Real-checkout negative-control callers in pytest (issue #2041)

**Measured 2026-12-11** against base `a4ac1e18` (v15.1.0). This records which
`pytest` nodes ran `scripts/check-negative-controls.py` against an unmodified
real control, which of them only repeated the maintained gate, and what checks
each assertion now.

## Why a PASS-only run was a duplicate

The harness scores a control PASS only when every case's observed verdict equals
its declared expectation (and any declared `expected_exit`), and every anchor
misses every known-bad case without a fault (`_evaluate_control`, the case loop
and the anchor loop). So "VERDICT: PASS" already implies each
`case <name>: expected=X observed=X` line and each `missed the known-bad input`
line for that control. The maintained gate runs every registration with the same
invocation: `make negative-controls` (`--strict --allow-unavailable
--verify-provenance`, inside `make verify`) and Woodpecker's strict
`negative-controls` step (no `--allow-unavailable`; provenance on pull requests).

What the gate's PASS does not show a focused `pytest` run is that a control is
still in the population at all: deleting a registration marker drops the
discovered count by one with no red. That is what replaced the six runs.

## Node-by-node table

| Node | Before | Disposition | Surviving check for each material assertion |
|---|---|---|---|
| `tests/test_negative_controls.py::test_the_real_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/check-test-binary-guards")`; asserted PASS and "missed the known-bad input" | **changed** to `test_the_real_control_is_registered_and_bound_to_its_gate` | PASS and anchor miss: the gate. Registration in `scripts/check-test-binary-guards.py`, gate binding, `bad-direct-invocation`=BAD and `good-direct-invocation`=GOOD: the structural check. The discrimination itself, current versus c6df826 anchor on one fixture: `test_the_real_anchor_is_blind_to_the_fixture_the_current_gate_catches` (retained) |
| `tests/test_negative_controls.py::test_the_real_unavailability_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/check-negative-controls-unavailable")`; asserted the control's own block, PASS, anchor miss | **changed** to `test_the_real_unavailability_control_is_registered_and_bound_to_its_gate` | PASS and anchor miss: the gate. Registration in `scripts/check-negative-controls.py`, binding, `bad-silent-gate`=BAD, `good-unavailable-gate`=GOOD: the structural check. Current versus anchor exit codes: `test_the_real_unavailability_anchor_misses_the_silence_the_gate_catches` (retained). Two registrations on one gate stay distinct blocks, and `--control` on one of them runs only that block (the scoped-selector assertion the retired node carried, moved onto the toy pair after the second review): `test_two_registrations_on_one_gate_are_distinguishable_in_the_output` (retained, extended) |
| `tests/test_negative_controls.py::test_the_real_lib_security_gate_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/lib-security-gate")`; asserted PASS and no `CENSUS_NONMEMBER: lib.security` line | **changed** to `test_the_real_lib_security_gate_control_is_registered_and_a_census_member` | PASS: the gate. Registration in `lib/security/cli.py` and binding: the structural check. Census membership, which is STRONGER than strict mode (strict tolerates an excluded-but-controlled subject): asserted in-process with the harness's own `census_membership` and `registration_subject` == `lib.security` |
| `tests/test_negative_controls_cleanup.py::test_committed_cleanup_control_and_blind_anchor_discriminate` | in-process `evaluate(..., False)`; asserted PASS | **changed** to `test_committed_cleanup_control_is_registered_and_bound_to_the_harness` | PASS: the gate. Registration, binding and the three scenarios' expectations: the structural check. Per-scenario execution through the harness's `_invoke`/`_observe`: `test_cleanup_boundary_qualifies_actual_case_execution` (retained, parametrized) |
| `tests/test_cpp_install_receipt.py::test_registered_controls_discriminate_and_repaired_cases_stop_detection` | strict scoped subprocess; asserted exit 0, PASS, four bad cases missed by the anchor, four repaired cases GOOD | **changed** to `test_registered_control_keeps_its_bad_and_repaired_cases` | PASS, exit, per-case lines: the gate. Registration in `scripts/cpp-install-receipt.py`, binding, the same eight case names and expectations: the structural check. `.claude/verify-coverage.json` declares `cpp-install-receipt.py` `tested` by this module; the module still drives the script through `run()` in its other nodes |
| `tests/test_cpp_host_install_receipt.py::test_registered_host_control_preserves_fresh_shell_mcp_receipt_integration` | strict scoped subprocess; asserted exit 0, PASS, three GOOD and six anchor-missed BAD cases | **changed** to `test_registered_host_control_keeps_its_fresh_shell_cases` | PASS, exit, per-case lines: the gate. Registration, binding, the same nine case names and expectations: the structural check. The fresh-shell receipt behaviour is exercised directly by this module's other nodes |
| `tests/test_curl_stubs_read_stdin.py::test_a_control_still_passes_when_the_header_cannot_be_buffered` (x4) | strict scoped subprocess per control with an unbufferable header in the environment | **retained** | Injects an environment the gate never sees |
| `tests/test_codex_global_agents.py::test_registered_control_isolates_an_inherited_foreign_codex_home` | scoped subprocess with a foreign `CODEX_HOME` | **retained** | Injects an environment; also asserts the fixture's bytes are unchanged |
| `tests/test_negative_controls_malformed_anchor.py::test_the_flag_runs_end_to_end_on_a_real_control` | default-root, cwd-relative run with `--verify-provenance` | **retained** | Different invocation (no `--root`); asserts `PROVENANCE: unverified` and no traceback, which the gate does not |
| `tests/test_mutation_probe.py::test_the_register_narrowing_selector_evaluates_only_the_named_control` | scoped `--quiet` run | **retained** | Selector contract: exactly one registration, exactly that gate |

Not candidates, and untouched: every harness run against a fixture-owned or
mutated tree (for example `test_the_real_reviewer_attribution_control_catches_a_drift_to_the_neighbouring_exit`
and the owned-root untracked-file test), the forced-PASS-versus-BLIND witnesses,
`tests/test_behavioral_eval.py`'s per-case verdicts, and the census and
scripts-inventory marker checks.

## The structural check can fail

`tests/test_negative_control_structure.py` constructs each defect on a copy of
a real registration and requires the named problem: marker deleted with
`control.json` still on disk; manifest bound to a neighbouring gate; marker
moved to the neighbouring source; a pinned case flipped, renamed in the
manifest, or redirected to a sibling case's input (name and expectation
unchanged), including through a `cases/./x` alias; a required `good_signal`
deleted; anchors removed and an empty-matching `detect_signal` or
`good_signal`; and a Makefile registration, which the check refuses as out of
scope rather than reporting sound.

Scope: `scripts/` and `lib/` registrations only. None of the six converted
controls is a Makefile registration. The first version also checked Make
bindings, and two review passes kept finding places where that code was a
weaker copy of the harness's own rule-adjacency and invocation validation, so
it was removed; a Makefile control keeps its scoped harness run.

Red run: with the helper blinded to accept any control whose `control.json`
exists, and to ignore gate and Make-target binding, three nodes fail
(`test_a_deleted_marker_fails_although_control_json_is_still_on_disk`,
`test_a_manifest_bound_to_a_neighbouring_gate_fails`,
`test_a_manifest_naming_the_wrong_make_target_fails`); the real helper passes
all of them.

Second red run, after the counter-model review: the four cases added for its
findings (sibling-input redirect, deleted recipe, neighbouring-target
invocation, empty-matching `good_signal`) fail against the helper as first
committed (`a669ac7d`) and pass against the fixed one. The manifest-rename
case passes on both: that finding was about what the test exercised, not a
missing diagnostic. (Two of those four, the deleted recipe and the
neighbouring-target invocation, were Make cases and left with the Make code.)

Third red run, after the second review: against the helper at `4f90b8e7`, the
`cases/./x` alias, the deleted `good_signal` and the Makefile refusal fail and
pass against the narrowed helper. The scoped-selector assertion added to
`test_two_registrations_on_one_gate_are_distinguishable_in_the_output` fails
against a harness mutated so `--control` keeps every registration on the
selected one's gate (`--control controls/toy-a ran ['controls/toy-a',
'controls/toy-b']`), and passes on the real harness.

## Measurements

### The gate population is unchanged

`python3 scripts/check-negative-controls.py --strict --verify-provenance`, run
on a detached checkout of base `a4ac1e18` and on the candidate branch, same
host, sequentially, umask 022:

| | base | candidate |
|---|---|---|
| registered | 162 | 162 |
| VERDICT PASS | 162 | 162 |
| TRACKING tracked | 162 | 162 |
| PROVENANCE ok / unverified | 54 / 108 | 54 / 108 |
| UNAVAILABLE | 0 | 0 |
| census nonmembers (both excluded-but-controlled) | 2 | 2 |
| exit | 0 | 0 |
| elapsed | 997 s | 1072 s |

The sorted `(gate, control, verdict)` triples are identical across both runs,
and each of the six controls whose pytest run was retired reports PASS. No
control was UNAVAILABLE on this host, so none is unexamined here. The diff
touches no discovery source (`scripts/`, `lib/`, `Makefile`, `controls/`,
`.woodpecker.yml`), which is why the population cannot have moved; the run
shows it did not. The elapsed difference is one run each, not a measured
effect.

### The six nodes

Serial (`-n 0 -p no:randomly`), same host and toolchain (uv-managed CPython
3.11.16), one run each:

| | harness launches | call time | pytest wall |
|---|---|---|---|
| before | 5 subprocess + 1 in-process `evaluate` (each running every case and anchor of its control) | 23.1 s | 23.7 s |
| after | 0 | 0.57 s | 2.9 s |

### The affected modules

`tests/test_negative_controls.py`, `tests/test_negative_controls_cleanup.py`,
`tests/test_cpp_install_receipt.py` and `tests/test_cpp_host_install_receipt.py`
(plus the new `tests/test_negative_control_structure.py` on the candidate),
`-n 4 -p no:randomly`, same host, base (detached checkout of `a4ac1e18`) and
the final candidate interleaved, two rounds, under a 1-minute load average of
10.8-11.6 from other work on the host:

| round | side | selected | passed | skipped | pytest time | wall |
|---|---|---|---|---|---|---|
| 1 | base | 317 | 315 | 2 | 20.1 s | 21.8 s |
| 1 | candidate | 328 | 326 | 2 | 13.1 s | 14.5 s |
| 2 | base | 317 | 315 | 2 | 19.4 s | 20.8 s |
| 2 | candidate | 328 | 326 | 2 | 14.9 s | 16.2 s |

The candidate selects the same 317 nodes (six renamed) plus the 11
structural-check nodes. Two rounds on a loaded host show the direction, not a
stable size: an earlier single pair on this host measured 36.1 s against
23.7 s, before the review fixes. Harness launches in these modules change only
in the six converted nodes (the extended two-registration node adds two scoped
toy runs); no other node's body changed, so the module-level launch delta was
not separately instrumented.

### `make verify` and `make mutation-probe`, run separately

`make verify` at `c9922bf4` did NOT pass: its `make test` step reported
`8 failed, 15163 passed, 12 skipped` in 1691 s and `verify` stopped there, so
its own `negative-controls` step did not run inside it (the standalone strict
run above is that evidence). The eight failures are in modules and scripts this
change does not touch:

- `tests/test_codex_review_run.py` (3 nodes: signal cleanup, stalled probe x2)
- `tests/test_codex_auto_sandbox.py` (3 nodes: stalled prelaunch, signal cleanup x2)
- `tests/test_flow_finish_gate.py::test_a_gate_killed_mid_run_reports_128_once_and_still_dies_by_the_signal[SIGHUP]`
- `tests/test_host_update_integration.py::test_wrong_real_adapter_revision_fails`

All eight passed when re-run alone on the same branch (`-n 0`, 113 s). The
host's 15-minute load average was 11.7 during the `verify` run and 4.3 at the
re-run. That is consistent with load-sensitive signal and stall tests, but the
cause is not established: these are intermittent, cause unknown, not called
flakes. The 12 skips are root-, pinned-image-, codex-cli- and macOS-only cases
this host cannot run; they are unexamined, not passed.

`make mutation-probe` passed in 56 s over the same 162-manifest population:
3 manifests declare mutations; 10 declared protections were removed and caught
by a control, and 10 are accepted as uncovered with a written reason (the
shellcheck-gate entries, e.g. inputs git cannot carry, host-only conditions,
and the zero-matched/linter-crash mutual masking caught only in combination).
159 manifests declare no mutation, so mutation coverage says nothing about
them; this change adds no mutation entry and removes none.

No `make test` or `validate` wall-time reduction is claimed: a matched
full-suite measurement was not taken.

## Focused contributor workflow

See [the harness reference](../scripts/check-negative-controls.md#pytest-does-not-re-run-an-unmodified-control-2041).
