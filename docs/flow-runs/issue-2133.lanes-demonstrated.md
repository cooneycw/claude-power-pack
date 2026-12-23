# Lanes Demonstrated: Issue #2133 (Isolate `gh-pr-merge-coordination` Negative Control from Host State)

Companion append-only verification ledger for `docs/flow-runs/issue-2133.md`.

<!-- lanes-demonstrated run=7b0ec4d1d3804be48f4e7fd2925f82b4 plan=e8fbf468fd0a5cfdc11c91ba09de487ae9c110c271eedd2cc8c9b20297777146 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`_linked_worktree(tmp_path)`) and main checkout (`_primary_repo(tmp_path)`) explicitly exercised in `test_fixture_run_scrubs_inherited_coordinator_env` (parametrized across both layouts and both admission states) plus `make test-gh-pr-merge` (273/273 passed). |
| Coordination | passed | With Kyle (stubbed `fake-lock.py`): `controls/gh-pr-merge-coordination` (`check-negative-controls.py --strict`, PASS both normally and under 90-byte `TMPDIR`) plus `tests/test_gh_pr_merge_coordination.py` (including scenario-specific authority consultation on `bad-unavailable` and `bad-begin-unavailable` and ambient `CPP_KYLE_MERGE_*`/`CPP_GH_MERGE_CHILD` scrubbing). Without Kyle: `test_fixture_run_scrubs_inherited_coordinator_env` (`admission_on=False` across both layouts) plus `test_admission_off_keeps_legacy_merge_and_never_calls_lock` and `test_admission_off_stdout_stderr_and_effects_equal_the_committed_prefix`. |
| Run location | passed | Invoked from the CPP root (`cwd=merge.ROOT`) and from another directory (`cwd=tmp_path`) in `test_control_survives_long_tmpdir_above_af_unix_limit`. |
| Home and temporary paths | passed | Ordinary `HOME`, hostile private `HOME` (noisy `usercustomize.py` + decoy `~/.config/kyle/lock.json` and `~/.config/claude-power-pack/coordination/admission`), direct `TMPDIR` (exact `AF_UNIX` boundary preserved vs over-limit fallback), relative `TMPDIR=.`, symlink `TMPDIR`, second-candidate recovery on `PermissionError`, and all-candidate `PermissionError` returning exit 3 `unavailable` in `tests/test_gh_pr_merge_coordination.py`. |
| Tool discovery | passed | Host `PATH`, hostile `PATH` with decoy `kyle-lock` (HTTP 403 / exit 75) prepended, decoy `python3` ahead of `PATH` (proving `pybin/python3 -> sys.executable` pin), and user-site-enabled `python3` ahead of `PATH`. Minimal runtime `PATH` with staged Git and Make is not tested here. |

## Pending Verification (not yet observed locally)

- Slotted Codex counter-model review (`codex-review-run.sh`) and full slotted finish gate (`flow-finish-gate.sh`).
- Pinned CI validate/test image (`Toolchain version` CI side and Woodpecker `CI=true` / `CI shape identity` uid 0 image): pending PR push to origin and Woodpecker execution.
