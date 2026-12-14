<!-- lanes-demonstrated run=6cb61a645b754e2b84c67b4aeb0d1949 plan=5d2df6eb7410038e83e0f8d6e2b42c9e16c4e05c0e5c36d95495e1104b60273b -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_qwen_run.py` + `controls/qwen-run` (20 cases, `PASS`) exercised linked worktree and disposable git/non-git fixtures |
| Driver | passed | `tests/test_qwen_run.py`, `tests/test_model_presence_check.py`, `tests/test_delegated_lane_failure_detection.py`, `tests/test_lane_serveability.py`, `tests/test_driver_capability.py`, `tests/test_driver_parity.py`, `tests/test_delegated_core_vendor.py` (980 passed) |
| Toolchain version | passed | Host installed Python 3.11.16 and uv (`ruff`, `mypy` 642 files, `pytest` 980 passed, `PYTHONOPTIMIZE=1` strict `controls/qwen-run` `PASS`) |
| Run location | passed | `tests/test_qwen_run.py` exercised invocations from CPP root and external non-git `--cwd` / `--root` directories |
| Source permissions | passed | `tests/test_qwen_run.py::test_exec_greenfield_non_git_dir_scrubs_env_and_uses_stdin` verified `0600` `O_NOFOLLOW`/`O_EXCL` packet and stream outputs; read-only snapshot tests passed |
| Home and temporary paths | passed | Disposable isolated `TMPDIR`/`HOME`, `GIT_CONFIG_NOSYSTEM=1`, pre-existing/duplicate output refusal before launch (`tests/test_qwen_run.py`) |
| Tool discovery | passed | `tests/test_qwen_run.py::test_status_missing_cli_or_unsupported_help_and_no_stderr_echo` verified allowlisted `PATH` discovery, missing `qwen` CLI (with `shutil.which` precondition), and missing `--output-format` detection |
