# Lanes Demonstrated: Issue #2200 (Event-Driven Renewal-During-Merge Wait)

Companion append-only verification ledger for `docs/flow-runs/issue-2200.md`.

<!-- lanes-demonstrated run=3e653a24a0ec42c28e5e0b06264083fc plan=9e7862d5efe0937c18675537204beea5c0913c577dbbe2bc1fd57bfc3199062a -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree: this flow run + `tests/test_gh_pr_merge_coordination.py` (`_linked_worktree(tmp_path)` across all 31 tests, 40/40 parallel loop runs). |
| Coordination | passed | With Kyle (stubbed `fake-lock.py`): all renewal, slow-renewal (`0.2s`), no-renewal mutant, renewal-loss, interrupt, and `controls/gh-pr-merge-coordination --strict` (PASS). Without Kyle: `test_admission_off_keeps_legacy_merge_and_never_calls_lock` and `test_admission_off_stdout_stderr_and_effects_equal_the_committed_prefix`. |
| Toolchain version | passed | Host Python 3.11.18 + uv: 31/31 tests in `tests/test_gh_pr_merge_coordination.py`, 40/40 parallel runs, `controls/gh-pr-merge-coordination --strict`, fast `make verify` checks, and local CI-shape qualification. Pinned CI validate/test image pending Woodpecker PR run. |
| Home and temporary paths | passed | Direct `TMPDIR` / pytest `tmp_path` holding stubbed `gh`, `calls.log`, `.active`, and `.timed_out` across all 31 tests (`.active` cleanup verified on normal, timeout, renewal-loss, and signal paths). |
| Tool discovery | passed | Host `PATH` (`bash` + `python3` via `sys.executable`) invoking `GH_PR_MERGE_GH` and `CPP_KYLE_LOCK_BIN` across all 31 tests and `controls/gh-pr-merge-coordination --strict`. |
| CI environment | passed | `CI` unset verified locally across 31/31 tests and 40/40 parallel loop runs; `CI=true` verified via local CI-shape qualification and pending Woodpecker PR run. |
