<!-- flow-run n=1 id=fb99c9d4bdcd449d9ad2da2f441bc97e -->
## Run 1 - issue #2205 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2205
- Read at:      2026-12-23T07:39:39Z
- updatedAt:    2026-12-23T07:34:19Z   (context only - moves on comments and labels)
- Body digest:  a948bf9dbd866c5c10998ab87d3c4938aa0d149d67b69afc28d2510d347621e8   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1711 of 1711 (cap 16384)

### Body as read
## Problem

`lib/claude_run.py` refuses every Claude stream that carries a `rate_limit_event` with a top-level key outside `RATE_LIMIT_EVENT_ALLOWED_KEYS = {"type", "rate_limit_info", "session_id", "uuid"}` (line 115, check at around line 1317):

```
CLAUDE_RUN: refused (claude rate_limit_event carries unexpected fields)
```

With Claude Code 2.1.356 on this host, a native Claude code review (`python3 ~/.claude/scripts/claude-run.py code-review`) ran for 1m31s on #2148's branch and then exited 3 with that refusal. So **no native Claude review can complete**, and every wave or security-class change that needs a non-agy second reviewer is blocked.

## Observed

claude-complete wave, worker-01, #2148 head `d059cba8`, 2026-12-23. The verbatim refusal is above. The name of the new field was not captured.

## Fix

1. Capture the actual event shape (the key names only, never the values) from a live run, and record the CLI version.
2. Decide per key: allowlist a known-benign addition, or keep refusing. The strict allowlist exists for a reason (#2105), so do not switch to ignoring unknown keys wholesale. Each newly allowed key is named, has its type checked, and gets a test.
3. When the check refuses, include the unexpected key NAMES in the refusal, so the next drift can be diagnosed without another live run.

Mirrors: `codex/skills/flow-doctor/lib/claude_run.py` and `codex/skills/flow-repair/lib/claude_run.py` (regenerate them, and re-attribute codex-baseline.json).

## Acceptance

- A recorded fixture of the new event shape is accepted, and an event with an unknown key is still refused, with the key name shown in the message.
- One live `claude-run.py code-review` completes on this host.


<!-- end of body -->
