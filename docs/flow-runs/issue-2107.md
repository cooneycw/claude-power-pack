# Flow run record - issue #2107

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=ae837c6bc14249508fa5d47e937d57c1 -->
## Run 1

- Run-id:            ae837c6bc14249508fa5d47e937d57c1
- Run-start:         2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Issue:             #2107
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          kyle-cli-helper_v4 (orchestrator, owner-directed assignment K1382)
- Recorded at:       2026-12-15T09:34:46Z

### Section B evidence
commits touching tests/test_flow_wave_mailbox.py since 2026-12-15T09:12:52Z: none. Merged PRs referencing #2107: none. Duplicate/superseding issues: none (search hit only closed Nit Stores #1725, #864).

### Section C - the approved plan
1. `tests/test_flow_wave_mailbox.py` - add _stand_in_child(): read the stand-in pid file, then wait (bounded, _wait_for) until /proc/<pid>/cmdline argv0 is the expected program; use it in test_daemon_cycles_never_count_a_process_that_is_not_an_inner_watch; add a committed red case whose stand-in child holds its exec on a go-file released by a 0.3 s timer.

Scope: 1 file, ~40 lines. Risk: the gated child and timer thread must not outlive the test (killpg session + Timer.cancel in finally). Approver conditions: red text + sha for both reds; the new test passes 20/20 in a tight loop on the branch.

Lanes: none - test-only change to one test file; no shipped helper or command behaviour changes
