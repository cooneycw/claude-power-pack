# Flow run record - issue #2200

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=3e653a24a0ec42c28e5e0b06264083fc -->
## Run 1

- Run-id:            3e653a24a0ec42c28e5e0b06264083fc
- Run-start:         c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Issue:             #2200
- Base SHA:          c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, rev 28 GATE: GO-WITH-CONDITIONS #2200)
- Recorded at:       2026-12-23T00:57:00Z

### Section B evidence
- Commits since 2026-12-22T23:39:11Z: none touching `tests/test_gh_pr_merge_coordination.py` or `tests/fixtures/gh-pr-merge-coordination/fake-lock.py` (latest touching commits pre-date filing: `06bc70a9` / #2193 and `ee64cd5e` / #2022).
- Merged PRs since 2026-12-22T23:39:11Z: none (earlier 2026-12-22 merged PRs inspected: #2177, #2181, #2182, #2183, #2184, #2185, #2186, #2187, #2193).
- Duplicate / superseding issues: none (inspected #2021 closed, #2051 closed, #1957 Nit Store open).
- Sibling worktrees: none with unpushed commits touching either path.

### Section C - the approved plan
1. `tests/test_gh_pr_merge_coordination.py` - Replace the fixed `sleep 0.3` in `invoke(..., slow_merge=True)` with explicit event-driven wait modes (`merge_wait="heartbeats"` for `test_renewal_continues_during_the_blocking_remote_command` waiting for >= 2 `event heartbeat-during-merge` entries, and `merge_wait="signal"` for `test_renewal_loss_stops_inflight_work_and_never_records_a_guess` and `test_interrupt_stops_the_child_before_releasing_the_lease` blocking until signaled), bounded by a configurable upper timeout (default 10 s), with prompt SIGTERM/SIGINT exit and `.active` cleanup; assert elapsed < 5 s on the interrupt test; add regression (a) passing with `MERGE_LOCK_RENEW_DELAY_SECONDS=0.2` and regression (b) showing red-to-green against a no-renewal coordinator mutant failing within its short bound (< 3 s).
2. `tests/fixtures/gh-pr-merge-coordination/fake-lock.py` - Add optional `MERGE_LOCK_RENEW_DELAY_SECONDS` sleep (default `"0"`) in the `renew` branch, mirroring `MERGE_LOCK_CI_DELAY_SECONDS`, keeping `controls/gh-pr-merge-coordination` unchanged and green.

Scope: 2 files, ~90 lines changed/added.
Risks: Prompt signal handling in the stubbed `gh` wait loop so SIGTERM/SIGINT exits well under the coordinator's 15 s SIGKILL fallback and removes `.active`; keeping `test_interrupt_stops_the_child_before_releasing_the_lease` free of a fast-exit race by using `merge_wait="signal"` rather than exiting after 2 heartbeats.

### Lanes for this change
| Lane | Disposition | Values / Reason |
|---|---|---|
| Checkout | will test | linked worktree |
| Harness | not applicable | Test-only change; not packaged or mirrored into Claude/Codex skills |
| Driver | not applicable | Does not touch driver commands or parity scripts |
| Coordination | will test | without Kyle / with Kyle |
| CI provider | not applicable | Does not modify CI provider polling or provider records |
| Project state | not applicable | Does not change adoption/absence detection |
| Toolchain version | will test | CI's pinned uv and Python / the host or container's installed versions |
| Clone shape | not applicable | Does not invoke git clone/shallow/partial history paths |
| Run location | not applicable | Test harness uses `merge.ROOT` / `tmp_path` independent of caller cwd |
| Gate target | not applicable | Does not modify gate-target runner or consumer Python discovery |
| Wave role state | not applicable | Does not touch wave registry or role lifecycle |
| CI shape identity | not applicable | Does not touch `ci-shape-check` or root/non-root build identity |
| Source permissions | not applicable | No tracked build/mirror inputs or permission-sensitive outputs |
| Home and temporary paths | will test | direct TMPDIR |
| Tool discovery | will test | host PATH |
| CI environment | will test | CI unset / CI=true |

### Readers
- Reader: `tests/test_gh_pr_merge_coordination.py` - consumes stubbed `gh` exit status, `calls.log` `event heartbeat-during-merge` lines, and `.active` marker across all 3 `slow_merge` callers plus the new slow-renewal and no-renewal mutant regressions.
- Reader: `tests/fixtures/gh-pr-merge-coordination/fake-lock.py` - honors optional `MERGE_LOCK_RENEW_DELAY_SECONDS` (default `"0"`), preserving backward compatibility for all existing tests and `controls/gh-pr-merge-coordination`.
- Reader: `scripts/gh-pr-merge-coordination.py` - receives prompt SIGTERM/SIGINT child exit and nonzero timeout exit from stubbed `gh pr merge`.
