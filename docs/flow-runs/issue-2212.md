# Flow run record - issue #2212

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=482bcb332d3b4c85982d8c81f6e3aed7 -->
## Run 1

- Run-id:            482bcb332d3b4c85982d8c81f6e3aed7
- Run-start:         9cc99f555bf1274ffcb50e6d72afc636051e3db7
# ELI5 Gate: Issue #2212

### Section A

When a test deletes an environment variable using pytest's `monkeypatch.delenv("VAR", raising=False)` while that variable is not currently set, pytest sees nothing to remove and records no undo step. In `tests/test_cicd_environment_handoff.py`, `test_all_commands_restore_before_import_and_dispatch` deletes an absent `UV_PROJECT_ENVIRONMENT` and then runs `lib.cicd` inside the same Python process, which sets `UV_PROJECT_ENVIRONMENT` to the synthetic string `".target env $literal $(not-eval)"` (and also sets `CPP_RUNNER_PYTHON` to the active interpreter). Because pytest recorded no undo step, those values remain in the test worker's `os.environ` after the test finishes; when a later test in the same worker invokes `uv run`, `uv` reads the leaked `UV_PROJECT_ENVIRONMENT` and creates a stray virtual environment folder literally named `.target env $literal $(not-eval)` inside the checkout root.

This fix wraps BOTH in-process `runpy.run_module("lib.cicd", run_name="__main__")` calls in `tests/test_cicd_environment_handoff.py` in a `try/finally` context manager that snapshots and restores the entire `os.environ` (`os.environ.clear(); os.environ.update(snapshot)`), adds an `autouse` per-test and module-level guard that compares the entire `os.environ` before and after each test (reporting added/removed/changed keys in the failure message), and asserts at module teardown that no `.target env*` path exists under `REPO_ROOT`.

### Section B

- **Verdict:** Still needed
- **Evidence (since `2026-12-23T12:30:19Z`):**
  - **Commits touching `tests/test_cicd_environment_handoff.py`:** none since filing (`9cc99f55` still has `monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)` on line 90 followed by `runpy.run_module("lib.cicd", run_name="__main__")` on line 93).
  - **Merged PRs since 2026-12-23:** `#2224`, `#2222`, `#2221`, `#2219`, `#2218`, `#2217`, `#2216`, `#2215`, `#2214`, `#2210`, `#2207`, `#2203`, `#2201`, `#2199`. None touch `tests/test_cicd_environment_handoff.py`.
  - **Sibling worktrees on this host touching `tests/test_cicd_environment_handoff.py`:** none.
  - **Exhaustive `tests/` audit (all `delenv(` + in-process `lib.cicd` / `runpy` / `os.environ` sites):**
    - `tests/test_cicd_environment_handoff.py`:
      - `test_invalid_launch_refuses_before_cli_import_or_dispatch` (L48-70): in-process `runpy.run_module("lib.cicd", run_name="__main__")`; uses `setenv` on `VALUE`/`PRESENT`, exits before mutating `UV_PROJECT_ENVIRONMENT` (wrapped in the same whole-`os.environ` `try/finally` restoration).
      - `test_all_commands_restore_before_import_and_dispatch` (L73-94): **THE LEAK** - `monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)` on absent var followed by in-process `runpy.run_module("lib.cicd", run_name="__main__")`, which leaks BOTH `UV_PROJECT_ENVIRONMENT='.target env $literal $(not-eval)'` and `CPP_RUNNER_PYTHON='<worktree>/.venv/bin/python'` into `os.environ`.
    - All other sibling files checked via AST scan across `tests/`: `test_cicd_target_path.py` (dict-only, no `os.environ` mutation), `test_cicd_launch_handoff.py` and `test_runner_target_path.py` (subprocess only), `test_control_refresh_tmpdir.py:13` (`runpy.run_path` raises before env mutation; reads `TMPDIR` only), `test_ci_shape_ci_entry.py:32` (`setenv` precedes `delenv`; reads env only), `test_gate_tmp.py:620`, `test_negative_controls_cleanup.py:125`, `test_runner.py:5051`, `test_cpp_runner_runtime.py:133`, `test_agy_run.py:1018`, `test_counter_model_adapter.py:1178`, `test_counter_model_facts.py:307`, `test_counter_model_schema_versions.py:568`, `test_flow_finish_gate.py:141`, `test_gh_pr_merge_coordination.py:424,862` (none mutate `os.environ` in-process after `delenv` on an absent key). Zero other files have the bug.
- **Reasoning:** The leak is live at `tests/test_cicd_environment_handoff.py:90-93` and unique to that file.

### Section C

1. `tests/test_cicd_environment_handoff.py` - Add `_restore_os_environ()` context manager (`try/finally` with `os.environ.clear(); os.environ.update(snapshot)`) wrapping BOTH in-process `runpy.run_module("lib.cicd", run_name="__main__")` calls (`test_invalid_launch_refuses_before_cli_import_or_dispatch` and `test_all_commands_restore_before_import_and_dispatch`). Add `autouse` per-test and module-level guards comparing the entire `os.environ` (excluding pytest's own `PYTEST_CURRENT_TEST`) before and after each test with added/removed/changed diff in the failure message, plus a module-teardown `REPO_ROOT.glob(".target env*")` check asserting no stray `.target env*` path exists under `REPO_ROOT`.
2. `docs/flow-runs/issue-2212.md` - Plan record stamped at approval with RED-FIRST evidence on `9cc99f55`.
3. `docs/flow-runs/issue-2212.as-read.md` - Issue `#2212` as-read digest.
4. `docs/flow-runs/issue-2212.lanes-demonstrated.md` - Verification and reader ledger.
5. `docs/measurements/counter-model` - Binding `--required` counter-model review receipt (committed after Codex review).

- **Orchestrator Gate Conditions (`rev=66`, `GATE: GO-WITH-CONDITIONS #2212`):**
  - Wrap both in-process `runpy.run_module("lib.cicd", ...)` calls in a `try/finally` restoring the entire `os.environ` (`os.environ.clear(); os.environ.update(snapshot)`).
  - Autouse guard compares the entire `os.environ` before and after each test with the diff in the failure message; verified RED-FIRST on `9cc99f55` for `test_all_commands_restore_before_import_and_dispatch`.
  - Real-`uv` following-test probe dropped; replaced with cheap `REPO_ROOT.glob(".target env*")` assertion at module teardown.
  - Binding `--required` Codex review (not security class; single reviewer).
  - Fast verification checks ratified in advance (`tests/test_cicd_environment_handoff.py`, `tests/test_test_binary_guards.py`, `ruff`, `mypy`, `unicode-dashes-check`, `host-account-paths-check`, `--enrolment-only`); no slotted full gate needed for this test-only diff.
- **RED-FIRST verification on untouched `9cc99f55` (guard added, `_restore_os_environ()` not yet wired):**
  - Command: `env -u UV_PROJECT_ENVIRONMENT -u CPP_RUNNER_PYTHON uv run --extra dev pytest -v -o addopts= tests/test_cicd_environment_handoff.py`
  - Result: exit `1` (`17 passed, 6 errors in 0.11s`) - all 11 earlier tests (including `test_invalid_launch_refuses_before_cli_import_or_dispatch`) passed cleanly; all 6 parametrized cases of `test_all_commands_restore_before_import_and_dispatch` (`detect`, `check`, `run`, `verify`, `pipeline`, `container`) and module teardown failed RED with:
    `Failed: test leaked os.environ changes: added={'CPP_RUNNER_PYTHON': '<worktree>/.venv/bin/python', 'UV_PROJECT_ENVIRONMENT': '.target env $literal $(not-eval)'}, removed={}, changed={}`
- **Scope estimate:** 5 files (1 test file, ~45 lines; flow-run docs + receipt). Not bundled, zero `codex-baseline.json` impact.
- **Plan challenge (issue #859):** No material concern found. Whole-`os.environ` snapshot/restore caught a second real leak (`CPP_RUNNER_PYTHON`) in addition to `UV_PROJECT_ENVIRONMENT`.
- **Risks:** None; no subprocesses or `uv` invocations added, and `tests/test_test_binary_guards.py` stays clean.

### Lanes for this change

`LANE_FILE_AGE: fresh - last reviewed 39 days ago (threshold 60)`

| Lane | Choice | Values / Rationale |
|---|---|---|
| Checkout | will test | linked worktree (this flow run) |
| Harness | not applicable | Test-only file; not bundled into Claude or Codex skills |
| Driver | not applicable | Test-only change; driver surfaces untouched |
| Coordination | not applicable | No Kyle or wave coordination code touched |
| CI provider | will test | Woodpecker PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) runs after push |
| Project state | not applicable | No per-project adoption file touched |
| Toolchain version | not applicable | Standard pytest/stdlib invocation |
| Clone shape | will test | full clone locally + `depth-1` and `depth-1` with `filter=tree:0` via Woodpecker `ci-shape` on PR |
| Run location | not applicable | Pure unit test module; no cwd-dependent code changed |
| Gate target | not applicable | No change to `lib/cicd/` production runner code |
| Wave role state | not applicable | No change to `flow-wave-registry.sh` |
| CI shape identity | not covered | Local non-root run leaves root `UNKNOWN`; real uid 0 runs on Woodpecker `ci-shape` |
| Source permissions | will test | `umask 022` locally; `umask 000` on Woodpecker `ci-shape` |
| Home and temporary paths | not applicable | Real-`uv` `tmp_path` probe dropped per gate condition 3; uses `REPO_ROOT.glob(".target env*")` |
| Tool discovery | not applicable | No change to `PATH` staging or external binaries |
| CI environment | will test | `CI` unset locally; `CI=true` on Woodpecker PR pipeline |
| Reader: pytest (`tests/test_cicd_environment_handoff.py` and `tests/test_test_binary_guards.py`) | will test | RED-FIRST failure on `9cc99f55`, then GREEN after fix, plus `test_test_binary_guards.py`, `ruff`, and `mypy` |
