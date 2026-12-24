# Issue #2209 verification

<!-- lanes-demonstrated run=6af7228d45bc46ca8338c862b06eaade plan=9266bec77e9544d9ce63a39418452b9bd6294ed38682a56d882c9a786646fd0d -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Ran tests/test_gh_pr_merge_coordination.py from a linked checkout. test_fixture_run_scrubs_inherited_coordinator_env exercised both fixture layouts. |
| Harness | passed | make codex-skills-check and direct comparisons verified the source, flow-auto and flow-merge helpers and their SHA256SUMS entries. Live installs were left alone. |
| Coordination | passed | test_admission_off_keeps_legacy_merge_and_never_calls_lock and test_coordinated_merge_with_long_tmpdir exercised legacy and fake lock paths. |
| CI provider | passed | The fixture simulated CI success and failure. test_main_ci_failure_releases_as_red covered both red and cancelled. |
| Project state | passed | test_unlisted_neighbor_repository_keeps_its_legacy_path and the admitted fixture tested both states. |
| Toolchain version | passed | Linux Python 3.11 ran test_generated_socket_path_budget at 84/85 and simulated Darwin at 80/81. No native macOS run. |
| Clone shape | passed | git rev-parse --is-shallow-repository returned false. |
| Run location | passed | pytest ran from the CPP root and invoke ran the shell from a fixture checkout. |
| Gate target | passed | The real CPP shell ran with a fixture PATH, fake GH and lock in admitted and neighbor repository fixtures. |
| CI shape identity | not run | Non-root Linux uid 1000 locally; full CI shape demonstrated by the PR pipeline, recorded in the PR body. |
| Source permissions | passed | The full coordination test module passed under umasks 022, 002 and 000. |
| Home and temporary paths | passed | test_private_socket_order_and_cleanup exercised a relative symlink, an overlong directory and a missing first fallback. test_coordinated_merge_with_long_tmpdir verified a writable 120-byte directory. |
| Tool discovery | passed | Control cases and test_control_pins_python3_to_sys_executable_over_decoy_on_path exercised host Python and stubs. |
| CI environment | passed | The coordination module ran with CI unset under 002 and CI=true under 022 and 000. |
| Reader: shell before and finish | passed | invoke checked a single final GH_PR_MERGE_EXIT line. Both callbacks ran on the 120-byte case. |
| Reader: fake lock and control | passed | assert_barrier_order checked acquisition through release. The strict coordination control detected both bad cases. Local setup failures made no lock or merge call. |
| Reader: operator | passed | test_local_socket_refusal_precedes_lease checked distinct directory and bind diagnostics. Authority failure retained exit 75 without either diagnostic. |
