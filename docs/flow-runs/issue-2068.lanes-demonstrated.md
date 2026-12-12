<!-- lanes-demonstrated run=096e78de31d04fc6b6bad1e936898a62 plan=0518495f8c18e146ae2a9fa329f8d9ed21c353d355fc6338b3dae786a90de862 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `flow-finish-gate.sh` in the linked worktree at `83fb0c83`, umask 022: `FLOW_FINISH_GATE: ok`; `make verify` SUCCESS, its pytest `15430 passed, 12 skipped in 1132.70s` |
| Harness | passed | claude install: the command documents are read from `.claude/commands/agy/`, and the runner they call was driven for real (live calls 3 and 6). codex install: not applicable, because the Codex mirror generator excludes the agy family (`codex-skill-resync` reports current with no agy mirror). Not tested: an actual install into another home |
| CI provider | not run | Woodpecker runs on the pull request, which did not exist when this file was written |
| Toolchain version | passed | The host's installed version: agy 1.5.30, re-measured live on 2026-12-12 (`docs/measurements/agy-run/2026-12-12-live-1.5.30.md`; 6 of the owner's 10 calls). CI's pinned uv and Python only through the PR pipeline |
| Source permissions | passed | The targeted tests, the scoped strict `controls/agy-run` comparison and the finish gate all ran under umask 022 |
| Tool discovery | passed | agy was resolved on `PATH` for the runner's live calls 3 to 6 (`AGY_RUN: answered`, `agy_version: 1.5.30`) |
| CI environment | not run | `CI=true` only through the PR pipeline, not run when this file was written |
| Reader: controls/agy-run case verdicts | passed | `check-negative-controls.py --control controls/agy-run --strict` on base `f34a7b02` and on the candidate: both `PASS`, and all 22 `NEGATIVE_CONTROL_DETAIL` lines identical. The version-mismatch case's input moved from 1.5.30 to 1.5.31, and its verdict stays BAD |
