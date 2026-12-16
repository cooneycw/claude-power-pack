<!-- flow-run n=1 id=a77554e79ccf4945a2e2d3b3f36d3e53 -->
## Run 1 - issue #2105 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2105
- Read at:      2026-12-15T10:12:37Z
- updatedAt:    2026-12-15T08:40:25Z   (context only - moves on comments and labels)
- Body digest:  d585db7e2bf6f92cbb22a278d09dbc98182121c166a9b00a601802bca3b07e7a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1489 of 1489 (cap 16384)

### Body as read
### Problem
Live post-merge smoke test of `scripts/claude-run.py ask` against real `claude` CLI (`2.1.322 (Claude Code)`) fails closed with:

```
CLAUDE_RUN: refused (claude stream has an unrecognised event)
CLAUDE_RUN_EXIT=3
```

### Observed live `stream-json` sequence (`claude 2.1.322`)
With `--print --verbose --output-format stream-json --permission-mode plan --tools Read`, real `claude 2.1.322` emits:
- `type='system'`, `subtype='init'`
- `type='system'`, `subtype='thinking_tokens'`
- `type='assistant'`
- **`type='rate_limit_event'`** (`keys=['rate_limit_info', 'session_id', 'type', 'uuid']`)
- `type='result'`, `subtype='success'`

`lib/claude_run.py:114` currently defines:
```python
STREAM_TYPES = frozenset({"system", "assistant", "user", "result"})
```
so `parse_stream()` refuses any live run that emits a `rate_limit_event` frame.

### Fix
1. Allow `rate_limit_event` in `lib/claude_run.py` `STREAM_TYPES` with strict schema validation (object with matching `session_id`, dict `rate_limit_info`, no tool/content payloads, never echoed raw in diagnostics).
2. Update `lib/claude_run.MANIFEST.sha256` and `controls/claude-run` / `tests/test_claude_run.py` with positive (`rate_limit_event` with valid `session_id`) and negative (malformed `rate_limit_event` / mismatched `session_id`) coverage.
3. Re-run the live `scripts/claude-run.py ask` + `validate` smoke check against real `claude 2.1.322` and record the passing measurement.

Follow-up to #2061 (alongside #2097).

<!-- end of body -->
