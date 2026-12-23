# Flow run record - issue #2133

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=7b0ec4d1d3804be48f4e7fd2925f82b4 -->
## Run 1

- Run-id:            7b0ec4d1d3804be48f4e7fd2925f82b4
- Run-start:         545c074c83adfdd417b835bc8f5c5b2eebaba5f8
- Issue:             #2133
- Base SHA:          545c074c83adfdd417b835bc8f5c5b2eebaba5f8
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          wave orchestrator (claude-complete, authority-model orchestrator-only), GATE: GO-WITH-CONDITIONS #2133, mailbox outbox-worker-04.md rev 2, 2026-12-23T06:34:40-05:00
- Recorded at:       2026-12-23T11:36:00Z

### Section B evidence
Commits since 2026-12-16T22:58:45Z touching relevant paths: 06bc70a9 (PR #2193, Closes #2051), bd2acab2 (PR #2203, Closes #2200); none touching `controls/gh-pr-merge-coordination/run_case.py` or `tests/gh_pr_merge_fixture.py`.
Merged PRs inspected since 2026-12-16: #2207, #2203, #2201, #2193, #2187, #2186, #2185, #2184, #2183, #2182, #2181, #2180, #2179, #2135, #2134.
Duplicate/superseding issues inspected: #2051 (closed via #2193; deferred comment in `tests/test_helper_exit_line.py` attached to #2133), #2111 (closed via #2134), #1828, #1807, #1718, #1678, #1964, #2030.
Sibling worktrees inspected: all 9 host worktrees via `git worktree list --porcelain` (zero unpushed commits touching relevant paths).
Production long-TMPDIR coordinator follow-up filed separately by orchestrator as #2209.

### Section C - the approved plan
1. `controls/gh-pr-merge-coordination/run_case.py` - Pin `HOME` and `XDG_CONFIG_HOME` to private 0700 fixture dirs under `work`, set `PYTHONNOUSERSITE=1`, prepend one dir holding only a `python3` symlink to `sys.executable` while leaving the rest of `PATH` unchanged, keep short caller `TMPDIR` unchanged while using a private 0700 short dir cleaned up in `finally` when `TMPDIR` exceeds the `AF_UNIX` socket limit (reporting exit 3 `unavailable` if no writable short dir exists, never BAD), and require `bad-*` cases to have recorded a `fake-lock.py` call before reporting `refused before merge` (otherwise exit 3 `unavailable`).
2. `controls/gh-pr-merge-coordination/control.json` - Update `limits` text concisely to record the `HOME`/`XDG_CONFIG_HOME`/`PYTHONNOUSERSITE`/`TMPDIR` isolation, `sys.executable` `python3` pinning, and the `unavailable` exit when no `AF_UNIX`-safe temp dir is writable or when a `bad-*` coordinator fails before consulting the authority.
3. `tests/gh_pr_merge_fixture.py` - Pop inherited `CPP_KYLE_MERGE_RENEW_SECONDS`, `CPP_KYLE_MERGE_CI_POLL_SECONDS`, `CPP_KYLE_MERGE_CI_WAIT_SECONDS`, and `CPP_GH_MERGE_CHILD` in `_run()` before applying `extra_env`.
4. `tests/test_gh_pr_merge_coordination.py` - Add regression tests for (a) long `TMPDIR` (>= 85 bytes, red on 545c074c, green after), (b) noisy `$HOME` `usercustomize.py` (red on 545c074c, green after), (c) defensive guard with decoy `kyle-lock` (HTTP 403 / exit 75) on `PATH` plus decoy `HOME` kyle/admission config (explicitly labelled as a defensive guard that passes today), (d) coordinator exiting 75 before consulting `fake-lock.py` on `bad-unavailable` returns exit 3 `unavailable` instead of BAD, (e) short caller `TMPDIR` preserved unchanged and unwritable short fallback returning exit 3 `unavailable`, and (f) `_run()` ignoring ambient `CPP_KYLE_MERGE_*`/`CPP_GH_MERGE_CHILD`.
5. `tests/test_helper_exit_line.py` - Update the stale pre-#2051 comment above `INTERNAL_HELPERS` (lines 109-119) to reflect that `gh-pr-merge-coordination.py` owns the final `GH_PR_MERGE_EXIT=` line after lease release when exec'd by `gh-pr-merge.sh` (#2051); comment only, no behaviour change.

Scope: 5 files, ~140 lines.
Risks:
- `TMPDIR` fallback must never escape a short caller `TMPDIR` (preserving `gate-tmp.sh` containment) and must always clean up its private 0700 short dir in `finally`, returning exit 3 `unavailable` if no writable short dir exists.
- `run_case.py` must keep `good-held` failing as BLIND (exit 1 `refused before merge`) if a real coordinator refuses a good lease, while rejecting pre-authority crashes on `bad-*` cases as exit 3 `unavailable`.
- `scripts/gh-pr-merge-coordination.py` remains untouched (production long-TMPDIR fix tracked in #2209).

LANE_FILE_AGE: fresh - last reviewed 39 days ago (threshold 60)

### Lanes for this change
| Lane | Disposition | Values / Basis |
|---|---|---|
| Checkout | will test | linked worktree and main checkout via `make test-gh-pr-merge` |
| Harness | not applicable | no bundled scripts/commands/skills touched |
| Driver | not applicable | no driver surface changed |
| Coordination | will test | with Kyle (stubbed `fake-lock.py`) and without Kyle (`test_admission_off_*`) |
| CI provider | not applicable | synthetic `.claude/cicd.yml` unchanged |
| Project state | not applicable | synthetic fixture only |
| Toolchain version | not covered | local Python 3.11.18 + uv; CI image runs in Woodpecker |
| Clone shape | not applicable | synthetic `.git` worktree fixture |
| Run location | will test | invoked from the CPP root and from another directory |
| Gate target | not applicable | CPP control/fixture only |
| Wave role state | not applicable | no wave registry/mailbox code touched |
| CI shape identity | not covered | local non-root host run; uid 0 image in Woodpecker |
| Source permissions | not applicable | no tracked script permissions changed |
| Home and temporary paths | will test | ordinary HOME, private HOME (plus noisy `usercustomize.py` + decoy kyle/admission config), direct TMPDIR (short and long >= 85 bytes), symlink TMPDIR, and unwritable fallback |
| Tool discovery | will test | host PATH (with decoy `kyle-lock` HTTP 403 / exit 75 and prepended `sys.executable` `python3` link); minimal runtime PATH with staged Git and Make not tested here |
| CI environment | not applicable | no `CI=true`-branched behavior changed |

Readers:
- Reader: `scripts/check-negative-controls.py` - runs `controls/gh-pr-merge-coordination/run_case.py` per `control.json` and checks `good_signal`, `detect_signal`, `unavailable_signal`, and `good_exit`.
- Reader: `tests/test_gh_pr_merge_coordination.py` - imports `fake_lock` from `tests/gh_pr_merge_fixture.py` and invokes `run_case.py`.
- Reader: `tests/test_gh_pr_merge.py` - imports `_run` and helpers from `tests/gh_pr_merge_fixture.py`.
- Reader: `controls/gh-pr-merge-coordination/control.json` - read by `scripts/check-negative-controls.py` and `tests/test_negative_controls.py`.
