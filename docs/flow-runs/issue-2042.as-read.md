<!-- flow-run n=1 id=ccb509c6f346422bb4840477f84ad151 -->
## Run 1 - issue #2042 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2042
- Read at:      2026-12-12T23:40:19Z
- updatedAt:    2026-12-11T12:01:17Z   (context only - moves on comments and labels)
- Body digest:  b3f891f23dc52ebf7bd947eaa37c5dab5eaae8b445babc74d80d0b02e16f31a7   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5920 of 5920 (cap 16384)

### Body as read
Tier: 2

## Outcome

Reduce outer Python interpreter subprocess launches for a named, bounded set of synthetic parser and schema validation tests in `tests/test_negative_controls.py` and selected `flow-plan-record` / `counter-model-receipt` test modules, while preserving exact diagnostic distinctions, process-isolation invariants, and real executable CLI seam evidence.

## Baseline context (at `a4ac1e18`, `v15.1.0`)

- `tests/test_negative_controls.py` (`5,118` lines, `173` `test_*` definitions, `154` static `run_harness` call sites) spawns `scripts/check-negative-controls.py` via subprocess even for synthetic manifest schema/type rejections, although `scripts/check-negative-controls.py:1656` already defines `main(argv: list[str] | None = None) -> int` taking argument tokens directly.
- `scripts/flow-plan-record.py:2265` defines `main(argv: list[str]) -> int` expecting `argv[0]` as program name (`parse_args(argv[1:])`), caches no-argument `git_dir()` and `toplevel()` (`:81`), and emits `FLOW_PLAN_RECORD_EXIT` from its `__main__` wrapper (`:2331`); `139` lines across `24` test files reference `flow-plan-record` / `FLOW_PLAN_RECORD`.
- `scripts/counter-model-receipt.py:4690` (`4,797` lines; `55` `subprocess.run` sites in `tests/test_counter_model_review.py` including Git, shell, and child-`pytest` launches) defines `def main() -> int:` — matched literally by `tests/test_helper_exit_line.py:502` (`test_counter_model_exit_follows_an_exception`), emits `COUNTER_MODEL_EXIT` from its `__main__` wrapper (`:4771`), and is bundled into generated skill packages checked by `tests/test_antigravity_codex_parity.py:189` (`docs/measurements/issue-2013-type-attribution.json`).

## Constraints

- Migrate only named cases whose assertions are completely exercised by the real parser or validator over fixture-owned inputs and do not depend on child-process launches or `__main__` wrapper footers. An in-process adapter must **never** synthesize `FLOW_PLAN_RECORD_EXIT` or `COUNTER_MODEL_EXIT` footers, must fail on unexpected exceptions, and must restore `cwd`, environment, `sys.argv` (including displayed program-name expectations), streams, loader/`sys.modules` bindings, and module-level caches (such as `flow-plan-record`'s `git_dir()` and `toplevel()`) after both success and failure — keeping `TMPDIR`-changing or child-spawning harness runs in real subprocesses. Rationale: fabricated footers would mask a broken `__main__` wrapper, and stale `git_dir()`/`toplevel()` or `tempfile` caches would read or write the wrong fixture repository in later `pytest-xdist` tests.
- Retain named real OS subprocess witnesses for all three executables: direct external-`cwd` executable launches proving file mode and shebang; real process status, stdout payload, and final stderr footer (`FLOW_PLAN_RECORD_EXIT` / `COUNTER_MODEL_EXIT`) across success, usage-error, exception, merged-output, and `/dev/full` paths (`tests/test_helper_exit_line.py:502`); `test_counter_model_review.py:897`'s seven-node child-`pytest` inherited-identity witness (relevant to `#2030`) and `scripts/flow-finish-gate.sh:765`'s Python-to-shell enrolment reader; `test_negative_controls.py:1749`'s independent forced-PASS-versus-BLIND witness and real child-execution, signal, cleanup, tracking, and provenance tests; and `flow-plan-record`'s absent/unverified and divergence/unknown Git witnesses (`controls/census.md:136`). Rationale: in-process calls cannot verify executable startup, FD errors, process signals, or writer-to-shell stream framing.
- Keep `.claude/verify-coverage.json` declared consumers (`tests/test_counter_model_enrolment_answer.py` and `tests/test_flow_plan_compliance.py`), `controls/census.md` references, and focused `Makefile` targets (such as `flow-provenance-test`) accurate and behaviorally exercised. If `scripts/counter-model-receipt.py` bytes change, update `tests/test_helper_exit_line.py:502` and bundled-file attribution (`tests/test_antigravity_codex_parity.py:189`) in the same change. Rationale: static coverage checks verify filenames and text mentions, while bundled-script parity enforces exact byte attribution.

## Acceptance

- Scope the migration to an explicit list of modules and `pytest` node IDs (fitting `Tier: 2`, ~4–10 files, starting with `tests/test_negative_controls.py`'s synthetic schema/type cases after auditing duplicate real-control runs), listing both migrated nodes and retained subprocess witnesses.
- Demonstrate cross-call isolation in a committed test by invoking the in-process adapter against two distinct fixture repositories and revisiting the first within the same worker without stale `git_dir()`/`toplevel()` or state leakage.
- Demonstrate targeted red and clean green for both (a) an in-process schema rejection (e.g., bypassing `expected_exit` type validation fails its `UNRESOLVED` diagnostic check) and (b) a real subprocess wrapper seam (e.g., moving an exit footer to stdout fails the process-channel witness).
- Record matched before/after **outer CLI subprocess launch counts by script** (reporting descendant Git, shell, and `pytest` launches separately) and elapsed times for the same node population, worker budget, and environment, and pass `make verify`, CI-strict `scripts/check-negative-controls.py --strict`, and `make mutation-probe` (plus bundle parity/attribution checks if bundled bytes change).

## Proposed approach

Sequence after the duplicate negative-control audit. Start with a measured batch of pure manifest/schema rejections in `tests/test_negative_controls.py` (calling `check-negative-controls.py`'s `main(argv)` with argument tokens) and synthetic grammar/validation cases in `flow-plan-record` tests (resetting cached repo roots or loading fresh module state per call), leaving `counter-model-receipt.py`'s bundled source untouched unless profiling shows an in-process seam there warrants the bundle-attribution update.


<!-- end of body -->
