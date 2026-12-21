# Lanes demonstrated - issue #2060

<!-- lanes-demonstrated run=94c4137a03b444c49912e1119ca44967 plan=d1dfac54cd39b085f33f138f0acac5c0754c223a2848e423a175dd6b7f655ebb -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | `tests/test_agy_run.py` and `controls/agy-run` (19/19 strict under `PYTHONOPTIMIZE=1`) passed on standalone temp repos and linked worktrees (`test_linked_worktree_review_sees_its_own_commit_read_only`, `bad-tmpdir-linked-git-dir`, `bad-tmpdir-common-git-dir`). |
| Toolchain version | passed | Demonstrated on the host's installed Python 3.11.16 and uv (`447 passed in 14.06s`, `ruff check`, `mypy`, `PYTHONOPTIMIZE=1` strict `controls/agy-run`); CI's pinned uv and Python are covered on PR CI. |
| Run location | passed | `test_cli_runs_from_the_root_and_from_another_directory` passed from both repo root and an outside working directory. |
| Source permissions | passed | `test_snapshot_modes_alone_stop_a_write_into_the_workspace`, `test_symlink_dotdot_tmpdir_triggers_zero_transient_writes_in_git_metadata`, and `bad-planted-write` / `bad-tmpdir-*` controls passed. |
| Home and temporary paths | passed | Verified isolated `HOME`/`XDG_*` allowlist across version/login/model phases (`test_child_env_is_an_allowlist_injected_credentials_do_not_reach_agy`, `test_preflight_not_signed_in_refuses_by_name_without_running_model_or_echoing_output`), live unsigned-in `agy 1.5.30` probes in self-cleaning temp dirs, and disposable `TMPDIR` pytest execution. |

<!-- lanes-demonstrated run=a40c04ad992742b3a3b7d39083aca7a9 plan=5f4dc3ec42698c84cb313891e2c163354a02ac43e2c4c12ad211c69ece1717cb -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 4 `tests/test_agy_run.py` and `controls/agy-run` (19/19 strict under `PYTHONOPTIMIZE=1`) passed on standalone temp repos and linked worktrees. |
| Toolchain version | passed | Demonstrated on the host's installed Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict `controls/agy-run`); CI's pinned uv and Python are covered on PR CI. |
| Run location | passed | `test_cli_runs_from_the_root_and_from_another_directory` passed from both repo root and an outside working directory. |
| Source permissions | passed | `test_snapshot_modes_alone_stop_a_write_into_the_workspace` / read-only snapshot mode and zero-write linked git metadata checks passed. |
| Home and temporary paths | passed | Verified allowlisted env across version/login/model phases and disposable self-cleaning `TMPDIR` execution. |
