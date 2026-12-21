# Flow run record - issue #1877

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=c799cb6e95da4838876b844475ee8755 -->
## Run 1

- Run-id:            c799cb6e95da4838876b844475ee8755
- Run-start:         071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Issue:             #1877
- Base SHA:          071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Necessity verdict: Partially addressed
- Approval:          granted
- Approver:          cooneycw (interactive approval of Section C)
- Recorded at:       2026-12-20T16:56:00Z

### Section B evidence
1238b94b (#1976) added optional validation and c8fa44fc (#1978) expanded fix-title recognition. Report changes 3b8116df (#1968) and fc0624e7 (#1962). Workflow changes 071a1331 (#2164), 8770aa8f (#2141), ffc0aae9 (#1885), 7e6eaf24 (#2100), 8b681665 (#2101). Related #1865, #1926, no superseding issue. Kyle #2795 closed, skillc #823 open. Local #2138 overlaps delegated workflows and generated metadata, with different goals. All 13 December fixes sampled lacked complete records. Offline, a canonical issue comment worked for 11, one issue had a conflict and one PR had no closing issue.

### Section C - the approved plan
Adopt the existing validator, keep it report-only, and record the validated answers on both the fix PR and its linked issue.

1. `docs/agents/closing-report-contract.md` - Define the shared capture procedure, fix classification, duplicate prevention and handling of ambiguous or conflicting records.
2. `.claude/commands/flow/auto.md` - Collect the two answers when composing a fix PR and validate its exact text.
3. `.claude/commands/flow/finish.md` - Apply the same capture procedure to standalone PR creation.
4. `.claude/commands/codex/auto.md` - Apply the procedure to delegated Codex runs.
5. `.claude/commands/qwen/auto.md` - Apply it to Qwen runs.
6. `.claude/commands/gemma/auto.md` - Apply it to Gemma runs.
7. `.claude/commands/copilot/auto.md` - Apply it to Copilot runs.
8. `.claude/commands/agy/auto.md` - Apply it to AGY runs.
9. `tests/test_flow_plan_record_provenance.py` - Exercise the capture procedure against the real validator and report reader, including missing, invalid, conflicting and valid cases.
10. `tests/test_closing_report_contract.py` - Check that PR-producing workflows reference the capture procedure at the point of creation.
11. `controls/antigravity-skill-build/codex-baseline.json` - Record measured changes to the generated skill files, preserving historical baseline values.

Scope: Tier 2, approximately 11 files and 150-250 lines.
Risks: Publishing an issue comment is a new action, approved for unambiguous validated fix records. Avoid duplicates and report conflicts. Recognize conventional fix titles and issues labelled as defects. Keep validation optional, preserve UNKNOWN, answer lists and history. Leave #1877 open pending monthly measurement.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree and temporary main checkout |
| Harness | will test - Claude install source and Codex install generated package, no live installs |
| Driver | will test - `/flow:auto` and delegated drivers including Codex, Qwen, Gemma, Copilot and AGY command documents, no live delegation |
| Coordination | will test - without Kyle locally, no live Kyle fleet |
| CI provider | will test - Woodpecker, other providers unchanged |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not, including conflicts |
| Toolchain version | will test - the host or container's installed versions and CI's pinned uv and Python |
| Clone shape | will test - a full clone with all refs, shallow history immaterial |
| Run location | will test - invoked from the CPP root and from another directory (temporary consumer) |
| Gate target | will test - CPP itself and a consumer with its own interpreter and PATH via packaged helper fixture |
| Wave role state | not applicable - no wave state used |
| CI shape identity | will test - non-root local qualification and real uid 0 pinned image via repository CI |
| Source permissions | will test - ordinary umask and umask 000 via existing checks |
| Home and temporary paths | will test - existing private HOME and symlink TMPDIR isolation tests |
| Tool discovery | will test - host PATH and minimal runtime PATH with staged Git and Make via existing checks |
| CI environment | will test - CI unset locally and CI=true in CI |
| Reader: finish validator | tested against real output - capture fixture in test_flow_plan_record_provenance.py |
| Reader: monthly report | tested against real output - same captured lines through the issue-comment reader in test_flow_plan_record_provenance.py |
| Reader: Kyle and skillc | not covered - existing coordination issues, live adoption unverified |

Reader search traced gh pr create and flow-plan-record.py finish in command sources and the issue body/comments in review-yield-report.py. The valid fixture was counted in an offline issue comment and missing fields reported without it.
