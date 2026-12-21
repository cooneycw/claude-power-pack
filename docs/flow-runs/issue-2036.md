# Flow run record - issue #2036

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=caa3596101c54d3aa26b06a82cd3d8d6 -->
## Run 1

- Run-id:            caa3596101c54d3aa26b06a82cd3d8d6
- Run-start:         0bd516cc53548bd1c04a145899a78f18d13c6d4b
- Issue:             #2036
- Base SHA:          0bd516cc53548bd1c04a145899a78f18d13c6d4b
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cicd wave orchestrator (kyle-cli-helper_v3), GATE: GO-WITH-CONDITIONS, mailbox rev 1 to worker-2038, 2026-12-11T20:59:00-05:00; wave policy authority-model orchestrator-only, under the owner's delegation
- Recorded at:       2026-12-12T01:59:20Z

### Section B evidence
Commits on origin/main since 2026-12-11T00:49Z touching the lane: none. Branch commits: ee4c18e6, b34c625a, 0bd516cc.
Merged PRs since filing: #2044, #2037 (neither touches the lane).
Duplicate/superseding issues: none. Parent kyle#2999; review summary kyle#3013; PR #2038 review comment 7633329499 (REQUEST_CHANGES at 0bd516cc).

### Section C - the approved plan
1. `lib/copilot.py` - refuse when the gateway token appears in the child's stdout OR stderr, before parsing or any packet is written; mkdtemp (0700) in the default temp location instead of dir="/tmp", refused if inside the reviewed checkout; add MultiEdit, WebSearch and Task to --disallowedTools.
2. `scripts/copilot-run.py` - validate maps only CopilotUnavailable to exit 3 (BAD); any other exception gives exit 4 "COPILOT_RUN: error".
3. `scripts/counter-model-receipt.py` - the gateway snapshot temp dir uses mkdtemp, not dir="/tmp"; receipt output proven byte-identical (sha256 before/after).
4. `tests/fixtures/copilot/gateway-bad-cases.fixture` - BAD cases two-models, non-int-budget and bad-model-pattern.
5. `controls/copilot-run/run-case.py` - multi-field mutations; an ERROR-shaped case proving exit 4 reads ERROR, never GOOD.
6. `controls/copilot-run/control.json` - register the new cases.
7. `tests/test_copilot.py` - seal != refetch; snapshot change and source change; token echoed on stdout and on stderr with no packet written; validate exit 4; disallowed list; temp dir 0700; TMPDIR-inside-checkout refusal red/green.
8. `docs/scripts/copilot-run.md` - exit 4, the token refusal and the temp-dir placement.

Conditions (orchestrator): delete/red/restore each of the five guards, with the red runs recorded in this record's run log; no nosec; stays DRAFT; no merge in this wave; no force-push; heavy runs on GO only.
Scope: 8 files + 3 fixture cases, about 300 lines.
Risks: TMPDIR inside the checkout is now refused (new behaviour); the token check is exact-substring only (encoded or split leaks not caught; residual, speculative); validate exit-code split (readers are its own control and tests).

### Lanes for this change

| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (existing linked-worktree snapshot test); main checkout not separately tested |
| Harness | not applicable |
| Driver | not applicable |
| Coordination | will test - without Kyle; with Kyle not covered (producer fixture kyle#3009 pending) |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | not applicable |
| Clone shape | not applicable |
| Run location | not applicable |
| Gate target | not applicable |
| Wave role state | not applicable |
| CI shape identity | not applicable |
| Source permissions | not applicable |
| Home and temporary paths | will test - private HOME; direct TMPDIR; TMPDIR inside checkout refused (symlink TMPDIR not covered) |
| Tool discovery | not applicable |
| CI environment | not applicable |

Reader: controls/copilot-run harness (exit 3/4, fed the real CLI); tests/test_copilot.py (real functions, fake gateway and child); receipt-writer gateway adapter (output byte-identical; controls/counter-model-gateway unchanged).
