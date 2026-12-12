<!-- lanes-demonstrated run=f984ce0c16364d509ceff65a81119020 plan=d8a8fae7c2022723968a811a7dd64f40d07b6d3859c1ba024b7a84ea75f1fc12 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `flow-finish-gate.sh` in the linked worktree at `8f7883da` (`855d6005` plus main), umask 022: `FLOW_FINISH_GATE: ok`; `make verify` SUCCESS, its pytest `15320 passed, 12 skipped in 1022.84s` |
| CI provider | not run | Woodpecker runs on the pull request, which did not exist when this file was written; its result is reported in the PR conversation before merge. By design CI's 64 MB `/dev/shm` takes the `tmp_path` route |
| CI shape identity | not run | No local or pinned-image `ci-shape` receipt was taken for the enrolled modules in this run; unverified |
| Source permissions | passed | Every gate and measurement run under umask 022. The review's umask-000 case was demonstrated by hand: under umask 000, `test_real_adapters_and_claude_checker` on its private clone fails (adapter exit 1, the original verdict) and on the shared template passes (a wrong green), which is why it keeps its private clone (`32341d58`) |
| Home and temporary paths | passed | The tmpfs route on this host: the matched measurement recorded a tmpfs peak of 27.2 MB under `-n 4` and 17.3 MB serial, 0 holders left, and the finish gate left 0. The fallback route: the committed synthetic-mount cases in `tests/test_install_home_and_shared_source.py` cover both verdicts |
| CI environment | not run | `CI=true` only through the PR pipeline, not run when this file was written |
| Reader: make test / Woodpecker validate (pytest verdicts) | passed | Local half only: the finish gate's `make test` consumed the real candidate output with the changed fixtures. The Woodpecker half is the CI provider row above. The focused `make test-host-update-adapters`, `make test-antigravity-skills` and the `ci-shape` completion reader were not exercised separately |
