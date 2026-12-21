# Lanes demonstrated - issue #2165

<!-- lanes-demonstrated run=97148980d9094992a3a062e785811af2 plan=6a4b71bc124f6c3368af1c3dd6c23e2de42fc2c0b5fb2e63f40c27ad4129af1c -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_disposable_git.py` (9 passed) and `tests/test_pi_skill_install.py::test_revision_bound_adapter_in_linked_and_shallow_source_layouts[linked]` executed inside the `#2165` linked worktree (main checkout not run directly) |
| Toolchain version | passed | `uv run --extra dev pytest -q -n 4 tests/test_disposable_git.py tests/test_pi_skill_install.py tests/test_pi_host_fixture.py tests/test_pi_skill_concurrency.py` (63 passed, 1 root-only skipped) and `CI=true uv run --extra dev pytest -q -n 4 tests/test_disposable_git.py` (9 passed) on host uv/Python; Woodpecker PR CI exercises CI's pinned uv and Python |
| Tool discovery | passed | `tests/test_disposable_git.py::test_case_git_survives_commit_slower_than_ten_seconds`, `test_case_git_keeps_finite_measured_hang_guard`, and `test_case_git_times_out_on_hung_git_child` on host PATH with prepended Python `git` shims (minimal runtime PATH with staged Git and Make not run locally) |
