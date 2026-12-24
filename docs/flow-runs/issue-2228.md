# Flow run record - issue #2228

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=e319f283e9504d609a469d91eadeddff -->
## Run 1

- Run-id:            e319f283e9504d609a469d91eadeddff
- Run-start:         7d91b89ba7ded85efea05ba6a59e2e710b2e1128
# ELI5 Gate: Issue #2228

### Section A

When multiple test suites run on the same machine at the same time (for example, Woodpecker CI running on the same 8-core host as a local developer gate), CPU contention slows down child-process startup and Python execution by 5x-8x. Today, two classes of tests turn main-branch and pull-request CI red on unrelated changes under that load: (1) signal and timeout tests that wait only 3-10 seconds for a child process to write a readiness marker file (`child-home-ready`, `calls.log.active`, `make.started`), failing with a bare missing-file assertion before the child has finished starting up; and (2) monolithic or CPU-heavy tests that normally take 15-31 seconds alone and trip the global 120-second `pytest-timeout` (a per-test wall-clock hang guard) when the host is busy.

This change makes the three named signal/timeout test harnesses resilient to host load without masking genuine hangs, and fixes the recurring >120s slow tests without any blanket raise of the global 120s timeout: marker waits use generous readiness budgets bounded inside the test timeout and fail with explicit "child never became ready" diagnostics (distinguishing an early child crash from a live stall), monolithic slow tests are split into smaller independent tests that run faster and parallelize across workers, and inherently heavy dual-run control tests get narrow, measured per-test `@pytest.mark.timeout` marks.

### Section B

- **Verdict:** Still needed
- **Evidence (since `2026-12-24T10:29:57Z`):**
  - **Commits since filing:** `c457c88e` (`#2211` / PR `#2226`, `claude-run` source fingerprint) and `7d91b89b` (`#2124` / PR `#2229`, `/cpp:status` absent-agy drift). None touching `tests/test_codex_review_run.py`, `tests/test_gh_pr_merge_coordination.py`, `tests/test_gate_tmp.py`, `tests/test_counter_model_delta_base.py`, `tests/test_agy_wave_worker.py`, `tests/test_control_cleanup_relay.py`, `tests/test_negative_fixture_preconditions.py`, or `tests/test_antigravity_codex_parity.py`.
  - **Merged PRs since `2026-12-24`:** `#2229` (`#2124`), `#2226` (`#2211`), `#2225` (`#2212`), `#2224` (`#2189`), `#2221` (`#2192`/`#2206`). None fix `#2228`; in fact, main push pipeline `4509` on `c457c88e` failed again on `tests/test_gate_tmp.py::test_a_timeout_kill_removes_the_root` (`make.started` missing), and `#2124`'s local gate hit the exact same >120s load-timeout class on `test_real_tests_tree_is_clean`, `test_control_cleanup_relay`, and `test_changed_parser_is_detected`.
  - **Related / duplicate / superseding issues:** `#2200` (closed, earlier timing flake), `#2052` (closed, host-update refresh timeout), `#2108` (closed, `TWO_CALL_TEST_TIMEOUT` in `test_cross_harness_update.py`), `#2040` (closed, mailbox/gate ordering sleeps), `#2030` (open, nested child pytest tmpdir cleanup, distinct mechanism). No duplicate or superseding issue closes `#2228`.
- **Reasoning:** Every named signal-wait deadline (`8s`, `10s`, `3s`) and every named slow test (measured `15.30s`-`30.47s` idle) is still live on `7d91b89b`, and host-side `test-slot.sh` rev 5 reduces overlap probability but does not make the tests themselves load-safe.

### Section C

**1. Per-test analysis of the 3 named signal/timeout tests (mechanism, wait code, smallest robust fix):**

| Test | Current wait code | Mechanism | Smallest robust fix (preserves real-hang detection) |
|---|---|---|---|
| `tests/test_codex_review_run.py`: `interrupt_after_child_start()` (`L182-196`, used by `test_review_cleans_the_private_home_and_keeps_output_on_signal[1,2,15]` and `test_review_interrupts_a_stalled_probe_before_copying_auth`) + `test_review_reaps_a_probe_that_ignores_term` (`L1656-1666`) | Fixed `deadline = time.monotonic() + 8` polling every `0.02s`; bare `assert ready.exists()`; `communicate(timeout=8)` / `timeout=5`; non-atomic `echo "$!" > stalled-probe-ready` (`L240`); `sleep 60` (`L239, 281`) | Short 8s fixed deadline + non-atomic PID write | Extract shared `_wait_for_child_ready(proc, ready, timeout=60.0)` polling while `proc.poll() is None`. On early exit: drain output and fail `"child exited (rc=...) before becoming ready (...)"`. On timeout: fail `"child never became ready within 60s (...) while still running"`. Make `stalled-probe-ready` atomic (`tmp` + `mv`), raise stub `sleep 60` -> `sleep 180` (always killed by signal/`finally`), and raise `communicate(timeout=30)`. |
| `tests/test_gh_pr_merge_coordination.py`: `test_interrupt_stops_the_child_before_releasing_the_lease[2,15]` (`L452-495`) + `invoke(..., merge_wait='signal')` (`L47, 114-141`) | Fixed `deadline = time.monotonic() + 10` polling `active.exists()`; bare `assert active.exists() and coordinator is not None`; `merge_wait_timeout=10.0` default in `gh-wait.py`; `communicate(timeout=10)`; `kill_elapsed < 5.0` (for a 15s SIGKILL fallback) | Short 10s fixed deadline + short child self-timeout (`10s`) | Raise readiness wait deadline to `60s` with named early-exit vs `"child never became ready within 60s (calls.log.active)"` failure; pass `merge_wait_timeout=60.0` in `runner.py`; write `calls.log.active` atomically after `coordinator.pid` is present; raise `communicate(timeout=30)` and check `kill_elapsed < 12.0` (still strictly proving termination before the 15s SIGKILL fallback). |
| `tests/test_gate_tmp.py`: `test_a_timeout_kill_removes_the_root` (`L475-487`) + `_start_hanging_gate` (`L446-460`) + `_MAKE` (`L260`) | Hardcoded `timeout -s TERM 3 bash flow-finish-gate.sh` (`L481`) racing 4x `python3` gate-tmp checks + `uv` runner startup before `make.started` is written; `_MAKE` runs `sleep 60` | Fixed 3s wall-clock startup race | Raise `timeout -s TERM` from `3` to `20` (measured empirically under synthetic load during Step 4; still 1/6 of the 120s pytest budget, adds 0s to xdist wall clock as a single non-parametrized test), raise `_MAKE` hang `sleep 60` -> `sleep 120`, and replace bare `make.started.exists()` with explicit `"child never became ready: gate did not reach make.started before timeout(1) fired at 20s"`. Also update `_start_hanging_gate` timeout message to name `"child never became ready"`. (Zero product code change needed.) |

**2. Measured idle single-run profile of recurring >120s slow tests (from `pytest --durations=0` on `7d91b89b`):**

| Test | Idle time | Where time goes | Proposed fix (NO blanket global timeout raise) |
|---|---|---|---|
| `tests/test_counter_model_delta_base.py::test_pass5_delta_transport_observation_tree_woodpecker_expansion_and_authority` | **30.47s** | 779-line monolithic test running **22 `subprocess.run` calls** across 7 independent Pass-5/Pass-6 regression groups (including `check-negative-controls.py --strict --verify-provenance`). | **Split** into 5-7 focused independent tests (sharing `_setup_two_commit_branch_and_evidence`), cutting per-test time from `30.5s` to `~4-7s` and enabling xdist parallelism. |
| `tests/test_agy_wave_worker.py::test_agy_cross_process_spoof_host_and_non_agy_callers_never_get_send_message_hint` | **29.43s** | 204-line monolithic test executing **32 sequential bash/python subprocess calls** (cross-process list/send + orphans + spoof + 5 tampered entries x 2 + 12 separate `agy_same_instance_target` bash probes). | **Split** into 3 focused tests (cross-process/orphan fail-closed, tampered/spoofed registry fail-closed, and batched `agy_same_instance_target` unit probes in 1 bash call), cutting per-test time from `29.4s` to `~5-9s`. |
| `tests/test_control_cleanup_relay.py::test_cleanup_failure_suppresses_the_real_subject_verdict` | **18.41s** | Each parametrized case runs a full negative control (`antigravity-skill-install-fidelity` or `host-update-core`) **twice** (`normal` + `crash`). | Add narrow per-test `@pytest.mark.timeout(300)` with measured justification comment (same convention as `tests/test_cross_harness_update.py` and `tests/test_negative_controls.py`). |
| `tests/test_negative_fixture_preconditions.py::test_real_tests_tree_is_clean` | **15.30s** | `cProfile` on `scripts/check-negative-fixture-preconditions.py` revealed **double-parsing + quadratic `ast.walk`**: `survey_paths()` calls `_check_module()` AND then `ast.parse()` a second time (838 parses for 419 files; 24,602 `_function_sites` calls for 12,301 functions; 14.7M `ast.walk` calls = 193M function calls vs `1.4s` actual single-pass parse!). | **Approved Option B (`rev=81`):** single-pass parse + linear AST walk in non-bundled `scripts/check-negative-fixture-preconditions.py` (in its own commit), with byte-identical output verified on real `tests/` and `controls/negative-fixture-preconditions --strict`, plus a committed old-vs-new parity test in `tests/test_negative_fixture_preconditions.py`. |
| `tests/test_antigravity_codex_parity.py::test_changed_parser_is_detected` | **2.88s** | Runs `assert_parity` (2 x 80 skill builds + hundreds of AST parses); timed out once under load 17 during `#2124`. | Add narrow `@pytest.mark.timeout(240)` on `test_changed_parser_is_detected` (matching the sibling 4-6.5s parity tests only if desired, or just on this observed timeout site). |

**3. Cheap synthetic-load reproduction plan (slotted as ONE short job, ~2-3 min):**
- Launch `nproc` (8) lightweight CPU-burner workers (`python3 -c 'while True: pass'` inside a subshell with `trap 'kill ...' EXIT`) to simulate 3-suite load (`load ~9-12`) without launching full pytest suites.
- Run ONLY the 3 named signal tests (all parametrized variants: `test_review_cleans_the_private_home_and_keeps_output_on_signal`, `test_interrupt_stops_the_child_before_releasing_the_lease`, `test_a_timeout_kill_removes_the_root`) for **20 iterations** sequentially inside ONE short slotted `test-slot.sh` invocation (`~2-3 min` total):
  1. First RED-FIRST on untouched `7d91b89b` (demonstrating marker-wait failure under synthetic CPU load).
  2. Then GREEN 20/20 after the fixes!

**4. Planned file changes:**
1. `tests/test_codex_review_run.py` - Shared `_wait_for_child_ready` helper (60s deadline, named early-exit vs readiness-timeout diagnostics), atomic `stalled-probe-ready`, `sleep 180` stub, `communicate(timeout=30)` across `interrupt_after_child_start` and `test_review_reaps_a_probe_that_ignores_term`.
2. `tests/test_gh_pr_merge_coordination.py` - 60s readiness wait with named diagnostics, `merge_wait_timeout=60.0`, atomic marker order, `communicate(timeout=30)`, `kill_elapsed < 12.0` (kept as a **separate commit** for clean `#2209` sequencing/merge!).
3. `tests/test_gate_tmp.py` - Raise `test_a_timeout_kill_removes_the_root` timeout from `3s` to `20s`, `_MAKE` `sleep 120`, and explicit `"child never became ready"` diagnostics in both `test_a_timeout_kill_removes_the_root` and `_start_hanging_gate`.
4. `tests/test_counter_model_delta_base.py` - Split monolithic 779-line `test_pass5_...` into 5-7 focused independent tests preserving every assertion and precondition.
5. `tests/test_agy_wave_worker.py` - Split monolithic `test_agy_cross_process_spoof_host_...` into 3 focused tests and batch the 12 `agy_same_instance_target` probes.
6. `tests/test_control_cleanup_relay.py` - Add narrow `@pytest.mark.timeout(300)` with measured justification comment.
7. `scripts/check-negative-fixture-preconditions.py` & `tests/test_negative_fixture_preconditions.py` - Approved Option B (separate commit): single-pass parse + linear AST walk (`NOT BUNDLED`), byte-identical output on real `tests/` and every `controls/negative-fixture-preconditions` case, plus committed old-vs-new parity test.
8. `tests/test_antigravity_codex_parity.py` - Add narrow `@pytest.mark.timeout(240)` on `test_changed_parser_is_detected` with measured justification comment.
9. `docs/flow-runs/issue-2228.{md,as-read.md,lanes-demonstrated.md}` & `docs/measurements/counter-model` - Plan record, as-read digest, lanes ledger, and binding review receipt.

- **Scope estimate:** 8 test files (plus optionally 1 non-bundled script `scripts/check-negative-fixture-preconditions.py` under Option B) + flow/receipt docs; ~180 lines net change; ZERO `codex-baseline.json` impact.
- **Lane hazard (`#2209`):** `#2209` (our takeover branch, queued right after `#2208`) touches `tests/test_gh_pr_merge_coordination.py` at lines 176-192 and line 449 (adjacent to `test_interrupt_stops_the_child_before_releasing_the_lease` at line 452). Mitigation: keep `#2228`'s edit to `tests/test_gh_pr_merge_coordination.py` in a separate commit (and merge `origin/main` after `#2209` lands before `#2228`'s final gate/PR).
- **Risks:**
  - Raising marker waits must NOT hide real deadlocks: mitigated by checking `proc.poll()` on every loop iteration, bounding waits strictly below the per-test timeout (60s < 120s), and asserting distinct `"child never became ready"` vs `"child exited before becoming ready"` messages (plus unit-testing the failure diagnostic directly).
  - Splitting `test_pass5_...` and `test_agy_cross_process_spoof_host_...` must not drop any assertion or binary guard (`@requires_git`, `@requires_wave_tools`, `@requires_proc`): verified by `make binary-guards-check` and `make negative-fixture-check`.

### Lanes for this change

`LANE_FILE_AGE: fresh - last reviewed 40 days ago (threshold 60)`

| Lane | Choice | Values / Rationale |
|---|---|---|
| Checkout | will test | main checkout / linked worktree (linked worktree `issue-2228-...` and temp repos built by the modified test suites) |
| Harness | not applicable | Test-only plus non-bundled preconditions checker; no Claude install or Codex install skill/mirror changed |
| Driver | not applicable | No `/flow:auto` or delegated driver command surface changed |
| Coordination | will test | without Kyle / with Kyle (`tests/test_gh_pr_merge_coordination.py` exercises both paths via fake lock) |
| CI provider | will test | Woodpecker / GitHub Actions / none recorded (Woodpecker PR pipeline runs after push; `tests/test_gh_pr_merge_coordination.py` and `tests/test_counter_model_delta_base.py` exercise recorded CI fixtures) |
| Project state | not applicable | No per-project adoption file added or changed |
| Toolchain version | not applicable | Host/CI Python 3.11 + bash + git + `timeout(1)`; no new dependency |
| Clone shape | will test | a full clone with all refs / depth-1 / depth-1 with filter=tree:0 (full clone locally + `depth-1` and `depth-1` with `filter=tree:0` via `make ci-shape-check` and Woodpecker) |
| Run location | will test | invoked from the CPP root / from another directory (`tests/test_gate_tmp.py` and `tests/test_gh_pr_merge_coordination.py` run from temp directories and CPP worktree root) |
| Gate target | will test | CPP itself / a consumer with its own interpreter and PATH (`tests/test_gate_tmp.py` exercises `scripts/flow-finish-gate.sh` in disposable temp consumer projects) |
| Wave role state | will test | a fresh role / a released role returning to work (`tests/test_agy_wave_worker.py` exercises fresh, returning, and tampered AGY wave role registrations) |
| CI shape identity | not covered | non-root local / real uid 0 pinned image (local non-root `make ci-shape-check` leaves root UNKNOWN; real uid 0 runs on Woodpecker `ci-shape`) |
| Source permissions | will test | ordinary umask / umask 000 / umask 0002 (`umask 022` locally, `umask 000`/`0002` in `tests/test_gate_tmp.py` and Woodpecker `ci-shape`) |
| Home and temporary paths | will test | ordinary HOME / private HOME; direct TMPDIR / symlink TMPDIR (`tests/test_codex_review_run.py` private HOME, `tests/test_gate_tmp.py` private TMPDIR, `tests/test_gh_pr_merge_coordination.py` temp socket paths) |
| Tool discovery | will test | host PATH / minimal runtime PATH with staged Git and Make (`tests/test_codex_review_run.py`, `tests/test_gh_pr_merge_coordination.py`, `tests/test_counter_model_delta_base.py` staged PATH + `make binary-guards-check` / `make negative-fixture-check`) |
| CI environment | will test | CI unset / CI=true (`CI` unset locally; `CI=true` on Woodpecker PR pipeline) |
| Reader: pytest / pytest-timeout / pytest-xdist | will test | Direct execution of all 8 modified test modules + 20/20 synthetic CPU-load stress run + full gate |
| Reader: scripts/check-test-binary-guards.py & scripts/check-negative-fixture-preconditions.py | will test | `make binary-guards-check`, `make negative-fixture-check`, old-vs-new parity test, and `controls/negative-fixture-preconditions --strict` |

### Approved Conditions (`rev=81`) & Pre-Split Baselines on `7d91b89b`

- Orchestrator `rev=81` (`GATE: GO-WITH-CONDITIONS #2228`, Option B approved):
  - Shared readiness-wait helper per signal test file with distinct early-exit vs readiness-timeout diagnostics bounded well under 120s.
  - Loosened bounds tied to underlying fallback/sleep constants (`kill_elapsed` vs `gh-pr-merge-coordination.py` `threading.Timer` fallback; `timeout -s TERM 20` vs `_MAKE` sleep).
  - Pre-split baseline assertion counts on `7d91b89b` (must be preserved 100% after split):
    - `tests/test_counter_model_delta_base.py::test_pass5_...`: `53` `assert` statements, `1` `pytest.raises`
    - `tests/test_agy_wave_worker.py::test_agy_cross_process_spoof_host_...`: `52` `assert` statements, `0` `pytest.raises`
  - Option B (`scripts/check-negative-fixture-preconditions.py`) in its own commit, byte-identical output on real `tests/` and `controls/negative-fixture-preconditions --strict`, plus committed old-vs-new parity test.
  - `tests/test_gh_pr_merge_coordination.py` in its own commit, sequenced after `#2209` merges.
  - Synthetic load reproduction (8 CPU burners, 20 iterations of the 3 signal tests, ONE short slotted run): RED on `7d91b89b`, 20/20 GREEN after fixes.
  - Binding `--required` Codex review (not security class).
  - PR body explicitly notes `tests/test_gate_tmp.py::test_a_timeout_kill_removes_the_root` is expected to be stable for removal from the wave flake baseline.
