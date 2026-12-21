<!-- flow-run n=1 id=72596123494b49d0a22ea80e345def93 -->
## Run 1 - issue #2145 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2145
- Read at:      2026-12-20T12:00:26Z
- updatedAt:    2026-12-19T09:55:44Z   (context only - moves on comments and labels)
- Body digest:  45fa53f033ab8b046d38c43576020e30d67394cf95c0d1b1c6976e35ee3dcb7a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3335 of 3335 (cap 16384)

### Body as read
## Summary

Promote `.claude/commands/flow/wave.md` and `.claude/commands/flow/register.md` from `UNAVAILABLE` to `PACKAGED` in `lib/antigravity_commands.py` (`antigravity/skills/flow-wave/SKILL.md` and `antigravity/skills/flow-register/SKILL.md`) for CPP `v16.0.1` (Epic #1876, follow-up to #2056, #2057, and #2109), supporting **both** owner-ruled execution modes (Option C):

1. **Multi-terminal / mixed-harness mailbox parity (`flow-wave` + `flow-register` via `flow-wave-registry.sh` and `flow-wave-mailbox.sh`):**
   - Uses the #2057-measured AGY wave transport (`--driver agy`, `ANTIGRAVITY_CONVERSATION_ID` -> `agy:<id>`, `agy` ancestor PID).
   - Replaces Claude-only `run_in_background` + `watch --consume` examples (which `flow-wave-mailbox.sh` refuses with exit 11 inside AGY) with AGY's reactive `run_command` (`WaitMsBeforeAsync` + `NotificationTimeoutSeconds`) running `flow-wave-mailbox.sh watch --peek`, followed by `read`, explicit `ack`, and immediate re-arm.
   - Documents native `send_message` (`Recipient: "<conversation-id>"`) as the AGY-to-AGY fast path alongside the durable mailbox, `/compact` between issues, and fresh-shell `run_command` discipline (`env -u CLAUDE_CODE_SESSION_ID -u CODEX_THREAD_ID -u CLAUDE_PID` where mixed env vars exist).
2. **Single-session native AGY subagents mode (`flow-wave --subagents`):**
   - Allows one AGY orchestrator session to spawn parallel native AGY `self` subagents (`invoke_subagent` with `TypeName: "self"`, `Workspace: "inherit"` so `flow-start-resolve.sh` out-of-repo git worktrees persist on the repository).
   - Subagent workers still register in `flow-wave-registry.sh` (`--driver agy --files ...`), enforce `lane-check` and `flow-wave-lexicon` (`GATE: GO #N`, `LANE: GRANT`, `MERGE: AUTHORIZED #N`, `LEDGER`), pause at `flow-auto` Step 3 ELI5 for orchestrator ruling via durable mailbox + reactive `send_message`, and respect `--merge-authority`.

## Acceptance Criteria

- [ ] `flow/register` and `flow/wave` move from `UNAVAILABLE` to `PACKAGED` in `lib/antigravity_commands.py` with bounded occurrence rules in `_APPROVED_OCCURRENCE_PATTERNS` and deterministic AGY adaptations (`_FLOW_REGISTER_AGY_REPLACEMENTS`, `_FLOW_WAVE_AGY_REPLACEMENTS`).
- [ ] Generated `antigravity/skills/flow-register/SKILL.md` and `antigravity/skills/flow-wave/SKILL.md` replace Claude `watch --consume` / `run_in_background` instructions with AGY `watch --peek` (`WaitMsBeforeAsync` + `NotificationTimeoutSeconds`) + `read` + `ack` + re-arm, and document `flow-wave --subagents` (`invoke_subagent` + `send_message` + `Workspace: "inherit"` out-of-repo worktrees + registry/lexicon enforcement).
- [ ] Generated `antigravity/skills/flow-auto/SKILL.md` updates its `flow-wave` cross-reference (`flow-wave` is now available on AGY).
- [ ] Regression tests (ADR 0008 RED -> GREEN) execute the generated AGY `flow-register` and `flow-wave` shell blocks end-to-end against `flow-wave-registry.sh` and `flow-wave-mailbox.sh` under `ANTIGRAVITY_CONVERSATION_ID` (verifying `--driver agy`, `watch --consume` refusal vs `watch --peek` wake + `read` + `ack`, `lane-check`, lexicon transition tokens, and bounded construct rejection).
- [ ] `make antigravity-skills-check`, AGY negative controls, and `cpp-host-update.py` package-count/sync checks pass.

Refs #1876, #2056, #2057, #2109

<!-- end of body -->
