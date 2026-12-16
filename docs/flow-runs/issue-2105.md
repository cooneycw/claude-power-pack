# Flow run record - issue #2105

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=a77554e79ccf4945a2e2d3b3f36d3e53 -->
## Run 1

- Run-id:            a77554e79ccf4945a2e2d3b3f36d3e53
- Run-start:         d380ad7abdf08894426b59718ed60fe0b83e20a3
- Salvage:           d380ad7abdf08894426b59718ed60fe0b83e20a3
- Salvage-Reason:    adopted unmodified: both branch commits (2c2bc489, d380ad7a) were written by an Antigravity (Gemini) session, conversation d5899fa4-fae2-471c-97f8-7206f528beb9, and handed over for finish
- Issue:             #2105
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner, via the Kyle master job K1385 assignment relayed by the fleet orchestrator
- Recorded at:       2026-12-15T10:12:49Z

### Section B evidence
none - no merged PR or superseding issue addresses rate_limit_event in lib/claude_run.py on origin/main (2079b9eb); STREAM_TYPES there is still {system, assistant, user, result}.

### Section C - the approved plan
1. `lib/claude_run.py` - accept rate_limit_event (keys type/rate_limit_info/session_id/uuid only, dict rate_limit_info, non-empty uuid, session_id checked by the shared per-event check, never echoed); tool_result without is_error reads as DONE
2. `lib/claude_run.MANIFEST.sha256` - re-pin the bundle digest
3. `tests/test_claude_run.py` - accept / omitted-is_error cases plus six malformed or smuggled rate_limit_event refusals
4. `controls/claude-run/control.json` - register good-rate-limit-event and bad-malformed-rate-limit-event
5. `controls/claude-run/fake-claude.py.tmpl` - fake emits scenario rate_limit_events before the result
6. `controls/claude-run/cases/good-rate-limit-event/case.fixture` - live-shaped rate_limit_event, expect GOOD
7. `controls/claude-run/cases/bad-malformed-rate-limit-event/case.fixture` - non-dict rate_limit_info with a planted secret, expect BAD and no echo
8. `controls/antigravity-skill-build/codex-baseline.json` - baseline update for the changed claude_run bundle

Scope: small (one parser branch, one relaxed field check). Risk: widening the stream allow-list could admit a frame that carries tool or content payloads; the key allow-list and the smuggled-payload tests bound it. Risk: omitted is_error now reads DONE, which is the stricter reading for disallowed-tool detection.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree; main checkout not covered (no install path changes) |
| Harness | will test - Claude install (live `claude-run.py ask` + `validate` against claude 2.1.322); Codex install not covered - no skill text changes |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone stream parser |
| CI provider | not covered - local checks only until the finish gate and PR CI |
| Project state | not applicable - parser change, no adopted-file behaviour |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | not applicable - no history reads |
| Run location | will test - invoked from the CPP root; from another directory not covered (no path resolution changes) |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - snapshot permission code untouched |
| Home and temporary paths | not applicable - child env code untouched |
| Tool discovery | not applicable - fake claude injected on PATH, unchanged |
| CI environment | not covered - local checks only until PR CI |
