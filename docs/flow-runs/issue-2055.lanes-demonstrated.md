<!-- lanes-demonstrated run=ee1ac668245b4441b8c13e84b66f11e9 plan=1602faff11d678bfabbc3793eef23cf5af25349f8256495781b6cd966a56a18e -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked git worktree (`issue-2055-agy-run-hardening`) plus real linked-worktree fixtures (`test_tmpdir_in_linked_worktree_git_dir_and_common_dir_is_refused_without_writes`, `controls/agy-run` `bad-tmpdir-linked-git-dir` & `bad-tmpdir-common-git-dir`) passed |
| Toolchain version | passed | Host installed Python, uv, ruff, mypy, pytest, and git all passed targeted checks on `lib/agy_run.py`, `tests/test_agy_run.py`, and `controls/agy-run` |
| Run location | passed | `test_cli_runs_from_the_root_and_from_another_directory` (invoked from repo root and external temp directory) and `controls/agy-run/run-case.py` passed |
| Source permissions | passed | Read-only snapshot mode tests (`test_snapshot_modes_alone_stop_a_write_into_the_workspace`, `test_egress_survives_a_snapshot_that_cannot_be_observed`) and zero-write git metadata witnesses (`no-tmpdir-write`) passed |
| Home and temporary paths | passed | Isolated `HOME=$(mktemp -d) GIT_CONFIG_NOSYSTEM=1 pytest -q tests/test_agy_run.py` passed, and `TMPDIR`/`TEMP`/`TMP` (including symlink aliases) inside linked git metadata refused before probe writes |
