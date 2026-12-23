<!-- flow-run n=1 id=7b0ec4d1d3804be48f4e7fd2925f82b4 -->
## Run 1 - issue #2133 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2133
- Read at:      2026-12-23T11:25:57Z
- updatedAt:    2026-12-22T13:42:52Z   (context only - moves on comments and labels)
- Body digest:  85a06e9521eecb68b23b3e93734112d65ac9c0dd6bf66560ba9d73fff637b70b   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3289 of 3289 (cap 16384)

### Body as read
## Summary

The `controls/gh-pr-merge-coordination` negative control's GOOD case, `good-held`, reports BAD on a host with a configured kyle-lock client. On such a host `make negative-controls` reads that control as **BLIND**, so `make verify`, and every finish gate run there, fails. The same tree reads GOOD on a pre-CI host without that client. The control's verdict depends on host state it does not declare. That is the defect: a control that fails by host here can just as easily pass by host somewhere else.

## Observed

- Control: `controls/gh-pr-merge-coordination` (gate `scripts/gh-pr-merge-coordination.py`), case `good-held`.
- Expected GOOD (`MERGE_COORDINATION_CONTROL: merged`, exit 0). Observed BAD (`MERGE_COORDINATION_CONTROL: refused before merge`, exit 1).
- `check-negative-controls.py --strict --allow-unavailable --control controls/gh-pr-merge-coordination` then prints `NEGATIVE_CONTROL_VERDICT: BLIND` ("the gate did not discriminate: it flagged a known-good input"). Every other registered control passed in the same run.
- Reproduced:
  - on `origin/main` at 49eb9f22 (detached worktree), and on #2111's branch, which does not touch the coordinator or its control;
  - under `env -i` with only `HOME`, `PATH` and `TMPDIR` set, so no exported environment variable explains it;
  - by running the case directly: `python3 controls/gh-pr-merge-coordination/run_case.py scripts/gh-pr-merge-coordination.py controls/gh-pr-merge-coordination/cases/good-held` prints `refused before merge` and exits 1.
- GOOD on a different pre-CI host: the #2111 finish gate at c4447d04 recorded `case good-held: expected=GOOD observed=GOOD (exit 0)` and `negative-controls` passed.

## What the case does

`run_case.py` copies the real `gh-pr-merge.sh`, `coordination-admission.sh` and the coordinator into a temporary driver tree. It runs them with the `tests/gh_pr_merge_fixture` stubs (fake `gh`) and `fake_lock` (fake kyle-lock, `CPP_KYLE_LOCK_BIN`), with `CPP_KYLE_COORDINATION_ADMISSION=1`. For `good-held`, `gh-pr-merge.sh` exits 75 before any `gh pr merge`, which the runner reads as a pre-merge refusal.

## Suspect (not yet proven)

Something reachable through `HOME` or `PATH`, not the environment, reaches past the fake lock. The leading candidate is the host's own kyle-lock client configuration or service: a real `kyle-lock` on `PATH`, or client config or state under `HOME`. On such a host the real coordinator's CI read gets HTTP 403 (cooneycw/kyle#3159, https://github.com/cooneycw/kyle/issues/3159) and the merge exits 75 ("authority or merge outcome unconfirmed"), the same exit this case observes. The fixture should make the control independent of both.

## Done when

- The control's cases run with `HOME` and the relevant `PATH` entries pinned to the fixture, so no host kyle-lock client, config or state can reach the coordinator. Alternatively, the control declares the dependency and reads `unavailable` instead of BAD.
- A committed case or test shows `good-held` reading GOOD with a decoy kyle-lock client (a `kyle-lock` on the host `PATH` that answers 403, plus config under `HOME`). It must fail on the current fixture.

Found while running the finish-gate prerequisite sweep for #2111 (orchestrator kyle-cli-helper_v4 asked for it as its own issue).


<!-- end of body -->
