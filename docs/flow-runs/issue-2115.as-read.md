<!-- flow-run n=1 id=de6d169eabea43e2982965d2faab2bf3 -->
## Run 1 - issue #2115 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2115
- Read at:      2026-12-17T14:16:37Z
- updatedAt:    2026-12-16T13:13:46Z   (context only - moves on comments and labels)
- Body digest:  b12d1840b2d8051d81972c63a5cf50706efe4b7ca27c6c24596b3b05172a6e35   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 4740 of 4740 (cap 16384)

### Body as read
Found by the Codex review (pass 1, gpt-6.3-astra, scope full) of #2109, at its branch head 6fb34714. #2109 is narrowed to the `codex-ask` and `codex-code_review` AGY skills by the orchestrator's ruling. `flow-auto`, `flow-start` and `flow-finish` stay unpackaged until the shared flow helpers recognise an Antigravity (AGY) session. This issue tracks that work.

Scope: AGY session identity in
- `scripts/flow-preflight.py --harness auto`
- `flow-worktree-claim.sh`
- `scripts/flow-plan-record.py` `run_identity()`

H4 is a **data-loss risk**: on resume, an AGY-only session is never the continuing owner. Step 1 can therefore delete an uncommitted, approved plan section as scratch.

The findings below are quoted verbatim from the review. Each one carries its reproduction. The `lib/antigravity_commands.py` line anchors refer to the #2109 branch.

### H1 [HIGH] Native AGY sessions fail the mandatory flow-auto preflight
- Kind: correctness
- File: lib/antigravity_commands.py:101
- Issue: The newly packaged `flow-auto` invokes `flow-start-resolve.sh --require-preflight`, which selects `--harness auto`. `scripts/flow-preflight.py:175` recognizes only Claude and Codex identities. I reproduced exit 3, `Active harness is ambiguous`, with only `ANTIGRAVITY_CONVERSATION_ID` set. The advertised AGY lifecycle stops before reading the issue or creating a worktree.
- Suggestion: Add AGY recognition and host-engine resolution to the mandatory preflight, with a regression test using an AGY-only environment. Keep the preflight mandatory.

### H2 [HIGH] The generated review procedure excludes AGY and selects Claude evidence
- Kind: correctness
- File: lib/antigravity_commands.py:71
- Issue: `_CLAUDE_SESSION_BRANCH` describes an AGY receipt selector, but acknowledgements are consumed only by the scanner. They never reach `SKILL.md`. The generated `flow-auto` still restricts Step 5.1b to Claude sessions and explicitly passes `--implementer-session-id "$CLAUDE_CODE_SESSION_ID"` in Step 5.1d. AGY-only environments can fall back to automatic identity detection when that argument is empty, but an inherited Claude ID explicitly selects the wrong implementer. `flow-finish` also lacks the promised AGY instructions.
- Suggestion: Render AGY-specific review and receipt instructions for both skills, including `--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"` for completed and skipped reviews. Assert the actual generated instructions and test mixed-harness environments.

### H3 [HIGH] AGY worktree claims immediately become stale
- Kind: correctness
- File: lib/antigravity_commands.py:119
- Issue: Both newly packaged start procedures invoke `flow-start-resolve.sh --verify`, which delegates ownership to `flow-worktree-claim.sh`. That helper recognizes Claude and Codex identities only and otherwise records the transient parent PID with an empty session ID. The #2057 measurement documents this exact failure for AGY shells. Once verification exits, another session can automatically take over the worktree while the original AGY session is still implementing the issue.
- Suggestion: Extend worktree ownership to use the AGY conversation ID and long-lived AGY ancestor, following the existing wave-registry implementation. Test ownership across separate command invocations and refusal of a competing conversation.

### H4 [HIGH, data-loss risk] Resuming flow-auto can discard an AGY session's approved plan
- Kind: correctness
- File: lib/antigravity_commands.py:101
- Issue: The packaged procedure runs `flow-plan-record.py start` on every lane, including resume. `run_identity()` in `scripts/flow-plan-record.py:605` ignores AGY identities. Consequently, an AGY-only session never qualifies as the continuing owner. Re-entering Step 1 restores the committed record or deletes an uncommitted record as scratch, then mints a new run ID. This can destroy the current conversation's approved plan before its implementation checkpoint.
- Suggestion: Add an AGY run-owner namespace keyed by `ANTIGRAVITY_CONVERSATION_ID`. Test same-conversation resume with an uncommitted approved section and a distinct conversation taking over.

## Done when

- An AGY-only environment (only `ANTIGRAVITY_CONVERSATION_ID` set) passes `flow-preflight --harness auto`.
- That environment holds a worktree claim across separate command invocations, and a competing conversation is refused.
- It resumes its own uncommitted, approved plan section without loss, and a distinct conversation takes over cleanly.
- Each of these has a regression test that fails on the current helpers.
- After that, `flow-auto`, `flow-start` and `flow-finish` can be packaged as AGY skills, with the H2 review and receipt instructions rendered for AGY.


<!-- end of body -->
