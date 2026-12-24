# Issue #2192 verification

<!-- lanes-demonstrated run=3f143dbd37bd4e2d918471be6202dc0b plan=21a2a66fc390ea877f53f97571c14d69998f1471e80303475f01ba88416abfcb -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked issue worktree and temporary repositories in test_pre_review_coordination_linked_worktree_and_shallow_clones. |
| Harness | passed | The source gate helper and all four generated Codex mirrors matched byte for byte. Each SHA256SUMS check passed. Live installs were left alone. |
| Coordination | passed | tests/test_flow_finish_gate.py exercised disabled coordination and stub supervisors. |
| Project state | passed | test_target_budget covered present, missing, unreadable and ambiguous target manifests. |
| Toolchain version | passed | Host Python 3.11 and Bash ran the gate fixtures. |
| Clone shape | passed | Full source clone and linked worktree used for the measurements and targeted tests. |
| Run location | passed | The gate ran at the CPP root and from the temporary targets in test_target_budget. |
| Gate target | passed | test_target_budget exercised CPP, consumers and partial overrides. |
| CI shape identity | passed | Non-root local checks as uid 1000. Root image unexamined. |
| Source permissions | passed | tests/test_gate_tmp.py passed all 81 cases separately under 0022, 0002 and 000 at 6a62c9fc. The baselined timeout-kill case failed intermittently on earlier runs and passed alone. |
| Home and temporary paths | passed | The gate used direct test paths and resolved a symlink TMPDIR to its physical parent in a sourced begin/end check. |
| Tool discovery | passed | Host PATH and test_no_python3_runs_unmanaged_and_says_so_everywhere. |
| CI environment | passed | Local finish-gate and fixture modules ran with CI unset. Three 81-case runs used CI=true. |
| Reader: gate-tmp.sh floor | passed | test_target_budget and test_the_floor_charges_every_live_gate_its_recorded_budget checked live and legacy charges. The mixed-peer control detected a reverted CPP default. |
| Reader: flow-finish-gate.sh | passed | test_overrun_preserves_gate_result checked both exit statuses and both retention choices. |
| Reader: operators and log consumers | passed | test_cleanup_inventory and test_kept_unverified_root_reports_unknown_usage_once checked thresholds and incomplete measurements. |
| Reader: tests/test_gate_fixture_tmp.py and tests/test_flow_finish_gate.py | passed | 12 and 263 tests passed respectively after isolating Python. |

The orchestrator approved folding #2206 into this branch in revision 58. The caller startup marker was visible on 6c693792. The isolated helper ignored it and still received both defaults. The capacity and usage simulations now supply their test data directly. The gate-tmp control passed and all six declared mutations were caught.

The default-budget probe on the CPP target observed 40 GiB and 6,000,000 inodes. With tomllib unavailable it observed the documented unknown-identity notice, 20 GiB and 1,000,000 inodes. Explicit overrides restored the higher reservation. The production helper is unchanged by the probe.

Three private-clone Claude Opus 5.5 reviews used the #2205 helper at 3654cc57. The final pass at fa8c66c1 covered the exact diff after all eight Codex baseline rows were generated. The receipt records the diff-only scope and unverified network.

Both non-root CI-shape qualification lanes passed at fa8c66c1 in 600 seconds after regeneration. The two parity checks failed before regeneration and passed afterward.

## Final gate and isolated reruns

Both local CI-shape clone lanes passed at fa8c66c1 in 600 seconds. Root CI was unexamined locally.

The final gate at d0159228 exited 1 at the test prerequisite with 17,758 passed, 47 skipped and three 120-second timeouts. Cleanup removed 34,396,717,056 bytes. The orchestrator attributed the timeouts to load contention, 3 concurrent suites (this gate and Woodpecker 4487 and 4488). Each timed-out test passed separately under CI=true on the same commit.

- `tests/test_host_update_adapters.py::test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged` passed in 32.80 seconds.
- `tests/test_install_drift.py::test_agy_option_b_tmpdir_inside_managed_package_causes_no_false_drift[0555-tmpdir-managed]` passed in 24.96 seconds.
- `tests/test_install_drift.py::test_agy_option_b_tmpdir_inside_managed_package_causes_no_false_drift[0755-cwd-and-tmpdir-managed]` passed in 22.12 seconds.

Wave revision 65 accepted these single-test passes in lieu of another full gate. Checks after the failing prerequisite did not run in that invocation.
