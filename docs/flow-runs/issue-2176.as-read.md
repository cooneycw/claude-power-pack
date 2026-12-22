<!-- flow-run n=1 id=95db4be98f144ddfa98671f364af546a -->
## Run 1 - issue #2176 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2176
- Read at:      2026-12-21T18:41:39Z
- updatedAt:    2026-12-21T14:45:17Z   (context only - moves on comments and labels)
- Body digest:  1b2d34ee44c891b0f269af75a23207a24df1fe2ef070ee5bec4d1f15734c2eed   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 4945 of 4945 (cap 16384)

### Body as read
## Summary

In multi-terminal AGY `/flow-wave` runs (separate `agy` CLI processes on the same host), calling native `send_message` with a peer's `agy:<conversation-id>` triggers **conversation split-brain**: the sender's `agy` process loads the target conversation from the shared `~/.gemini/antigravity-cli/brain/<conversation-id>` directory into its own server and runs a **second concurrent execution of that same conversation** in parallel with the peer's original process.

## Observed live failure (2026-12-21, `agy 1.6.1`, CPP `64b2b976`)

Setup: 4 separate host `agy` terminal sessions (1 orchestrator + 3 workers) registered in one wave. Each terminal had its own `agy` PID and distinct conversation UUID.

1. Worker-02 (separate PID) followed the AGY `flow-register` / `flow-wave` handshake instruction to send a native `send_message` to the orchestrator's bootstrap conversation UUID while the orchestrator's own PID was mid-turn handling Worker-02's mailbox hello.
2. At the exact second of `send_message` delivery, the sender's server loaded the orchestrator conversation from disk, emitted `[Notice] All your subagents and background tasks have been stopped due to server restart`, and began executing a **parallel `PLANNER_RESPONSE`** for the same conversation ID.
3. Result across the wave:
   - **Orchestrator transcript (`transcript.jsonl`)**: duplicate, non-monotonic interleaved `step_index` sequences (first duplicate at `step_index=33`, 51+ jumps total); two concurrent executions simultaneously registered policy revisions (`rev 2` and `rev 3` 4s apart), created conflicting generation-2 completion assignments, and sent duplicate outbox revisions.
   - **Worker-01**: received cross-process `send_message`, forked into two concurrent executions — one acknowledged stand-down with zero edits while the cloned branch kept executing and submitted a Step 3 ELI5 report 2 minutes later.
   - **Worker-03**: independently detected two diverged `step_index` branches running simultaneously across two `agy` PIDs (`step_index` 103..115 vs 57..68), receiving each other's background task completion notifications.

## Root cause in CPP wave/register packaging and scripts

Multiple CPP surfaces unconditionally direct or suggest native `send_message` to any `agy:<conversation-id>` peer without gating on **same-process / `--subagents` mode** (same `agy` ancestor PID):

- `lib/antigravity_commands.py:2960` (`_WAVE_SESSION`): *"For AGY peers use the bootstrap conversation ID to request a native reply."* (no same-process restriction)
- `lib/antigravity_commands.py:3034-3036` (`_wave_mailbox`): mentions *"For AGY peers in the same instance, also use native `send_message`"*, but does not define how to check same-instance (identical `agy` ancestor PID vs different PID) or warn that cross-process `send_message` causes split-brain.
- `.claude/commands/flow/register.md:388` and `.claude/commands/flow/wave.md:356`: recommend native `send_message` for AGY peers without restricting to `--subagents` / same-PID peers.
- `scripts/flow-wave-mailbox.sh:2679` and `scripts/flow-wave-registry.sh:4607, 4639, 5295`: unconditionally emit `use watch --peek or AGY send_message` / `an AGY peer's native send_message to <UUID>` even when sender and recipient have different `agy` PIDs.

## Proposed fix

1. **Forbid cross-process `send_message` in multi-terminal AGY mode** across `lib/antigravity_commands.py`, `.claude/commands/flow/wave.md`, and `.claude/commands/flow/register.md`:
   - Native `send_message` is allowed **only** in single-process `--subagents` mode (where sender and recipient share the same `agy` server/PID, i.e., parent ↔ `invoke_subagent` child).
   - In multi-terminal AGY mode (distinct `agy` PIDs), require **mailbox-only** transport (`flow-wave-mailbox.sh send` + session-owned `watch --peek` + explicit `ack`) and explicitly prohibit calling `send_message` to a peer in another `agy` process.
2. **Update runtime hints in `scripts/flow-wave-mailbox.sh` and `scripts/flow-wave-registry.sh`** so cross-PID AGY notifications do not instruct `native send_message` (only suggest `send_message` when the peer shares the caller's `agy` PID / `--subagents` instance; otherwise direct mailbox `watch --peek` + `ack`).
3. **Clarify multi-terminal AGY identity verification** when `send_message` is disabled (since cross-process native `send_message` cannot safely supply an observed transport address without triggering split-brain).
4. **Negative control / regression tests:**
   - Assert generated AGY `flow-wave` and `flow-register` skills explicitly prohibit cross-process `send_message` in multi-terminal mode and scope `send_message` to same-instance `--subagents` only.
   - Assert `flow-wave-mailbox.sh send` / `flow-wave-registry.sh list` do not emit a `send_message` hint for a different-PID AGY peer (negative control: fails on current unfixed scripts which emit `native send_message` unconditionally).


<!-- end of body -->
