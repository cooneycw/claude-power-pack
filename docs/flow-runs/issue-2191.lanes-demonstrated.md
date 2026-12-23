# Issue #2191 verification

<!-- lanes-demonstrated run=39343b0a7ab343ac8d631733de02dc62 plan=a8dc49feba272d827df28b566b7bc06a40c4d5e270f5d592ade71fd6fab71096 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked issue worktree and temporary repositories in test_pre_review_coordination_linked_worktree_and_shallow_clones. |
| Coordination | passed | test_coordination_off_is_byte_exact_prechange_behavior and test_coordination_writers_outliving_the_parent_cannot_recreate_its_files exercised disabled coordination and a stub supervisor. |
| CI provider | passed | Local pytest exercised the new tests included in Woodpecker's normal suite. Hosted result pending. |
| Toolchain version | passed | Host Python 3.11.18 and uv 0.13.15. |
| Clone shape | passed | git rev-parse --is-shallow-repository returned false. |
| Run location | passed | Both modules ran from the CPP worktree root. |
| Gate target | passed | The CPP gate tests and seven tests in tests/test_cpp_runner_runtime.py passed, including the consumer runtime cases. |
| CI shape identity | passed | Local tests ran as uid 1000. The root image was outside this check. |
| Source permissions | passed | Under 0002 on 545c074c, test_flow_finish_gate.py had 10 failures and test_gate_tmp.py had 15. The new child runs also failed before the fix under outer 0022. Afterward all 263 and 61 tests passed under both 0002 and 0022. Ten focused tests also passed under 000. |
| Home and temporary paths | passed | Both modules used the host HOME and direct temporary paths. |
| Tool discovery | passed | Host PATH supplied Git and Bash for both modules. |
| CI environment | passed | Both modules passed with CI unset. Ten focused cases including both subprocess tests passed again with CI=true. |
| Reader: gate-tmp.sh | passed | test_a_gate_removes_its_root_whatever_the_verdict admitted private parents and test_a_parent_others_can_write_needs_the_sticky_bit still rejected 0775. |
| Reader: lane-file.py | passed | python3 scripts/lane-file.py age reported fresh on the updated lane file. The plan includes umask 0002. |

Review method was native Claude review via the #2205 helper at 3654cc57 on a private clone at 684f4d97 (#2211 workaround). Claude reviewed the captured diff. The receipt discloses the missing shell HEAD probe and unverified network posture.

The fixture sweep found explicit permissions in tests/gate_fixture_tmp.py and the control scripts. The shared parent in tests/test_gate_tmp.py is deliberately chmodded, and the control directory in tests/test_gate_fixture_tmp.py is a working directory. Neither inherits an unsafe gate parent. The targeted results above exclude the final suite, which runs with umask 0002 set inside the test slot.
