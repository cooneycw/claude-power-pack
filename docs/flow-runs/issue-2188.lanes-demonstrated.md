# Lanes Demonstrated: Issue #2188 (AGY Measured Version Set)

Companion append-only verification and reader-accounting ledger for
`docs/flow-runs/issue-2188.md` (the approved plan record itself is immutable
after baseline stamping).

<!-- lanes-demonstrated run=c1687e62c72e4c21a2a869e709bc15b9 plan=ca1a103ddb49511effd869fb695671e63550465a2012592bd35cebe6b1eb9a84 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree: this flow run + `tests/test_agy_run.py` linked-worktree tests (`test_linked_worktree_ask_and_review`, `test_cli_refuses_tmpdir_inside_linked_worktree_git_dir`, `test_cli_refuses_output_inside_linked_worktree_git_dir`). Main checkout: `tests/test_agy_run.py` standard `repo` fixture (133/133 passed in `make agy-run-check`). |
| Harness | passed | Claude install: `tests/test_flow_helpers_install.py` + `tests/test_cpp_harness_probe.py`. Codex install: `umask 022 && make codex-skills`, `make codex-skills-check`, `tests/test_antigravity_codex_parity.py`, and `tests/test_codex_ask.py` baseline attribution check. |
| Toolchain version | passed | Host Python 3.11.18 + uv: `make agy-run-check`, `make test-agy-native-probe`, all fast `make verify` targets, and full `flow-finish-gate.sh` locally; CI pinned image verified on Woodpecker upon PR push. |
| Run location | passed | CPP root + external `tmp_path` invocations in `tests/test_agy_run.py` (`_cli(..., cwd=tmp_path)`) and `controls/agy-run` (30/30 cases PASS in external temp dirs). |
| Source permissions | passed | Normalized tracked modes under `umask 022`, regenerated `codex/skills/` under `umask 022`, re-derived `codex-baseline.json` via `attribute-input-delta.py` (mode `420` / `0644`), and verified under both `0o022` and `0o002` masks in `tests/test_antigravity_codex_parity.py`. |
| Home and temporary paths | passed | `tests/test_agy_run.py` (private/allowlisted `HOME`, `TMPDIR` inside checkout/linked git dir, symlinked output/TMPDIR paths) and `tests/test_cpp_harness_probe.py` hermetic `HOME`/`PATH` cases. |
| Tool discovery | passed | Minimal staged `PATH` in `tests/test_agy_run.py`, `tests/test_agy_native_probe_gate.py::test_real_native_version_callback_refuses_unpinned_agy_through_gate`, `tests/test_cpp_harness_probe.py`, and `controls/agy-run` (30/30 cases PASS); host `PATH` verified via `python3 scripts/agy-run.py status --json` against live `agy 1.6.2`. |

## Reader Accounting

| Reader | Expected `#2188` behaviour | Verification |
|---|---|---|
| `scripts/agy-run.py` | Accepts any member of `AGY_MEASURED_VERSIONS` (`("1.6.2",)`), refuses any other version by name citing the measured set across `ask`, `code-review`, `exec`, `status`; emits additive `agy-run-status/1` (`cli.pinned_version`, `cli.measured_versions`, `cli.version_matches_pin`). | `make agy-run-check` (133 pytest + 30 controls) + live `scripts/agy-run.py status --json`. |
| `.claude/commands/agy/status.md` (outside lane) | Consumes `cli.version_matches_pin` (bool) and `cli.error`; semantics preserved unchanged (`version in AGY_MEASURED_VERSIONS`). | `tests/test_agy_run.py::test_agy_suite_command_docs_present_and_consistent` + status tests. |
| `lib/host_update/probe_native.py` & `scripts/agy-native-probe.py` | Refuses out-of-set versions with fixed text naming `measured_versions_label()` and accepts every member of `AGY_MEASURED_VERSIONS`. | `tests/test_agy_native_probe_callbacks.py` + `make test-agy-native-probe` (338 pytest + controls). |
| `scripts/cpp-harness-probe.py` | Formats `HARNESS_INSTALL:` qualified version(s) from `AGY_MEASURED_VERSIONS` via `measured_versions_label()`. | `tests/test_cpp_harness_probe.py` (including multi-member formatting test). |
| `controls/agy-run/run-case.py` & `anchors/blind.py` | Exercises in-set (`good`, `good-in-set-multi-member`, `good-exec`, `good-status`) and out-of-set (`version-mismatch`, `bad-exec-version-mismatch`, `bad-status-version-mismatch`) against real gate and blind anchor (`c0c88c24...`). | `make agy-run-check` (30/30 PASS). |
| `scripts/flow-helpers-install.sh` | Verifies `lib/agy_run.py` against regenerated `lib/agy_run.MANIFEST.sha256` (`9f720a37...`) and works in both checkout-symlink and copied-plugin installs (no runtime `docs/` lookup). | `tests/test_flow_helpers_install.py`. |
| `scripts/codex-skill-sync.py` & `controls/antigravity-skill-build/codex-baseline.json` | Mirrors `lib/agy_run.py` and `lib/agy_run.MANIFEST.sha256` into `flow-doctor` and `flow-repair` at mode `0644` (`420`), attributed via `attribute-input-delta.py`. | `umask 022 && make codex-skills-check`, `tests/test_antigravity_codex_parity.py`, `tests/test_codex_ask.py`. |
