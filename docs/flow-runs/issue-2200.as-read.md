<!-- flow-run n=1 id=3e653a24a0ec42c28e5e0b06264083fc -->
## Run 1 - issue #2200 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2200
- Read at:      2026-12-23T00:55:13Z
- updatedAt:    2026-12-22T23:39:11Z   (context only - moves on comments and labels)
- Body digest:  77598f3ab42e0467eaffb0cc4ed1cafe562152a73e3437876f2ba039b20dfd37   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1536 of 1536 (cap 16384)

### Body as read
## Problem

`tests/test_gh_pr_merge_coordination.py::test_renewal_continues_during_the_blocking_remote_command` is timing-dependent:

- the stubbed `gh pr merge` blocks for a fixed `sleep 0.3` (line 77);
- renewals run every `CPP_KYLE_MERGE_RENEW_SECONDS=0.01` (line 86);
- each renewal spawns the Python fixture `tests/fixtures/gh-pr-merge-coordination/fake-lock.py`, which logs `event heartbeat-during-merge` only while the merge marker exists;
- the test asserts at least **2** such events (line 159).

On a loaded runner, two Python process start-ups can exceed the 0.3 s window, so only one renewal lands inside it.

## Observed

Woodpecker pipeline 4449 (PR #2199, which only changes unrelated tests), 2026-12-22: `FAILED ...::test_renewal_continues_during_the_blocking_remote_command - assert 1 >= 2`. Totals: 1 failed, 17,234 passed. The same test passed on pipelines 4445-4448 that day. The test dates from #2022.

## Fix

Make the window event-driven rather than timed: the stubbed merge blocks until the fixture has logged two `heartbeat-during-merge` events, with a generous upper bound such as 10 s, after which it fails with a clear message. The assertion stays `>= 2`, so the property (renewal continues during the blocking remote command) is still proven, and load can no longer starve it.

## Acceptance

- The test passes under artificial load: run it with `stress`-style CPU contention, or with an injected per-renewal start-up delay of 0.2 s.
- A mutation that stops renewals during the merge still fails the test.


<!-- end of body -->
