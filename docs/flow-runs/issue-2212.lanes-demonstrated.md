<!-- lanes-demonstrated run=482bcb332d3b4c85982d8c81f6e3aed7 plan=e0dd4b41625df2e67c1c0d0ccc38988ed1883e3a6a8182124ec0f0369e7a463c -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree (`claude-power-pack-issue-2212-tests-test-cicd-environment-handoff-leaks-uv-proje`) |
| CI provider | not covered | Woodpecker PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) runs on push |
| Clone shape | passed | Full clone locally plus `depth-1` and `depth-1` with `filter=tree:0` via `codex-review-run.sh` (`make ci-shape-check` `CI_SHAPE: GOOD`) and Woodpecker `ci-shape` |
| Source permissions | passed | `umask 022` locally; `umask 000` on Woodpecker `ci-shape` |
| CI environment | passed | `CI` unset locally; `CI=true` on Woodpecker PR pipeline |
| Reader: pytest (`tests/test_cicd_environment_handoff.py` and `tests/test_test_binary_guards.py`) | passed | RED-FIRST verified on `9cc99f55` (17 passed, 6 teardown errors catching both `UV_PROJECT_ENVIRONMENT` and `CPP_RUNNER_PYTHON` leaks); GREEN after `_restore_os_environ()` fix with host vars unset (`17 passed in 0.08s`) and with preexisting host vars (`17 passed in 0.08s`); `tests/test_test_binary_guards.py` (`142 passed in 30.30s`); `ruff`, `mypy`, `make unicode-dashes-check`, `make host-account-paths-check`, and `scripts/flow-worktree-guard.sh --strict` all clean |
