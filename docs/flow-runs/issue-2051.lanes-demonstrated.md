# Issue #2051 verification

<!-- lanes-demonstrated run=140b5ce9f265437a8ba13eaf5cc3afd9 plan=7e04d4ab269cd59a572ebed7389673bc4c5028d93f33762d3c3bd6ae41ee97fa -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | The full suite ran in a linked worktree. `tests/test_flow_helpers_install.py::test_checkout_install_with_tracked_modes_checks_ok` exercised a checkout install. |
| Harness | passed | `test_installed_merger_runs_the_coordinated_lifecycle` ran a temporary Claude install. `make codex-skills` and byte comparisons verified both Codex mirrors. No live driver ran. |
| Coordination | passed | `tests/test_gh_pr_merge_coordination.py` exercised admission off and a stub Kyle authority, including SIGTERM and SIGINT. |
| CI provider | passed | `test_main_ci_failure_releases_as_red` and the installed lifecycle test used simulated red and green results without a live provider. |
| Project state | passed | `tests/test_flow_helpers_install.py::test_installed_merger_runs_the_coordinated_lifecycle` covered both coordinator presence and absence. |
| Toolchain version | passed | The host ran the suite with Python 3.11.18 and uv 0.13.15. |
| Clone shape | passed | The worktree used full history. Local CI qualification also passed the declared shallow and filtered checkout cases. |
| Run location | passed | The full gate ran from the repository root. The installed merger ran from a separate temporary worktree in `tests/test_flow_helpers_install.py`. |
| Gate target | passed | The CPP pre-review gate returned `FLOW_FINISH_GATE: ok` on d72ee136. |
| CI shape identity | passed | Local non-root qualification reported GOOD for both clone lanes. The uid 0 image was unexamined. |
| Source permissions | passed | `test_two_generators_use_independent_parsers_and_identical_inputs` passed with 022 and 002 masks. |
| Home and temporary paths | passed | The installed test used a temporary home and the full gate used a direct temporary directory. |
| Tool discovery | passed | `tests/test_gh_pr_merge_coordination.py::invoke` used the host shell and Python with fixture GitHub and lock clients. |
| Reader: flow:auto | not run | Inspected the helper invocation and status handling. No live merge. |
| Reader: flow:merge | not run | Inspected the helper invocation and status handling. No live merge. |
| Reader: tests/test_helper_exit_line.py | passed | The namespace, last-line and trimmed-output tests passed with the shell helper. |
| Reader: stderr tail callers | passed | The installed release-unconfirmed case asserted a single final marker matching process status 75. |

The orchestrator approved an additional generated file in revision 7. The repository attribution tool updated six candidate rows in `controls/antigravity-skill-build/codex-baseline.json` from commit b89f9e10. All 404 historical members were unchanged.
