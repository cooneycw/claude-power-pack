<!-- lanes-demonstrated run=857b746226764fd78d69ee62d7c5248d plan=c96e5ebf245f60dd6f404c05cb9935b9f7092756536f404ed62afcbeca26de11 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `flow-finish-gate.sh` in the linked worktree at `e8fa456c`, umask 022: `FLOW_FINISH_GATE: ok`; `make verify` SUCCESS, its pytest `15360 passed, 12 skipped in 2100.29s`, including the strict negative-controls step over every registered control |
| CI provider | not run | Woodpecker runs on the pull request, which did not exist when this file was written. The PR pipeline's negative-controls step duration, compared with recent main pipelines, is recorded in the PR as an observation. Whether CI's `/dev/shm` qualified is not visible, because the case prints nothing about its route |
| Source permissions | passed | The scoped strict control comparison, the good-refresh timings and the finish gate all ran under umask 022 |
| Home and temporary paths | passed | The tmpfs route on this host: the host-route ENOSPC cases observe an injection inside a `cpp-control-home-*` holder directly under `/dev/shm`, and check that exact holder is gone afterwards. The disk route: forced through the real `run-case.py`, including a HOME under a lookalike-named parent. Both routes keep the case's verdicts (scoped strict comparison: 13 identical detail lines) |
| CI environment | not run | `CI=true` only through the PR pipeline, not run when this file was written |
| Reader: check-negative-controls.py (the control's case verdicts and anchor lines) | passed | `check-negative-controls.py --control controls/antigravity-skill-install-fidelity --strict` on base `b3a4c184` and on the candidate: both `PASS`, exit 0, and all 13 `NEGATIVE_CONTROL_DETAIL` lines identical, exit codes included |
