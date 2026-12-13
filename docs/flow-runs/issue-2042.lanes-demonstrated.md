# Issue 2042 demonstrated lanes

<!-- lanes-demonstrated run=ccb509c6f346422bb4840477f84ad151 plan=736edd4053e3f04c880c36ee533d5efc0a64f03c4f1f4cbd7a5a636df2248d48 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | main checkout / linked worktree - tests/test_cli_inprocess.py::test_real_repository_caches_are_isolated_a_b_a[False] and [True], included in the 35-test focused pass |
| Project state | passed | a repository that has adopted a feature's file or record / one that has not - tests/test_flow_plan_record_wrappers.py::test_approve_plan_writes_the_same_record_the_old_verbs_wrote passed through make flow-provenance-test; the migrated malformed-plan cases assert absent records and writes refused |
| Run location | passed | invoked from the CPP root / from another directory - make test-cli-inprocess from the worktree root and tests/test_cli_inprocess.py::test_real_executable_starts_from_external_cwd for all three actual scripts |

The retained plan-record success witness passed alone through the existing
flow-provenance-test target, with 45 tests deselected. This establishes the
selected witness, and carries no claim about those deselected tests.

Reader outcomes are recorded in docs/measurements/issue-2042-cli-inprocess.md.
Full gates and the reviewer receipt remain pending their scheduled windows.
