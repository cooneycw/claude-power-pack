<!-- flow-run n=1 id=9a37bfe5b90b4a978e2b1981b376f3ad -->
## Run 1 - issue #2204 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2204
- Read at:      2026-12-23T08:14:25Z
- updatedAt:    2026-12-23T04:46:10Z   (context only - moves on comments and labels)
- Body digest:  5dd6f29c3fc29abc62a2173afeb0623b231fa74cdecaa324afe688c98282672c   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1478 of 1478 (cap 16384)

### Body as read
## Problem

`tests/test_antigravity_command_skills.py::test_flow_deploy_verify_runs_smoke_in_consumer_cwd_isolates_imports_and_checks_verdicts` (from #2109) asserts that its green path records `verify:proceed`. Deploy verification compares post-deploy smoke latency with the pre-deploy baseline, and the default `on_latency_regression: review` (`lib/cicd/config.py:218-219`) turns a slower post-deploy smoke run into `verify:review`. On a loaded runner the second smoke run can be slower than the baseline by chance, and the test then fails even though nothing regressed.

## Observed

Woodpecker pipeline 4454 (PR #2201, agent 93, 2026-12-23):

```
assert 'verify:proceed' in '2026-12-23T04:16:17+00:00 | deploy | 795ccb1 | main | 0 | verify:review\n'
```

The other 17,426 tests passed. The same tree passed this test in pipeline 4452, and PR #2201 does not touch `lib/cicd` or this test.

## Fix

In the green-path fixture, set `on_latency_regression: ignore` (or a latency tolerance large enough to absorb load) in the consumer's `cicd.yml`, so the test checks smoke cwd, decoy isolation and verdict plumbing without depending on timing. Add a separate deterministic test for the latency-regression to `review` mapping, using an injected latency rather than wall-clock timing.

## Acceptance

- The green path passes with an artificial post-deploy delay injected.
- A dedicated test still proves that a latency regression produces `verify:review` under the default policy.


<!-- end of body -->
