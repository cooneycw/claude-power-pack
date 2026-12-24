<!-- flow-run n=1 id=efc06882675e4cf1a1a0ed4d8f1251ca -->
## Run 1 - issue #2227 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2227
- Read at:      2026-12-24T16:32:34Z
- updatedAt:    2026-12-24T16:30:36Z   (context only - moves on comments and labels)
- Body digest:  11bad50c407d5b29e076d129b27218ade19c7700af0d2ef641a96d77f77fb627   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2250 of 2250 (cap 16384)

### Body as read
## Problem

#2211 (PR #2226) narrowed `lib/claude_run.py`'s source fingerprint, so that a sibling worktree's activity no longer aborts a Claude review. Five passes of Codex review converged. The remaining items were deliberately left out under a "when in doubt, BIND" rule plus a no-more-fix-rounds cap. They are hardening or false-refusal items, not known bypasses of a changed review input. Listed here so they are not lost.

### Released or unbound, needing a decision (pass-5 deferrals)
1. Reftable backend: root refs outside the fixed list (`BISECT_EXPECTED_REV`, `NOTES_MERGE_PARTIAL`, ...) are not bound. The files backend covers them via the git-dir walk; reftable is unexercised.
2. A sibling's own `config --worktree core.hooksPath` pointing into released common-dir state: that hook directory is not walked. It steers the sibling's git, not this checkout's. Confirm, or bind.
3. A shared `branch.<sib>.remote` override that hides a global or system value: removing the override is undetected (the sibling's push destination).
4. HEAD's intermediate symbolic hops (`HEAD -> alias -> branch`) are released; only the final branch and commit are bound. The reviewed bytes are unchanged. Decide whether the issue's "refs that HEAD resolves through" wording requires binding each hop.
5. First creation of `objects/info` can falsely refuse (fails closed). Find a narrower release.
6. LOW: the split-index acceptance test uses a placeholder `sharedindex`.

### Kept BOUND, causing false refusals (documented limits in #2211)
- Sibling rebase / `pull --rebase` / sequencer state: a review refuses while any sibling is mid-rebase.
- The Git LFS `lfs/` store.
- Editor branch keys (`branch.<x>.*` beyond remote, merge, rebase, description).

For each, decide release-with-proof or keep-bound-and-document. Any change must be mirrored in `lib/agy_run.py` (#2196): the parity test imports `lib.claude_run`.

## Acceptance

- Each item is resolved: released with a red-first sibling-activity acceptance test, or bound with a refusal test and a documented limit.
- The parity test with `lib/agy_run.py` stays green.

Blocked by #2211 (PR #2226) and #2196.

Found by the #2211 Codex passes 4-5 and live native reviews, claude-complete wave, 2026-12-24.


<!-- end of body -->
