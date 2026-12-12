<!-- lanes-demonstrated run=3959652b4e354934bbcfe6445b89ac8c plan=e29d5d21a6a94fed0b44fd85a1b799e5d3255e0fc1e3b3fc4be7dad3fadb8bab -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `flow-finish-gate.sh` in the linked worktree at `b455d18b` (umask 022): `FLOW_FINISH_GATE: ok`; `make verify` SUCCESS, its `make test` step `15172 passed, 12 skipped in 1471.62s`, including the strict negative-controls step; `make mutation-probe` separately at `b455d18b`: 10 caught, 10 accepted uncovered, 3 of 162 manifests. Two earlier gate runs on this branch gave no verdict: one hit the 1800 s verify budget at pytest 98% with no failures, and one failed with `No space left on device` when the shared host disk filled |
| CI provider | not run | Woodpecker runs on the pull request, which did not exist when this file was written. The PR's `validate` and `negative-controls` results are reported in the PR conversation before merge |
| Reader: make test / Woodpecker validate (pytest verdicts) | passed | Local half only: the finish gate's `make test` consumed the real candidate output with the six renamed node ids, and its failed-id reader (`FAILED_IDS`) was exercised on real output by the ENOSPC-voided run on this branch. The Woodpecker `validate` half is the CI provider row above, not run at write time |
