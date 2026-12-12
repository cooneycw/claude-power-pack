<!-- flow-run n=1 id=cd58b94f39084744b88f68e917aba23c -->
## Run 1 - issue #2021 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2021
- Read at:      2026-12-12T00:20:10Z
- updatedAt:    2026-12-11T22:44:46Z   (context only - moves on comments and labels)
- Body digest:  104b21a37e16b01711f598717414f3925e019947b061c99496b1abd7f1970d6d   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2006 of 2006 (cap 16384)

### Body as read
## Context

Owner ruling (2026-12-04, recorded on cooneycw/kyle#2130): claude-power-pack merges get the same durable main-push barrier as kyle and skillc. Kyle's side is cooneycw/kyle#2919, which adds this repository to Kyle's barrier allowlist.

## Gap on this side

Read-only scan of `main` @ `cda330b1`. Kyle's allowlist alone cannot activate the barrier for CPP merges, because CPP's merger never calls it:
- `scripts/gh-pr-merge.sh:366-370` loads `coordination_admission_on`;
- `:1978-1980` only skips the legacy `wait_out_woodpecker_queue` when admission is on;
- `:2091` runs the real `gh pr merge`;
- there are **no** `main-merge`, `begin-merge` or `record-merge` calls anywhere in the script. The scan's positive control found the admission hook and the merge call, so this zero is real.

So today a CPP merge under service admission neither holds `main-merge` nor records durable intent, the squash SHA or the main-CI wait. On 2026-12-04, CPP #2020 was serialized only because the merging session held the lease by hand.

## Change

Under service admission, `gh-pr-merge.sh` should, through the bundled `kyle-lock` (`CPP_KYLE_LOCK_BIN`, the same client the finish gate uses):
1. acquire and renew `main-merge`;
2. call `begin-merge` (repo `cooneycw/claude-power-pack`, PR number) **before** `gh pr merge`;
3. resolve the squash SHA and call `record-merge` with the same fence and barrier;
4. keep the lease until the CPP push/main CI is terminal, then release. Red or canceled CI releases as red, never as approval.

Lease loss or an unavailable authority means wait (exit 75), never a merge.

## Acceptance

- [ ] Committed cases: admission ON plus an allowlisted repo gives begin → merge → record → terminal release; admission OFF keeps today's behaviour; an unavailable authority refuses to merge.
- [ ] Negative control: a merge path that skips `begin-merge` is caught by the test.
- [ ] Lands after, or together with, cooneycw/kyle#2919, since Kyle's allowlist must accept CPP first.


<!-- end of body -->
