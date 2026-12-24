# Lanes demonstrated - issue #2213

<!-- lanes-demonstrated run=2e682053acaa40eda9c0a811488501d4 plan=dded657b48161c5d063364a583fa76ab8ae725f3f1f2464d7f6661ac7e085fcb -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_codex_skill_sync_umask.py` (disposable main checkout and linked worktree via `git -C` index lookup) |
| Harness | passed | `tests/test_codex_skill_sync_umask.py`, `tests/test_host_update_adapters.py`, `tests/test_host_update_command.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_pi_skill_sync.py` (Codex, Claude, AGY, Pi parity) |
| CI provider | passed | `tests/test_codex_skill_sync_umask.py` (`--check` stays content-only under `0666`/`0777` Woodpecker CI clone modes; `CI_SHAPE_REVIEW: GOOD` on both local clone lanes) |
| Project state | passed | `tests/test_codex_skill_sync_umask.py` (git repo with tracked `scripts/` index `100755`/`100644` and git-absent fallback to `st_mode & 0o111`) |
| Toolchain version | passed | `tests/test_codex_skill_sync_umask.py`, `tests/test_codex_skill_sync.py` (pure stdlib `os`/`stat`/`subprocess`, ruff + mypy clean) |
| Clone shape | passed | `tests/test_codex_skill_sync_umask.py` + `CI_SHAPE_REVIEW: GOOD` across `depth-1` and `depth-1-tree-0` clone lanes (`test_real_historical_installer_population` retains `skip_in_partial_clone`) |
| Run location | passed | `tests/test_codex_skill_sync_umask.py` (invoked from `tmp_path` outside CPP root via `--output-root` and `git -C`) |
| CI shape identity | passed | `CI_SHAPE_REVIEW: GOOD` on local non-root (`umask 0002`, `0022`, `0000`); real uid 0 image remains CI-side |
| Source permissions | passed | `tests/test_codex_skill_sync_umask.py` + `tests/test_antigravity_codex_parity.py` (`umask 0002`, `0022`, `0000` with `0775`/`0755`/`0777` checkouts) |
| Home and temporary paths | passed | `tests/test_codex_skill_sync_umask.py` + `tests/test_host_update_adapters.py` (disposable `tmp_path` homes and direct `TMPDIR`; custom-home hint gate verified) |
| Tool discovery | passed | `tests/test_codex_skill_sync_umask.py` (`PATH=""` git-absent fallback + host PATH + `isolated_git_environment()`) |
| CI environment | passed | `tests/test_antigravity_codex_parity.py`, `tests/test_ci_shape_check.py -k 1922`, and all 5 codex/antigravity negative controls (`PASS`) |

Additional readers discovered and verified during implementation (outside the original Step-3 Readers list):
- `tests/test_pi_skill_sync.py::_assert_generator_parity` (exact mode parity against pinned `40d25173`; updated fixture feeds canonical git-index script modes to `pinned` while running current generator directly against `ROOT`).
- `tests/test_ci_shape_check.py::_rich_assertion_witness` (AST-extracts `_MODE_NORMALIZE_AMENDMENT_INSERTS` from `tests/test_codex_skill_sync.py`; 4 `#1922` witness tests pass).
- `tests/test_codex_skill_sync_umask.py` (22 tests covering mode normalization, symlink protection, interrupted-write convergence, and legacy migration diagnostics).
