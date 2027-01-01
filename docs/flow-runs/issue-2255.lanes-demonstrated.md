# Issue #2255 - lanes demonstrated

<!-- lanes-demonstrated run=a56cc8c69c7449c5a70bc20a3b389cbc plan=a50e04cb77c2ee7a8ff2495afcc9b4d49054d485047145a7977f3ca69eda4021 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_glimmer_run.py::test_the_script_reviews_a_linked_worktree` (linked worktree); `test_the_script_answers_from_the_cpp_root_and_from_another_directory` (main checkout of a temporary repository) |
| Run location | passed | `tests/test_glimmer_run.py::test_the_script_answers_from_the_cpp_root_and_from_another_directory` (invoked from the CPP root and from another directory, one case each) |
| Home and temporary paths | passed | `tests/test_glimmer_run.py::test_planted_parent_environment_names_do_not_reach_the_child` (private HOME at 0700, not the caller's; ordinary HOME and symlink TMPDIR not run) |
| Tool discovery | passed | `tests/test_glimmer_run.py::test_claude_absent_is_refused_by_name` (minimal runtime PATH holding no claude, precondition asserted); the fake claude is staged first on PATH in every end-to-end test (host PATH otherwise) |
