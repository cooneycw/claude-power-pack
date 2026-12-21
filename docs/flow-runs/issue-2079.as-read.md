<!-- flow-run n=1 id=6cb61a645b754e2b84c67b4aeb0d1949 -->
## Run 1 - issue #2079 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2079
- Read at:      2026-12-14T12:51:03Z
- updatedAt:    2026-12-13T17:17:50Z   (context only - moves on comments and labels)
- Body digest:  10f84e8d620336224ed8ada405e433ecdf754c9e8152693673c079d4f14b704c   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1037 of 1037 (cap 16384)

### Body as read
## Summary
Complete the `qwen:*` command suite by adding `/qwen:exec`, `/qwen:auto`, `/qwen:status`, and `/qwen:help`, mirroring `#2064` (`agy:*`) and `#2065` (`copilot:*`) and building on `#2062` (read-only `/qwen:ask` & `/qwen:code_review`) and `#2045` (dynamic served-model discovery).

## Scope
- `/qwen:exec` — single-shot execution via Qwen Code with environment scrubbing and bounded artifact handling.
- `/qwen:auto` — autonomous task execution loop with Qwen Code following CPP's `/flow:auto` and counter-model review gates.
- `/qwen:status` — health, model availability (via `#2045`), and active session/run status for the local Qwen backend.
- `/qwen:help` — command reference and usage documentation.
- Packaged as skills across all installed harnesses (Claude, Codex, AGY, Qwen).

## Acceptance Criteria
- All four commands exist with parity tests, negative controls, and documentation matching the `#2064` / `#2065` command-family contract.
- Uses `#2045` dynamic model listing rather than hard-coded model names.


<!-- end of body -->
