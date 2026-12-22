# Lanes demonstrated - issue #1930

<!-- lanes-demonstrated run=036cf518b77543c488ce7c503b09d4ea plan=59aaf7674d72b9216957208dc3eb8cc41e0ec2ec4c2a290bc04cf0b7bd84feab -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_security_cli_routing.py`, `tests/test_security_gate_suppressions.py`, `tests/test_security_models.py`, `tests/test_security_scanners.py`, and `tests/test_security_secrets_docs.py` (285 passed) plus `controls/lib-security-gate` executed in the `#1930` linked worktree (main checkout not run directly) |
| Toolchain version | passed | Host uv and Python 3.11 via `make lint`, `make typecheck` (674 files), `controls/lib-security-gate`, and 285 focused tests; CI's pinned uv and Python exercised on Woodpecker PR CI |
| Run location | passed | `tests/test_security_cli_routing.py` exercises both invoked from the cpp root (`--help` and `tests/test_security_gate_suppressions.py`) and from another directory (real `python -m lib.security` subprocesses across `quick`, `scan`, `deep`, and `gate flow_finish` from `cwd=clean_a` targeting `dirty_b` and `cwd=dirty_b` targeting `clean_a` in both `--path <B> <subcmd>` and `<subcmd> --path <B>` placements, plus `deep` history-scanner `project_root` verification) |
| Gate target | passed | `controls/lib-security-gate` (`NEGATIVE_CONTROL_VERDICT: PASS`) and `tests/test_security_cli_routing.py::test_end_to_end_quick_and_gate_bind_target_repo_not_cwd` against real clean and planted-key temporary repositories (cpp itself; a consumer with its own interpreter and path is not exercised directly here) |
| Home and temporary paths | passed | Temporary target repositories under pytest `tmp_path` decoupled from `cwd` and `$HOME` |
| Tool discovery | passed | `sys.executable -m lib.security` via host venv Python (`PYTHONPATH` rooted at worktree); minimal runtime PATH covered by `ci-shape-check` |
| CI environment | passed | Both `CI` unset (285 passed across all 5 security suites) and `CI=true` (285 passed across all 5 security suites); Woodpecker PR CI also runs with `CI=true` |
