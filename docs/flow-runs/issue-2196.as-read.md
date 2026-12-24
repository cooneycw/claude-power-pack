<!-- flow-run n=1 id=0673bd7f05df4493acb42aa4fb317dc4 -->
## Run 1 - issue #2196 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2196
- Read at:      2026-12-24T01:55:44Z
- updatedAt:    2026-12-22T21:31:01Z   (context only - moves on comments and labels)
- Body digest:  1834985823334913b561ddd7c3cfbccd37365140cf180d9cda56357a86c48412   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1857 of 1857 (cap 16384)

### Body as read
## Problem

`lib/agy_run.py` `source_fingerprint()` (line 504 on c76d91ec) hashes `git for-each-ref --format=%(objectname) %(refname)` for the whole repository. It takes the fingerprint before and after an agy run, and refuses the run if the two differ: `exit 3, the source checkout changed during the run`.

Refs are shared by every linked worktree of a repository. Any commit, branch update or fetch-updated remote ref in ANY other worktree during the run therefore aborts the review, even when this checkout's HEAD, index, status and tracked bytes never changed.

## Observed

claude-complete wave, 2026-12-22. worker-03's `/agy:code_review` of #2170 (the mandatory security-class second review) was refused twice with exit 3. A sibling session committed to `issue-2188-...` during the ~7 minute run. worker-03's tree, index and HEAD did not change. With several sessions working in worktrees of one repository, an agy review of more than a few minutes cannot reliably finish.

## Fix

Scope the fingerprint to what the review reads: this checkout's HEAD commit, the ref HEAD points to (if any), index, status and tracked working bytes. Drop the repository-wide `for-each-ref` component, or limit it to `HEAD` and the checked-out branch ref.

State in the docstring and `docs/scripts/agy-run.md` why other refs are not evidence that this checkout changed.

## Acceptance

- A red-first test: an agy run (fake agy) in worktree A, while a commit is made on a branch checked out in worktree B, completes, and the fingerprints still match.
- Still refused: a change to A's HEAD, index, tracked bytes or untracked files during the run, with each case tested.
- The checked-out branch ref moving (for example, a commit from another process into A) is still refused.

Lane note: edits `lib/agy_run.py`, so it goes after #2188 (and #2144 is held behind #2188).


<!-- end of body -->
