# Flow run record - issue #2071

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=2d4ade02b1614835983d958996654289 -->
## Run 1

- Run-id:            2d4ade02b1614835983d958996654289
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue: #2071
- Base SHA: da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Necessity verdict: Still needed
- Approval: granted
- Approver: cicd orchestrator, outbox-worker-03-codex revision 3, GO-WITH-CONDITIONS
- Recorded at: 2026-12-12T23:40:43.807484+00:00

### Section B evidence
No commits or merged PRs since filing touch the adapter, tests or control. Inspected #2069 / 3a29a9fa, #2058 / 841b6388 and #2070 / da6a0ccb. No duplicate or superseding CPP issue, and no sibling unpushed commits touching these paths.

### Section C - the approved plan
1. `lib/agy_run.py` - inject AGY_CLI_DISABLE_AUTO_UPDATE=true unconditionally into the filtered child environment shared by version and model calls.
2. `tests/test_agy_run.py` - test missing, false and true caller values through both actual fake child invocations, running missing and false cases before the fix. Preserve the exact credential-filter assertion with the injected key accounted separately.
3. `controls/agy-run/fake-agy.py.tmpl` - capture the version probe environment separately from the existing model environment record, as required by approval condition 2.
Scope: three files, about 40 lines. The template is the shared fake used by the approved test plan. Risk: a future second subprocess environment path must be caught by separate captures. Existing controls run against base and candidate. Heavy gate requires separate GO and Claude review is arranged by orchestrator. No live AGY calls.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree and fixture main checkout |
| Harness | not covered - live harness installs; shared runner exercised through fake executable |
| Driver | will test - flow:auto implementation and runner tests; delegated drivers not covered |
| Coordination | will test - without Kyle; with Kyle not covered |
| CI provider | will test - Woodpecker after authorized gate and PR; GitHub Actions not applicable |
| Project state | not applicable - no adoption record changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python through CI |
| Clone shape | will test - a full clone with all refs; depth-1 and depth-1 with filter=tree:0 not covered |
| Run location | will test - invoked from the CPP root and from another directory through existing CLI tests |
| Gate target | will test - CPP itself; a consumer with its own interpreter and PATH not covered |
| Wave role state | not applicable - no registry changes |
| CI shape identity | not covered - no new shape runs for environment setting |
| Source permissions | not covered - ordinary fixture modes only |
| Home and temporary paths | will test - filtered HOME and fixture-owned temporary paths |
| Tool discovery | will test - fake executable on staged PATH |
| CI environment | not covered - no CI=true assertion distinction changed |

Reader: AGY version and model subprocesses read the actual generated child environment. Separate fixture executable records exercise both through agy_run.run.
