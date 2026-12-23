# Lanes Demonstrated: Issue #2133 (Isolate `gh-pr-merge-coordination` Negative Control from Host State)

Companion append-only verification ledger for `docs/flow-runs/issue-2133.md`.

<!-- lanes-demonstrated run=7b0ec4d1d3804be48f4e7fd2925f82b4 plan=e8fbf468fd0a5cfdc11c91ba09de487ae9c110c271eedd2cc8c9b20297777146 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`_linked_worktree(tmp_path)`) and main checkout (`_primary_repo(tmp_path)`) explicitly exercised in `test_fixture_run_scrubs_inherited_coordinator_env` (parametrized across both layouts and both admission states) plus `make test-gh-pr-merge` (273/273 passed). |
| Coordination | passed | With Kyle (stubbed `fake-lock.py`): `controls/gh-pr-merge-coordination` (`check-negative-controls.py --strict`, PASS both normally and under 90-byte `TMPDIR`) plus `tests/test_gh_pr_merge_coordination.py` (including scenario-specific authority consultation on `bad-unavailable` and `bad-begin-unavailable` and ambient `CPP_KYLE_MERGE_*`/`CPP_GH_MERGE_CHILD` scrubbing). Without Kyle: `test_fixture_run_scrubs_inherited_coordinator_env` (`admission_on=False` across both layouts) plus `test_admission_off_keeps_legacy_merge_and_never_calls_lock` and `test_admission_off_stdout_stderr_and_effects_equal_the_committed_prefix`. |
| Run location | passed | Invoked from the CPP root (`cwd=merge.ROOT`) and from another directory (`cwd=tmp_path`) in `test_control_survives_long_tmpdir_above_af_unix_limit`. |
| Home and temporary paths | passed | Ordinary `HOME`, hostile private `HOME` and `XDG_CONFIG_HOME` (unterminated `usercustomize.py` prefix banner exercised through the registered `control.json` `python3 -s` invocation + decoy `~/.config/kyle/lock.json` and `$XDG_CONFIG_HOME/claude-power-pack/coordination/admission` + instrumented coordinator verifying private `0700` fixture `HOME`/`XDG_CONFIG_HOME` and `PYTHONNOUSERSITE=1`), direct `TMPDIR` (independent 84/85 Linux / 80/81 macOS `AF_UNIX` byte budget, multibyte UTF-8 path, and real `AF_UNIX` `socket.bind` boundary), relative `TMPDIR=.`, symlink `TMPDIR`, unusable short `TMPDIR` with 90-byte `TEMP`, colon-containing `TMPDIR` (`os.pathsep` safe staging), second-candidate recovery on `PermissionError`, and all-candidate `PermissionError` returning exit 3 `unavailable` in `tests/test_gh_pr_merge_coordination.py`. |
| Tool discovery | passed | Host `PATH`, hostile `PATH` with decoy `kyle-lock` (HTTP 403 / exit 75) prepended, decoy `python3` ahead of `PATH` (proving `pybin/python3 -> sys.executable` pin), user-site-enabled `python3` ahead of `PATH`, and colon-containing `TMPDIR` verifying `pybin` stages without splitting `PATH`. Minimal runtime `PATH` with staged Git and Make is not tested here. |

## Verification Status

- Slotted `CI_SHAPE_REVIEW: GOOD` on `0822e7ab` (`depth-1` and `depth-1-tree-0` local tier, 622s; `CI_SHAPE_ROOT: UNKNOWN: not examined: needs real uid 0`).
- Binding Codex counter-model review (`codex/gpt-6.3-astra`, `CODEX_REVIEW: ran`, scope `diff-only`, network `unverified`): receipted at `docs/measurements/counter-model/2026-12-23T152332Z-issue-2133.json` (0 CRITICAL, 0 HIGH, 15 accepted across Passes 1-2, 7 MEDIUM deferred on Pass 3).
- Pinned CI validate/test image (`Toolchain version` CI side and Woodpecker `CI=true` / `CI shape identity` uid 0 image): pending PR push to origin and Woodpecker execution.
