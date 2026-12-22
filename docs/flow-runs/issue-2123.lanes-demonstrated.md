# Lanes demonstrated - issue #2123

<!-- lanes-demonstrated run=e58b81be8a724aad9b69e51a944bcf41 plan=7bad9cfc0e3429aa9c36cc23c1148c5af08eafd31d06aa06f026bf7565cdd652 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_host_update_env_isolation.py`, `tests/test_host_update_source_gc.py`, `tests/test_host_update_cli.py`, `tests/test_host_update_links.py`, `tests/test_host_update_permissions.py`, `tests/test_host_update_transactions.py`, `tests/test_host_update_adapters.py`, `tests/test_host_update_command.py`, `tests/test_host_update_ci_shape.py`, and all 4 `SECOND_OPINION_URL` suites executed in the `#2123` linked worktree (main checkout not run directly) |
| Toolchain version | passed | Host git, bash, uv, and Python 3.11 via sequential targeted pytest, `ruff`, `mypy`, and solo `flow-finish-gate.sh`; CI's pinned uv and Python exercised on Woodpecker PR CI |
| Run location | passed | Invoked from the worktree root (pytest in worktree) and from temporary working directories (`run_maintained` runs with `cwd=home.parent`, `cli` with `cwd=tmp_path`), plus isolated nested pytest runs in `tests/test_host_update_env_isolation.py` exercising importing suites under controlled decoy `GIT_*` routing variables and `SECOND_OPINION_URL=/sse` |
| Home and temporary paths | passed | Decoy Git repository with staged changes, disposable fixture sources, and isolated `$HOME` + `--basetemp` directories under pytest `tmp_path` |
| Tool discovery | passed | Host `git`, `bash`, `python3` on PATH plus custom `PATH` `git` wrapper in `tests/test_host_update_source_gc.py`; minimal runtime PATH covered via `ci-shape-check` |
| CI environment | passed | Both `CI` unset and `CI=true` sequential targeted runs across `tests/test_host_update_env_isolation.py` and `tests/test_host_update_source_gc.py`; Woodpecker PR CI also runs with `CI=true` |
