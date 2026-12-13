<!-- flow-run n=1 id=857b746226764fd78d69ee62d7c5248d -->
## Run 1 - issue #2052 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2052
- Read at:      2026-12-12T09:59:28Z
- updatedAt:    2026-12-12T06:28:52Z   (context only - moves on comments and labels)
- Body digest:  b1f83ae3ce2edf1bbf9344b5ce73a7169951e20e3eb63a629404c0faa27c4175   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2504 of 2504 (cap 16384)

### Body as read
## What happens
Three CPP Woodpecker runs failed on a 120 s timeout in the host-update **refresh** path, all on the same CI agent; the same commits passed elsewhere and in local finish gates.

| pipeline | PR | failing case | result |
|---|---|---|---|
| 4208 | #2046 | `controls/antigravity-skill-install-fidelity` good-refresh (negative-controls step: UNRESOLVED, "timed out after 120s") | passed on rerun on another agent |
| 4217 | #2050 | same control and case | passed on rerun (4220) |
| 4224 | #2050 | `tests/test_host_update_integration.py::test_current_checkout_refreshes_all_from_one_revision` (pytest-timeout >120 s) | same test passed in 4220, in the PR's finish gate and in two targeted runs |

All three ran on one agent; every CPP pipeline on the other agent in the same period passed (4219, 4221, 4223). The failing agent's VM also runs a second CI agent, so its disk is shared.

## Cause (measured, not inferred)
#2039's matched measurement: a host-update refresh does ~1000 per-file fsyncs; the slowest refresh tests took 55-118 s per call on a loaded host versus 10-25 s once that cost is removed. Under disk contention a single refresh crosses the 120 s budget.

## Why #2039 doesn't fix it in CI
#2039 moves the test install home to tmpfs only when `/dev/shm` is large enough (2 GiB floor). Woodpecker step containers get Docker's default 64 MB `/dev/shm`, so CI falls back to disk. And the antigravity control runs `scripts/cpp-host-update.py` via its own `run-case.py`, outside pytest, so it never uses that fixture at all.

## Options (not yet decided)
1. Give CPP's CI step containers a larger `shm_size`, so #2039's guard admits tmpfs in CI (covers the pytest tests, not the control).
2. Put the control's HOME on tmpfs in `run-case.py` when available.
3. Raise the timeout budget for refresh-path tests and that control case (cheap; hides real slowness).
4. Batch the production updater's fsyncs (fixes the cause for users too; largest change).
5. Infrastructure: reduce disk contention on the affected CI host.

## Impact now
It blocks merges: every CPP PR whose CI lands on the affected agent at a busy moment can go red for a reason unrelated to its change, and the wave's restart rule forbids blind re-runs after the third occurrence.

Found while orchestrating the 2026-12-12 cicd wave (PR #2050 / #1939; evidence from #2039's measurement, `docs/measurements/host-update-test-cost-2039.md` once merged).

🤖 Generated with [Claude Code](https://claude.com/claude-code)

<!-- end of body -->

<!-- flow-run n=2 id=27552ee2623043da880c26b2b13e7090 -->
## Run 2 - issue #2052 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2052
- Read at:      2026-12-12T23:33:20Z
- updatedAt:    2026-12-12T17:50:08Z   (context only - moves on comments and labels)
- Body digest:  b1f83ae3ce2edf1bbf9344b5ce73a7169951e20e3eb63a629404c0faa27c4175   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2504 of 2504 (cap 16384)

### Body as read
## What happens
Three CPP Woodpecker runs failed on a 120 s timeout in the host-update **refresh** path, all on the same CI agent; the same commits passed elsewhere and in local finish gates.

| pipeline | PR | failing case | result |
|---|---|---|---|
| 4208 | #2046 | `controls/antigravity-skill-install-fidelity` good-refresh (negative-controls step: UNRESOLVED, "timed out after 120s") | passed on rerun on another agent |
| 4217 | #2050 | same control and case | passed on rerun (4220) |
| 4224 | #2050 | `tests/test_host_update_integration.py::test_current_checkout_refreshes_all_from_one_revision` (pytest-timeout >120 s) | same test passed in 4220, in the PR's finish gate and in two targeted runs |

All three ran on one agent; every CPP pipeline on the other agent in the same period passed (4219, 4221, 4223). The failing agent's VM also runs a second CI agent, so its disk is shared.

## Cause (measured, not inferred)
#2039's matched measurement: a host-update refresh does ~1000 per-file fsyncs; the slowest refresh tests took 55-118 s per call on a loaded host versus 10-25 s once that cost is removed. Under disk contention a single refresh crosses the 120 s budget.

## Why #2039 doesn't fix it in CI
#2039 moves the test install home to tmpfs only when `/dev/shm` is large enough (2 GiB floor). Woodpecker step containers get Docker's default 64 MB `/dev/shm`, so CI falls back to disk. And the antigravity control runs `scripts/cpp-host-update.py` via its own `run-case.py`, outside pytest, so it never uses that fixture at all.

## Options (not yet decided)
1. Give CPP's CI step containers a larger `shm_size`, so #2039's guard admits tmpfs in CI (covers the pytest tests, not the control).
2. Put the control's HOME on tmpfs in `run-case.py` when available.
3. Raise the timeout budget for refresh-path tests and that control case (cheap; hides real slowness).
4. Batch the production updater's fsyncs (fixes the cause for users too; largest change).
5. Infrastructure: reduce disk contention on the affected CI host.

## Impact now
It blocks merges: every CPP PR whose CI lands on the affected agent at a busy moment can go red for a reason unrelated to its change, and the wave's restart rule forbids blind re-runs after the third occurrence.

Found while orchestrating the 2026-12-12 cicd wave (PR #2050 / #1939; evidence from #2039's measurement, `docs/measurements/host-update-test-cost-2039.md` once merged).

🤖 Generated with [Claude Code](https://claude.com/claude-code)

<!-- end of body -->
