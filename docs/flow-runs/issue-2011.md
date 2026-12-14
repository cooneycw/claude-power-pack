# Flow run record - issue #2011

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=aae03eb96ea4463080fae6c5c5221d83 -->
## Run 1

- Run-id:            aae03eb96ea4463080fae6c5c5221d83
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #2011
- Base SHA: 25095073d085bf4826e15e1d8041c2463a5f5f58
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2011
- Recorded at: 2026-12-14T02:16:00+00:00

### Section B evidence
Inspected `scripts/cpp-checkout-freshness.sh` (lines 158-221), `.claude/commands/cpp/update.md` (Steps 2, 3, 10), `controls/cpp-checkout-freshness/` (`run-case.sh`, `control.json`), and `tests/test_cpp_checkout_freshness.py` at `25095073` (`v16.0.0`). `cpp-checkout-freshness.sh` fetches only `+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH` (no tags), and `/cpp:update` Step 3 pulls only `$CURRENT_BRANCH` when `BEHIND > 0`, so a release tag cut on a side branch outside `main` never arrives on a host whose `main` checkout is current.

### Section C - the approved plan
1. `scripts/cpp-checkout-freshness.sh` - fetch release tags non-forcefully (`refs/tags/*:refs/tags/*`) alongside `+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH`, preserving `unknown` exit 4 on read-only checkouts, unreachable remotes, timeouts, and diverged local tags (never clobbering existing tags). Resolve the newest `v[0-9]*` release tag locally and emit `Release tag: <tag> (<short-sha>)` or `Release tag: none` before the final `CPP_CHECKOUT_FRESHNESS:` verdict line while keeping exit codes `0/3/4/2` backwards-compatible.
2. `.claude/commands/cpp/update.md` - surface the `Release tag:` line in Step 2, fetch release tags non-forcefully in Step 3 alongside `git pull origin "$CURRENT_BRANCH"` (and allow tag sync even when `BEHIND=0` if the expected release tag is missing locally), and report the resolved release tag commit in Step 10 while staying within the `#1669` word budget (`14666` words).
3. `controls/cpp-checkout-freshness/run-case.sh` - add side-branch release-tag and diverged-tag scenarios to the negative-control runner.
4. `controls/cpp-checkout-freshness/control.json` - register the new release-tag negative-control case(s) and update declared limits.
5. `controls/census.md` - update row 111 summary for release-tag fetch and non-clobbering tag behavior.
6. `tests/test_cpp_checkout_freshness.py` - add real-git regression and negative-control tests proving side-branch release tags arrive on a current `main` checkout, diverged local tags are refused without clobbering, and pre-fix behavior missed the side-branch tag.
7. `tests/test_cpp_update_self_check.py` - verify `.claude/commands/cpp/update.md` Step 2/Step 3/Step 10 fetch and report release tags cleanly without breaking existing self-check or budget guarantees.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree and real temporary bare/clone fixtures |
| Harness | not applicable - shell helper and command doc only |
| Driver | not applicable - no delegated driver changes |
| Coordination | will test - standalone CPP without Kyle; Kyle release-builder pin read is downstream |
| CI provider | will test - Woodpecker on PR after review and gate; GitHub Actions not applicable |
| Project state | not applicable - no project receipt changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python through CI |
| Clone shape | will test - a full clone with all refs and depth-1 (shallow fixture); depth-1 with filter=tree:0 not covered |
| Run location | will test - invoked from the CPP root and from another directory via `--path` |
| Gate target | will test - CPP itself; a consumer with its own interpreter and PATH not covered |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only `.git` (`chmod a-w` + ref lock) fixture |
| Home and temporary paths | will test - `mktemp -d` and `tmp_path` fixtures with `GIT_*` unset |
| Tool discovery | will test - absent-`timeout` PATH fixture preserved |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/cpp:update` and `/cpp:status` consume `scripts/cpp-checkout-freshness.sh` output, and downstream release builders resolve the fetched `v*` release tag commit locally.

### Post-review addendum
- Line 15 (`Base SHA`) carried a mistyped tail; the actual `origin/main` / `Run-start` commit recorded on line 13 is `2509507392cab32c720ee938dd0d77bc5d5c0240`. Original Run 1 lines above are retained untouched (append-only record).
- Negative-control case file `controls/cpp-checkout-freshness/cases/bad-diverged-tag/scenario` was added alongside the planned `controls/cpp-checkout-freshness/control.json` and `controls/cpp-checkout-freshness/run-case.sh` changes.
