<!-- flow-run n=1 id=e319f283e9504d609a469d91eadeddff -->
## Run 1 - issue #2228 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2228
- Read at:      2026-12-24T12:44:40Z
- updatedAt:    2026-12-24T11:37:10Z   (context only - moves on comments and labels)
- Body digest:  5bd0c78b86d4ca2103d0ce261e669fb16419b0018024ca4e1d9af653fed4dd51   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2109 of 2109 (cap 16384)

### Body as read
## Problem

The main-branch push pipeline goes red on tests unrelated to the merged change, when Woodpecker (whose 2 agents run on the same host as the developer sessions) overlaps a local full-suite gate. Seen in the claude-complete wave:

| Pipeline | Commit | Failures |
|---|---|---|
| 4494 push | 499b9f8c (#2148) | 3 failed, all pytest-timeout >120s: `test_agy_wave_worker` spoof-host, `test_control_cleanup_relay` BAD-stale, `test_counter_model_delta_base` pass5 |
| 4505 push | 4bd8aafa (#2212) | 3 failed, none a timeout: `tests/test_codex_review_run.py::test_review_cleans_the_private_home_and_keeps_output_on_signal[1,2,15]`, `assert child-home-ready.exists()` false |
| 4506 PR #2226 | 03890dc0 | 5 of 6 load-class: 3 timeouts, plus `tests/test_gh_pr_merge_coordination.py::test_interrupt_stops_the_child_before_releasing_the_lease[2,15]`, `assert calls.log.active.exists()` false |

Two mechanisms:

1. **Fixed 120s pytest-timeout** on tests that take 20-35s alone, but exceed 120s when 3 suites share the host. `test_counter_model_delta_base::test_pass5_...` failed in two of the three runs.
2. **Signal tests with a bounded wait for a child marker file** (`child-home-ready`, `calls.log.active`). Under load the child has not written the marker when the wait expires, so the test asserts before it sends the signal.

## Fix (to decide)

- Make the marker waits deadline-generous and event-driven (wait for the marker up to the test timeout, and fail with "child never became ready" instead of a bare `exists()` assert).
- For the recurring slow tests: profile them, and split or raise their per-test timeout, instead of relying on host idleness.
- Host side (separate, post-wave): make the test slot CI-load-aware and FIFO, so a local gate does not start while 2 pipelines are running.

## Acceptance

- The named tests pass 20/20 under a synthetic 3-suite load (for example `stress-ng` or two concurrent `pytest -n 8` runs).
- A marker-wait failure names the child's readiness, not a missing file.

Found in the claude-complete wave, 2026-12-24. Related: #2200 (earlier timing flake), #2052.


<!-- end of body -->
