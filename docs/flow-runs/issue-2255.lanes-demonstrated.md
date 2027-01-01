# Issue #2255 - lanes demonstrated

<!-- lanes-demonstrated run=a56cc8c69c7449c5a70bc20a3b389cbc plan=a50e04cb77c2ee7a8ff2495afcc9b4d49054d485047145a7977f3ca69eda4021 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_glimmer_run.py::test_the_script_reviews_a_linked_worktree_and_not_the_main_checkout` (linked worktree with a commit the main checkout lacks); `test_the_script_answers_from_the_cpp_root_and_from_another_directory` (main checkout of a temporary repository) |
| Run location | passed | `tests/test_glimmer_run.py::test_the_script_answers_from_the_cpp_root_and_from_another_directory` (invoked from the CPP root and from another directory, one case each) |
| Home and temporary paths | passed | `tests/test_glimmer_run.py::test_planted_parent_environment_names_do_not_reach_the_child` (private HOME at 0700, not the caller's; ordinary HOME and symlink TMPDIR not run) |
| Tool discovery | passed | `tests/test_glimmer_run.py::test_the_script_runs_with_only_a_staged_claude_and_git_on_path` (minimal runtime PATH: the whole PATH is a staged fake claude and a staged git, through the CLI); `test_a_run_needs_a_staged_claude_and_nothing_else_on_path` (the child's PATH is the staged fake alone); `test_claude_absent_is_refused_by_name` (no claude on PATH, precondition asserted). The other end-to-end tests prepend the fake to the host PATH |
