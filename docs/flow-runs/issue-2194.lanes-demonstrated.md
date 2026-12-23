# Issue #2194 verification

<!-- lanes-demonstrated run=06a4779c9c5f4a558930b98c24e3596a plan=8267866a8d1964f7527b262f1cf4263ca365d78d306150210a300dec5fe25109 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | tests/test_codex_review_run.py exercised temporary repositories and test_a_linked_worktree_is_reviewed. |
| Harness | passed | The reviewed source matched the generated flow-auto helper byte for byte. Local package checks passed. No live install was changed. |
| Project state | passed | All 24 cases in tests/test_ci_shape_review_entry.py passed, covering qualification and consumer paths. |
| Toolchain version | passed | Host uv 0.13.15 and Python 3.11.18 ran the targeted tests. |
| Clone shape | passed | The issue worktree uses a full clone. test_a_real_shallow_clone_with_no_reachable_ancestor_is_unavailable checked shallow history. |
| Run location | passed | Pytest ran from the CPP root and invoked the runner from temporary repositories. |
| Gate target | passed | test_public_entry_qualification_before_review and the runner fixtures exercised CPP and consumer entry points. |
| CI shape identity | passed | Local non-root test run as uid 1000. The root image was not examined. |
| Source permissions | passed | Tests ran under 0022, including test_review_refuses_unreadable_source_auth. An existing 0002 checkout preserved 0775 in generated helpers (#2213), so attribution used a fresh 0022 clone. |
| Home and temporary paths | passed | Private test homes and direct temporary paths in test_login_before_qualification. |
| Tool discovery | passed | Host PATH for the build and fixture Codex on the runner test PATH. |
| CI environment | passed | 154 tests passed and three skipped locally. All six new cases also passed with CI=true. |
| Reader: normal review callers | passed | Unset, missing-directory and empty-file cases failed before the change. Each now returns 3 and the expected diagnostic without qualification. |
| Reader: alternate reviewer | passed | test_login_before_qualification verified one qualification call without a login and no reviewer launch. |
| Reader: extracted review stages | passed | test_every_stage_is_a_function_the_tests_can_read and the scope and network fixtures exercised the shared check. |
| Reader: bundle and attribution | passed | The generator at a42d4fdb attributed only the flow-auto review helper and its checksum. A clean 0022 rebuild at e3d3961a reported zero remaining changes. |

Claude Opus 5.5 reviewed the captured diff at e3d3961a in a private clone using the #2205 helper archived from 3654cc57. No findings. The review lacked a shell HEAD probe and verified network measurement. The receipt records this limitation.

With CODEX_HOME unset, the actual --qualify-only run at e3d3961a passed both shallow clone lanes in 582 seconds.
