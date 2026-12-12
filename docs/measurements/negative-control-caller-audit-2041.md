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
still in the population at all, once, and still declares the same scenarios:
deleting a registration marker drops the discovered count by one with no red,
and a case pointed at a copy of a sibling's fixture can still PASS. That is
what replaced the six runs.

## Node-by-node table

| Node | Before | Disposition | Surviving check for each material assertion |
|---|---|---|---|
| `tests/test_negative_controls.py::test_the_real_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/check-test-binary-guards")`; asserted PASS and "missed the known-bad input" | **changed** to `test_the_real_control_is_registered_and_bound_to_its_gate` | PASS and anchor miss: the gate. Registration in `scripts/check-test-binary-guards.py`, gate binding, and the exact set of ten cases with expectations and inputs: the structural check. The discrimination itself, current versus c6df826 anchor on one fixture: `test_the_real_anchor_is_blind_to_the_fixture_the_current_gate_catches` (retained) |
| `tests/test_negative_controls.py::test_the_real_unavailability_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/check-negative-controls-unavailable")`; asserted the control's own block, PASS, anchor miss | **changed** to `test_the_real_unavailability_control_is_registered_and_bound_to_its_gate` | PASS and anchor miss: the gate. Registration in `scripts/check-negative-controls.py`, binding, and the exact case set (`bad-silent-gate`=BAD, `good-unavailable-gate`=GOOD) with inputs: the structural check. Current versus anchor exit codes: `test_the_real_unavailability_anchor_misses_the_silence_the_gate_catches` (retained). Two registrations on one gate stay distinct blocks, and `--control` on one of them executes only that control's cases and prints only its block, with PASS (the scoped-selector assertion the retired node carried, moved onto the toy pair after review; execution is traced, not inferred from output): `test_two_registrations_on_one_gate_are_distinguishable_in_the_output` (retained, extended) |
| `tests/test_negative_controls.py::test_the_real_lib_security_gate_control_discriminates_and_its_anchor_is_blind` | `run_harness(ROOT, "--control", "controls/lib-security-gate")`; asserted PASS and no `CENSUS_NONMEMBER: lib.security` line | **changed** to `test_the_real_lib_security_gate_control_is_registered_and_a_census_member` | PASS: the gate. Registration in `lib/security/cli.py`, binding, and the exact four-case set: the structural check. Census membership, which is STRONGER than strict mode (strict tolerates an excluded-but-controlled subject): asserted in-process with the harness's own `census_membership` and `registration_subject` == `lib.security` |
| `tests/test_negative_controls_cleanup.py::test_committed_cleanup_control_and_blind_anchor_discriminate` | in-process `evaluate(..., False)`; asserted PASS | **changed** to `test_committed_cleanup_control_is_registered_and_bound_to_the_harness` | PASS: the gate. Registration, binding, the exact three-case set and its `good_signal`: the structural check. Per-scenario execution through the harness's `_invoke`/`_observe`: `test_cleanup_boundary_qualifies_actual_case_execution` (retained, parametrized) |
| `tests/test_cpp_install_receipt.py::test_registered_controls_discriminate_and_repaired_cases_stop_detection` | strict scoped subprocess; asserted exit 0, PASS, four bad cases missed by the anchor, four repaired cases GOOD | **changed** to `test_registered_control_keeps_its_bad_and_repaired_cases` | PASS, exit, per-case lines: the gate. Registration in `scripts/cpp-install-receipt.py`, binding, the exact twelve-case set (the eight the retired node named, plus two GOOD and two UNKNOWN) with each case's own input, and its `good_signal`: the structural check. Pinning inputs matters here: a case pointed at a copy of a sibling fixture keeps its name and expectation, and the gate can still PASS it; the retired node would have seen the changed case name in the anchor diagnostic. `.claude/verify-coverage.json` declares `cpp-install-receipt.py` `tested` by this module; the module still drives the script through `run()` in its other nodes |
| `tests/test_cpp_host_install_receipt.py::test_registered_host_control_preserves_fresh_shell_mcp_receipt_integration` | strict scoped subprocess; asserted exit 0, PASS, three GOOD and six anchor-missed BAD cases | **changed** to `test_registered_host_control_keeps_its_fresh_shell_cases` | PASS, exit, per-case lines: the gate. Registration, binding, the exact nine-case set with inputs, and its `good_signal`: the structural check. The fresh-shell receipt behaviour is exercised directly by this module's other nodes |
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

What the check covers, after three review passes narrowed it: registration
discovered exactly once (by the harness's own `discover` and `--control`
normalization) in the expected `scripts/` or `lib/` file; the manifest's gate
bound to that file; the EXACT pinned case set, each name once, each with its
expectation and its own `cases/<name>` input; and, where pinned, a declared
`good_signal`. What the gate validates on every run (signals usable, anchors
present, inputs present and inside the control) is not re-checked: the earlier
versions did, and every review pass found another way that copy was weaker
than the harness's own validation. Makefile registrations are refused as out
of scope; none of the six is one.

`tests/test_negative_control_structure.py` constructs each defect on a copy of
a real registration and requires the named problem: marker deleted with
`control.json` still on disk; manifest bound to a neighbouring gate; marker
moved to the neighbouring source; a second marker spelled with a trailing `/`;
a pinned case flipped, renamed, replaced by a duplicate of its sibling,
pointed at a new directory holding a copy of a sibling's fixture, or spelled
`cases/./x`; an unpinned case added; a required `good_signal` deleted; and a
Makefile registration, which the check refuses rather than reporting sound.

Red runs, each on the version before the fix:

- First version, blinded to accept any control whose `control.json` exists and
  to ignore gate binding: the deleted-marker and neighbouring-gate cases fail.
- `a669ac7d` (before the first review's fixes): the sibling-input redirect case
  fails.
- `4f90b8e7` (before the second review's fixes): the `cases/./x` alias, the
  deleted `good_signal` and the Makefile refusal fail.
- `fbf89681` (before the third review's fixes): the trailing-slash duplicate
  marker and the redirect to a fixture copy return `[]`, a clean bill, from
  the old helper; the new cases fail on it for that reason.
- The scoped-selector assertion: against a harness mutated so `--control` still
  EXECUTES the sibling registration but prints only the selected one, the
  `fbf89681` version of the test passes and the final version fails
  (`--control toy-a executed ['toy-a/bad', 'toy-a/good', 'toy-b/bad',
  'toy-b/good']`). Both pass on the real harness.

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

Those two rounds were taken at `fbf89681` (11 structural nodes). The final
candidate selects the same 317 nodes (six renamed) plus 13 structural-check
nodes, 330 in all (328 passed, 2 skipped); its one run beside a base run, in
the launch count below, took 15.1 s against 20.4 s. All on a loaded host: the
direction, not a stable size. An earlier single pair measured 36.1 s against
23.7 s.

Harness process launches, counted per test node by a `sitecustomize` hook on
`PYTHONPATH` that logs every interpreter whose script is named exactly
`check-negative-controls.py` (so anchor copies are not counted), base and
final candidate, same module set, `-n 4`:

| | harness launches |
|---|---|
| base | 207 |
| candidate | 199 |

Every node's count is identical except: the six retired nodes, 10 launches on
base (the unavailability and cleanup controls use the harness itself as
their gate, so each launched 3 including nested runs, and the cleanup node's
top-level run was the in-process `evaluate`, which this hook does not count),
0 on the candidate; and the extended two-registration node, 1 on base and 3
on the candidate. Net: 8 fewer. In-process `evaluate` calls are not
launches and are not in either total.

### Readers of the changed pytest output

The six renamed node IDs and the module counts reach two readers.
`scripts/flow-finish-gate.sh` reads failed node IDs for its report and retry;
it is exercised on this branch's real output when the finish gate runs before
the PR. `lib/cicd/outcomes.py` parses pytest's summary counts and failed IDs in
the CI/CD runner; the summary line's format is unchanged, only its numbers, and
this change does not feed it a run - not exercised here.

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
