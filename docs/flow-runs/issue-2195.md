# Flow run record - issue #2195

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=08db71cdb0ac486fa3caec825e9facde -->
## Run 1

- Run-id:            08db71cdb0ac486fa3caec825e9facde
- Run-start:         c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Issue:             #2195
- Base SHA:          c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator revisions 25 and 26 GO-WITH-CONDITIONS
- Recorded at:       2026-12-22T21:17:43Z

### Section B evidence
Created 2026-12-22T17:53:02Z. Current main c76d91ec, only intervening first-parent merge #2177 (#2175), no commits to the relevant tests since filing. Prior #2185 (#2122) covers copilot only. Checked #864 and #2195, no duplicate or superseder. History of test_codex_review_run.py includes 8770aa8f, dc886e7b, dbf590f8. Unpushed siblings: #2170 a23ddadd/be51b31a touch test_flow_finish_gate.py only after line 5678, not this fixture. #2192 7a097d77 covers gate-tmp, no fixes for this issue. No other sibling overlap. No generated context block. Lane file fresh, 38 days.
The #2175 sandbox failure at 1572 is consistent with host Python: injected ProcessLookupError(errno.ESRCH) at Path.stat and Path.open independently propagates through exists() and read_text(). Rerunning without forcing the race cannot prove a fix.

### Section C - the approved plan
1. `tests/test_codex_review_run.py` - extract a single-read assertion, catch only FileNotFoundError and ProcessLookupError, require Z on success, test both disappearances with a monkeypatched read, zombie, live, and permission errors. Verify one read and no existence precheck.
2. `tests/test_codex_auto_sandbox.py` - handle both gone errors in the post-SIGKILL loop, keep timeout and lock reacquisition assertions.
3. `tests/test_ci_shape_cancel.py` - handle both in live(), test injected ESRCH, preserve start-time comparison and live preconditions.
4. `tests/supervise_reap.py` - remove initial exists check in owner_gone. If _proc_fields cannot read, confirm missing PID directory by stat catching only disappearance as gone. Unknown stays protected. Preserve zombie and PID reuse checks.
5. `tests/test_supervise_sweep.py` - inject directory ESRCH, missing and permission denial in owner_gone tests, retain existing unreadable-owner protection.
6. `tests/test_flow_wave_registry.py` - use a single guarded stat per death poll with explicit gone errors only, keep bounded wait and actual absence requirement.
Scope 6 test files, roughly 90-130 lines. Risk of misreading permission denial as death and cleaning up live fixtures. Inject ProcessLookupError and PermissionError for each site. Keep zombie and PID reuse checks byte-for-byte. Record the excluded late-tee timing gap in the PR. No production, control or mirror edits.

### Lanes for this change

| Lane | Plan |
|---|---|
| Checkout | will test linked worktree |
| Harness | not applicable to test-local reads |
| Driver | not applicable to test-local reads |
| Coordination | not applicable |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | will test the host or container's installed versions |
| Clone shape | will test a full clone with all refs |
| Run location | will test invoked from the CPP root |
| Gate target | will test CPP itself |
| Wave role state | will test a fresh role in registry fixtures |
| CI shape identity | will test non-root local, real uid 0 pinned image not covered |
| Source permissions | will test ordinary umask |
| Home and temporary paths | will test ordinary HOME and direct TMPDIR |
| Tool discovery | will test host PATH |
| CI environment | will test CI unset and CI=true |
| Reader: probe and launcher cleanup tests | will test both real probe variants and resumed launcher |
| Reader: cancellation and registry probes | will test live, gone, and recorded identity |
| Reader: supervise owner cleanup | will test unreadable, vanished, zombie and reused owner |
