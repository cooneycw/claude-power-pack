<!-- flow-run n=1 id=c530be69434d40df939b333908476795 -->
## Run 1 - issue #2211 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2211
- Read at:      2026-12-23T21:15:40Z
- updatedAt:    2026-12-23T12:10:01Z   (context only - moves on comments and labels)
- Body digest:  0e58642e2cff10d2a3298ddbfe92f85259dfe3038fdb56f71b822d623fa77019   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1838 of 1838 (cap 16384)

### Body as read
## Problem

`lib/claude_run.py`'s source fingerprint (around line 836 on main `545c074c`) includes `for-each-ref` over **every ref in the repository** and the shared git metadata. Each linked worktree shares the common git dir, so any sibling session's commit, fetch or branch update during a native Claude review changes the fingerprint, and the run is refused:

```
CLAUDE_RUN: refused (the source checkout changed during the run [tools seen: Read:DONE, Grep:DONE, ...])
```

This is the same defect class as #2196 (agy-run), in claude-run.

Observed in the claude-complete wave on 2026-12-23: worker-02's native Claude review of #2191 at `684f4d97` was refused after about 20 read-only tool calls. `git status` was clean before and after, HEAD and origin/main did not move, and other workers were committing in sibling worktrees at the time. With 4 parallel workers, native Claude reviews from a linked worktree cannot reliably complete.

## Fix

Fingerprint what the review actually reads: HEAD, the index, tracked, untracked and dir content of THIS worktree, and the refs that HEAD resolves through. Leave out unrelated refs and the shared metadata that sibling worktrees legitimately change. Keep the refusal for a change to this worktree's content or HEAD. Fix it together with #2196, or after it, with the same rule.

## Acceptance

- A test: a sibling worktree commits during a review, and the run is accepted. It is red on main.
- A test: changing this worktree's tracked file or HEAD during a review is still refused.
- Bundled mirrors (flow-doctor and flow-repair lib/claude_run.py) regenerated; serializes on codex-baseline.json; follows #2205, which edits the same file.

Interim workaround: run the review against a private clone (`git clone --no-local`) at the same head, as ratified for agy reviews while #2196 is open.


<!-- end of body -->
