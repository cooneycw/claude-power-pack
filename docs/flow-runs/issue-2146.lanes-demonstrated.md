# Lanes demonstrated - issue #2146

## Demonstrated lanes

| Lane | Evidence |
|---|---|
| Checkout | Linked worktree (`claude-power-pack-issue-2146-...`) and disposable `tmp_path` repos including linked-worktree fixture in `tests/test_flow_finish_gate.py`. |
| Harness | Claude/AGY (`scripts/flow-finish-gate.sh`, `scripts/antigravity-skill-sync.py`, `tests/test_antigravity_command_skills.py`, live AGY `flow-auto` pre-review block execution) and Codex bundled copy (`codex/skills/flow-auto/scripts/flow-finish-gate.sh`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`). |
| Driver | `/flow:auto`, delegated `auto.md` drivers (`codex`, `qwen`, `gemma`, `copilot`), `/agy:auto`, and generated AGY `flow-auto` verified by `test_auto_command_docs_require_pre_review_before_counter_model_review` (including negative mutations), `test_every_generated_gate_run_says_a_missing_verdict_line_means_it_did_not_run`, `check-driver-parity.py`, `check-doc-helper-flags.py`, and `check-claude-md-budget.py --commands`. |
| Coordination | Without kyle (default disposable fixtures) and with kyle (`kyle-lock` supervisor stub wrapping `--pre-review` in `test_pre_review_refuses_stale_default_authority_and_runs_in_worktree_runner_and_coordination`). |
| CI provider | Not covered locally; Woodpecker PR CI runs on the PR. |
| Project state | Adopted repos (`controls/census.md` + `docs/measurements/counter-model`), unadopted consumer repos with lookalike `scripts/check-negative-controls.py` (never executed), repos without `docs/measurements/counter-model`, and dangling `docs/measurements/counter-model` symlinks. |
| Toolchain version | Host Python 3.11 / bash / git; pinned Woodpecker image covered on PR CI. |
| Clone shape | Full clone with `origin/main`, single-branch repo without `origin/*` (`HEAD^` fallback), and `ci-shape-check` depth-1 / tree:0 lanes. |
| Run location | Invoked from CPP worktree root and from disposable `tmp_path` fixture repositories. |
| Gate target | CPP itself (`check-negative-controls.py --strict` across all 14 controls on `scripts/flow-finish-gate.sh`) and disposable consumer repos. |
| Wave role state | Not applicable (wave registry and roles unchanged). |
| CI shape identity | Non-root local (`ci-shape-check` local tier); real uid 0 pinned image not covered locally. |
| Source permissions | Explicit `umask 0022` in tests and skill sync mode checks. |
| Home and temporary paths | Private `0700` temporary `HOME` and gate-managed `TMPDIR` in `tests/test_flow_finish_gate.py` and `controls/counter-model-enrolment`. |
| Tool discovery | Host `PATH`, fallback lane (`FLOW_GATE_CPP_DIR=""`), and CPP runner lane (`_run_with_uv_stub`). |
| CI environment | Not covered locally (`CI` unset); Woodpecker CI runs on PR. |

## Changed-output readers

| Reader | Coverage |
|---|---|
| `.claude/commands/flow/auto.md` | Tested against real procedure contract and `test_every_claude_source_gate_run_carries_the_same_rule` (including missing-verdict STOP rule, pushed-head prerequisite, `skipped` exit-4 handling, code-fix re-review, and bare post-receipt gate). |
| `.claude/commands/agy/auto.md` | Tested against real procedure contract (`test_auto_command_docs_require_pre_review_before_counter_model_review`) and command word budget. |
| `templates/delegated-driver-core.md` and `.claude/commands/{codex,qwen,gemma,copilot}/auto.md` | Tested via `delegated-core-vendor.py check`, `test_auto_command_docs_require_pre_review_before_counter_model_review`, `test_delegated_post_child_guards.py`, and command word budget. |
| `lib/antigravity_commands.py` & generated `flow-auto/SKILL.md` | Tested via `antigravity-skill-sync.py --check`, `tests/test_antigravity_command_skills.py`, and live execution of the extracted AGY `--pre-review` block from a main checkout targeting a linked worktree. |
| `scripts/codex-skill-sync.py` & `tests/test_codex_skill_sync.py` | Tested against real output (`codex-skill-sync.py --check`, `GATE_SITES["flow-auto"] == 3`, `_gate_section_problems`, and `codex/skills/flow-auto/scripts/flow-finish-gate.sh --help`). |
| `tests/test_antigravity_codex_parity.py` & `controls/antigravity-skill-build/codex-baseline.json` | Tested against real output (`test_antigravity_codex_parity.py`). |
| `scripts/check-doc-helper-flags.py` | Tested against real output (`check-doc-helper-flags.py` verifies `--pre-review` in `scripts/flow-finish-gate.sh` usage header against all 143 docs). |
| `scripts/check-driver-parity.py` | Static helper/verb membership check across all drivers and generated mirrors (`DRIVER_PARITY: ok`). |
| `controls/counter-model-enrolment` & `.woodpecker.yml` (`--enrolment-only`) | Tested against real `scripts/flow-finish-gate.sh` output via `check-negative-controls.py --strict --control controls/counter-model-enrolment` and `controls/counter-model-enrolment-ci`, plus `test_dangling_receipt_dir_symlink_fails_closed_in_bare_and_enrolment_only`. |
| `tests/test_flow_finish_gate.py` | Tested directly against real `scripts/flow-finish-gate.sh` and real `scripts/check-negative-controls.py`. |
