<!-- lanes-demonstrated run=857b746226764fd78d69ee62d7c5248d plan=c96e5ebf245f60dd6f404c05cb9935b9f7092756536f404ed62afcbeca26de11 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `flow-finish-gate.sh` in the linked worktree at `e8fa456c`, umask 022: `FLOW_FINISH_GATE: ok`; `make verify` SUCCESS, its pytest `15360 passed, 12 skipped in 2100.29s`, including the strict negative-controls step over every registered control |
| CI provider | not run | Woodpecker runs on the pull request, which did not exist when this file was written. The PR pipeline's negative-controls step duration, compared with recent main pipelines, is recorded in the PR as an observation. Whether CI's `/dev/shm` qualified is not visible, because the case prints nothing about its route |
| Source permissions | passed | The scoped strict control comparison, the good-refresh timings and the finish gate all ran under umask 022 |
| Home and temporary paths | passed | The tmpfs route on this host: the host-route ENOSPC cases observe an injection inside a `cpp-control-home-*` holder directly under `/dev/shm`, and check that exact holder is gone afterwards. The disk route: forced through the real `run-case.py`, including a HOME under a lookalike-named parent. Both routes keep the case's verdicts (scoped strict comparison: 13 identical detail lines) |
| CI environment | not run | `CI=true` only through the PR pipeline, not run when this file was written |
| Reader: check-negative-controls.py (the control's case verdicts and anchor lines) | passed | `check-negative-controls.py --control controls/antigravity-skill-install-fidelity --strict` on base `b3a4c184` and on the candidate: both `PASS`, exit 0, and all 13 `NEGATIVE_CONTROL_DETAIL` lines identical, exit codes included |

<!-- lanes-demonstrated run=a910a89485db4a4ebb9ecd27f7e3ca53 plan=146c27c7c008ccbea2c2a575794e315c1d0237a0b076dcdbd8b8e55ce646a56c -->

## Run 2 (Option 4 production fsync batching + env-isolation scratch HOME)

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`umask 022`): `tests/test_host_update_transactions.py`, `tests/test_host_update_links.py`, `tests/test_install_home_and_shared_source.py`, `tests/test_host_update_env_isolation.py`, all 5 host-update negative controls `--strict`, `ruff`, `mypy`, `check-cpp-host-writes.py`, `flow-worktree-guard.sh --strict`; full slotted `flow-finish-gate.sh` runs prior to PR push |
| CI provider | not run | Woodpecker runs on the PR after push (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) |
| Clone shape | passed | Full clone with all refs (`tests/test_host_update_links.py`, `tests/test_host_update_env_isolation.py`) and `depth-1` (`tests/test_host_update_cli.py::test_source_binding_supports_linked_worktree_and_shallow_clone[shallow]` invoked directly inside `tests/test_host_update_env_isolation.py`); `depth-1` with `filter=tree:0` exercised locally via `make ci-shape-check` inside `codex-review-run.sh` and in Woodpecker `ci-shape` |
| Source permissions | passed | `umask 022` locally across all tests, controls, and slotted before/after measurements; mode preservation (`os.fchmod`) verified in `Scope.stage_write()` and `tests/test_host_update_transactions.py`; `umask 000` is deferred to Woodpecker `ci-shape` |
| Home and temporary paths | passed | Both forced-disk (`/tmp` ext4) and `/dev/shm` tmpfs routes explicitly exercised and route-asserted in `tests/test_install_home_and_shared_source.py` (41 passed, including ENOSPC-on-fsync on both disk and tmpfs routes); `tests/test_host_update_env_isolation.py` asserts each `scratch_home` selected route matches `/dev/shm` (tmpfs) or `tmp_path` (disk fallback); matched ext4 vs `/dev/shm` runs recorded in `docs/measurements/host-update-test-cost-2039.md` |
| CI environment | not run | `CI` unset locally; `CI=true` runs on the Woodpecker PR pipeline |
| Reader: scripts/cpp-host-update.py and lib/host_update/driver.py (JSON report, exit codes, installed tree fidelity) | passed | `tests/test_host_update_transactions.py` (portable `os.fstat` barrier ordering parametrized kick-on/kick-off, same-inode reordering and missing-parent negative mutations, original writable-fd EIO and bounded-batch limit, mid-publish fsync fault injection and recovery, advisory loader/call-error fallbacks, confinement refusals), `tests/test_host_update_links.py` (batched dir fsync + targeted EIO fault injection), `tests/test_host_update_env_isolation.py` (4/4 passed) |
| Reader: scripts/check-negative-controls.py (controls/antigravity-skill-install-fidelity, controls/qwen-skill-install-fidelity, controls/claude-host-links, controls/cpp-update-host-refresh, controls/host-update-core) | passed | All 5 host-update negative controls passed `scripts/check-negative-controls.py --strict`, plus ENOSPC-on-fsync tests in `tests/test_install_home_and_shared_source.py` |

### Counter-model second review (crash-safety)

- Native Claude Opus 5.5 (`claude/claude-opus-5-5`, CLI `2.1.356`):
  - Initial pass (`session_id=2a0a019b-4736-4763-9094-aea0b98750d0`): ran via `#2205` helper (`3654cc57`) on a private clone (`#2211` workaround) at head `b5710abf` vs `origin/main` `083b2212`, `CLAUDE_RUN: valid` (session-persisted, `network=false`, read-only snapshot). Result: `None - no defects found.`
  - Post-Pass-1 hardening pass (`session_id=576612af-5fb6-49d7-9b46-6c54590aadd0`): ran via `#2205` helper (`3654cc57`) on a private clone (`#2211` workaround) at head `6bd8bed8` vs `origin/main` `558ec4b4`, `CLAUDE_RUN: answered` (session-persisted, `network=false`, read-only snapshot). Result: `None - no defects found.` (verified bounded original-writable-fd fsyncing in `Scope.staged_batch()`, strict write-before-fsync-before-rename ordering, newly created `transaction`/`backup` parent durability, full drain on `deferred_dir_sync()` error, `O_NOFOLLOW`/`O_EXCL` confinement, lazy `ctypes` fallback, `links.py` batching, and measurement table arithmetic).
