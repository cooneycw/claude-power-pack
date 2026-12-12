<!-- flow-run n=1 id=3959652b4e354934bbcfe6445b89ac8c -->
## Run 1 - issue #2041 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2041
- Read at:      2026-12-11T12:22:09Z
- updatedAt:    2026-12-11T12:01:16Z   (context only - moves on comments and labels)
- Body digest:  1664e6399db9d9f7f6d8353337326be5d7f9a156091ebcb587e255bee4be0062   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5074 of 5074 (cap 16384)

### Body as read
Tier: 2

## Outcome

Reduce redundant negative-control subprocess execution in `make test` and Woodpecker `validate` while preserving every material discrimination, diagnostic assertion, and verification-coverage obligation.

## Baseline context (at `a4ac1e18`, `v15.1.0`)

- `scripts/check-negative-controls.py::discover(root)` discovers **`162` distinct control registrations** (`201` recursive `control.json` files include `39` nested fixture manifests; `controls/census.md` tracks `146` instrument rows). `make verify` runs `make test` and `make negative-controls` (`--strict --allow-unavailable --verify-provenance`), while Woodpecker runs `validate` alongside strict `negative-controls` (without `--allow-unavailable`, adding provenance on PRs) followed by `mutation-probe`.
- Inside `tests/`, nine test functions across seven modules launch `check-negative-controls.py` in a scoped subprocess against a top-level control in `ROOT` (`12` subprocess calls when all run, including three `run_harness(ROOT, "--control", ...)` functions in `tests/test_negative_controls.py`), and a tenth (`tests/test_negative_controls_cleanup.py:45`) calls `evaluate(..., False)` in-process and asserts only `PASS`. By contrast, `tests/test_instrument_census.py:678` and `tests/test_scripts_inventory.py:542` already verify registration markers as text, and `tests/test_behavioral_eval.py:818` calls `check-behavioral-eval.py`'s `evaluate` directly to assert narrower per-case verdicts than the batch `detect_signal` checks.

## Constraints

- Retire a `pytest` control execution **only** when the maintained `negative-controls` gate covers the same input, invocation, relevant environment, and asserted property on the acceptance path. Preserve independent harness verdict-assignment and forced-PASS-versus-BLIND witnesses, selector-contract tests (`tests/test_mutation_probe.py`), direct current-versus-anchor comparisons, mutated-fixture tests (such as `test_the_real_reviewer_attribution_control_catches_a_drift_to_the_neighbouring_exit`), environment-isolation assertions (`test_codex_global_agents.py` foreign `CODEX_HOME`, `test_curl_stubs_read_stdin.py` unbufferable header), receipt GOOD/anchor-miss pins, tracking/provenance checks, and `test_behavioral_eval.py`'s exact verdict/detail assertions. Rationale: those tests prove properties stronger than an unmodified batch `PASS` verdict or protect the harness itself from self-scoring blindness (`controls/census.md` row 63).
- For every retired full-control call, preserve a fast structural check of the exact control path, registration marker in its source (`scripts/`, `lib/`, or `Makefile` including the adjacent target and recipe for Make registrations), expected gate binding, and applicable `detect_signal` / `good_signal`, and keep every `tested` declaration in `.claude/verify-coverage.json` backed by real behavioral execution in its declared consumer (preserving `#2003`'s same-checkout `uv` lock boundary). Rationale: checking `control.json` existence alone misses a deleted registration marker (where `discover(root)` silently drops from `162` to `161`), and `verify-coverage-check.py` only checks textual reference in a `tested` consumer so stripping behavioral execution would leave a false green.

## Acceptance

- Audit the candidate callers and record a node-by-node table naming each changed or retained `pytest` node and the surviving check for every material assertion.
- Demonstrate in a committed test that suppressing a registration marker while leaving `control.json` on disk, or binding the manifest to the wrong gate/Make target, fails the structural replacement check for the intended reason.
- In a fully tooled run, compare baseline and candidate `(gate, control)` identities across `check-negative-controls.py --strict` (requiring `PASS` for all `162` registrations with tracking and applicable provenance, and reporting any local `UNAVAILABLE` rows explicitly as unexamined), and run `make verify` and `make mutation-probe` separately with mutation coverage and accepted gaps reported. Document the focused contributor workflow (structural check in focused `pytest` + scoped `check-negative-controls.py --control ... --strict`).
- Report matched before/after harness subprocess launch counts, selected/completed `pytest` nodes, and elapsed time for the affected modules at fixed worker budget, scheduler, and toolchain (including a matched full-suite measurement only if claiming a `make test` / `validate` wall-time reduction).

## Proposed approach

Audit the ten real-checkout control callers (`tests/test_negative_controls_cleanup.py:45` and the nine subprocess callers across `test_negative_controls.py`, `test_cpp_install_receipt.py`, `test_cpp_host_install_receipt.py`, `test_codex_global_agents.py`, `test_curl_stubs_read_stdin.py`, etc.) before migrating overlapping CLI tests. Retain callers that inject custom environments or assert narrower per-case properties, and convert pure unmodified `PASS`-only duplicates to call `discover(root)` + manifest/gate-binding validation directly.


<!-- end of body -->
