<!-- lanes-demonstrated run=8cfd410a77b24104aa1150678f9f0a79 plan=b950b849572c0950193d214b796c47a83fff73399a2b0281e0fbd2e5aea96612 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | tests/test_cicd_host.py::test_atomic_persistence_defer_failure_and_repo_no_change (a projects root equal to the main checkout reports `failed`, repository bytes unchanged) and the linked-worktree runs of this branch's finish gate (5972ac7c, 15287 passed under umask 022) |
| Coordination | passed | without Kyle: the full finish gate at 5972ac7c and tests/test_cpp_host_write_defer_coverage.py; with Kyle not covered (coordination issues cooneycw/kyle#3042, cooneycw/skillc#826) |
| Run location | passed | tests/test_cpp_host_write_defer_coverage.py::test_a_relative_target_resolves_against_the_callers_directory (invoked from another directory; a relative target is resolved against it and refused) |
| Home and temporary paths | passed | tests/test_cpp_host_write_defer_coverage.py::test_a_symlinked_temporary_parent_is_one_surface (private temporary HOME spelled through a symlink, both directions) and controls/cpp-host-atomic run with TMPDIR set to a symlink (NEGATIVE_CONTROL_VERDICT: PASS) |
