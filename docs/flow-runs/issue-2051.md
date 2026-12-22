# Flow run record - issue #2051

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=140b5ce9f265437a8ba13eaf5cc3afd9 -->
## Run 1

- Run-id:            140b5ce9f265437a8ba13eaf5cc3afd9
- Run-start:         d5a2829681466db59f3367168edad74499ecbdd5
- Issue:             #2051
- Base SHA:          d5a2829681466db59f3367168edad74499ecbdd5
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator, revision 3 GO-WITH-CONDITIONS
- Recorded at:       2026-12-22T11:38:18Z

### Section B evidence
Still needed. Since 2026-12-12T05:40:02Z, 8182d563 / PR #2053 fixed installation (#2021). At d5a28296 the unconditional shell trap at line 375 still runs before coordination.py lines 337-340 can return 75. No superseding issues or sibling commits. #2133 concerns host-dependent controls only.

### Section C - the approved plan
1. `scripts/gh-pr-merge.sh` - suppress the exit trap only in the supervised child, preserving standalone and pre-exec errors.
2. `scripts/gh-pr-merge-coordination.py` - emit the shared marker once from run after cleanup or handled failures, matching process status. Keep call callbacks silent.
3. `tests/fixtures/gh-pr-merge-coordination/fake-lock.py` - simulate unconfirmed release after successful merge and CI.
4. `tests/test_flow_helpers_install.py` - extend the existing installed lifecycle test to prove merge, green CI, warning, status 75 and exactly one final GH_PR_MERGE_EXIT=75. Check success and missing coordinator too.
5. `tests/test_gh_pr_merge_coordination.py` - check marker parity on child failure and early coordination waits.
6. `docs/scripts/gh-pr-merge-coordination.md` - document final ownership, warning order and wait semantics.
Scope 6 files, roughly 65 lines. Risk of duplicate callback markers or losing standalone status. Avoid filtering output, test exact count and last line. No command edits.

### Lanes for this change

| Lane | Plan |
|---|---|
| Checkout | Will test linked worktree and checkout install |
| Harness | Will test Claude install (temporary) and Codex install (mirror build only) |
| Driver | not covered live. Static flow:auto and flow:merge review only, live drivers not covered |
| Coordination | Will test without Kyle and with Kyle (stub), no live authority |
| CI provider | Will test none recorded and simulated green and red checks, live providers not covered |
| Project state | Will test a repository that has adopted a feature's file or record with coordinator present and absent |
| Toolchain version | Will test the host or container's installed versions of Python and uv |
| Clone shape | Will test a full clone with all refs only |
| Run location | Will test invoked from the CPP root and from another directory |
| Gate target | Will test CPP itself only |
| Wave role state | Not applicable |
| CI shape identity | Will test non-root host only |
| Source permissions | Will test ordinary umask |
| Home and temporary paths | Will test temporary HOME and direct TMPDIR |
| Tool discovery | Will test host PATH with fake GH and lock |
| CI environment | not covered separately. Host only, CI matrix not covered |
| Reader: flow:auto | Invokes helper and uses status, no literal marker parser. Review only |
| Reader: flow:merge | Invokes helper and uses status, no literal marker parser. Review only |
| Reader: tests/test_helper_exit_line.py | Run namespace and trimmed-output checks with real shell |
| Reader: stderr tail callers | Exercise actual installed helper with controlled dependencies |

Tracked literal search found no other production parser. docs/agents/evidence-deleting-idioms.md illustrates the marker. Control anchors are historical emitters.

Conditions from revision 3: exactly one final stderr marker matching status on success, unconfirmed release, child failure, early wait, standalone and pre-exec errors, unexpected exception and SIGINT/SIGTERM. Only an explicit child flag suppresses the trap. Regenerate mirrors and use the wave test slot.
