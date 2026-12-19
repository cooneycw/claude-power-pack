# Lanes demonstrated - issue #2146

## Demonstrated lanes

| Lane | Evidence |
|---|---|
| Checkout | Linked worktree (`claude-power-pack-issue-2146-...`) and disposable `tmp_path` repos including linked-worktree fixtures in `tests/test_flow_finish_gate.py`. |
| Harness | Claude/AGY (`scripts/flow-finish-gate.sh`, `scripts/antigravity-skill-sync.py`, `tests/test_antigravity_command_skills.py`, live execution of extracted AGY `flow-auto` `--pre-review` block with real `flow-finish-gate.sh` across passing, blind, and absent-state cases) and Codex standalone bundle (`codex/skills/flow-auto/scripts/flow-finish-gate.sh` executed live with `FLOW_GATE_CPP_DIR=""` against passing and blind controls, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`). |
| Driver | `/flow:auto`, delegated `auto.md` drivers (`codex`, `qwen`, `gemma`, `copilot`), `/agy:auto`, and generated AGY `flow-auto` verified by `test_auto_command_docs_require_pre_review_before_counter_model_review` (including single-clause mutations), `test_every_generated_gate_run_says_a_missing_verdict_line_means_it_did_not_run`, `check-driver-parity.py`, `check-doc-helper-flags.py`, and `check-claude-md-budget.py --commands`. |
| Coordination | Without kyle (default disposable fixtures) and with kyle (active `CPP_COORDINATION_ADMISSION_FILE` containing `on\n` + `kyle-lock` supervisor stub witnessing `--pre-review` continuation AND lost-lease exit-12 refusal). |
| CI provider | Not covered locally; Woodpecker PR CI runs on the PR. |
| Project state | Base-adopted repos (`controls/census.md` in base commit), unadopted repos attempting self-adoption in an unreviewed branch (never executed), unadopted consumers with an unrelated `controls` symlink (`not-applicable`), adopted repos deleting `controls/census.md` or `control.json` (fail closed), repos without `docs/measurements/counter-model`, and dangling `docs/measurements/counter-model` symlinks. |
| Toolchain version | Host Python 3.11 / bash / git / make (with `@requires_make` guards); pinned Woodpecker image covered on PR CI. |
| Clone shape | Full clone with `origin/main`, single-branch repo without `origin/*` (`HEAD^` fallback), shallow `--depth 1` clone with unavailable merge-base (fail closed), plus `ci-shape-check` depth-1 / tree:0 qualification. |
| Run location | Invoked from disposable `tmp_path` fixture repos and linked worktrees; CPP-root negative controls exercised directly via `check-negative-controls.py --strict` across all 14 controls registered on `scripts/flow-finish-gate.sh` (full CPP finish gate run separately before PR). |
| Gate target | Disposable adopted/unadopted consumer repos and all 14 CPP controls registered on `scripts/flow-finish-gate.sh` (plus shared support directory and unregistered fixture directory resolution). |
| Wave role state | Not applicable (wave registry and roles unchanged). |
| CI shape identity | Non-root local (`ci-shape-check` local tier); real uid 0 pinned image not covered locally. |
| Source permissions | Explicit `umask 0022` in tests and skill sync mode checks (`0o022` and `0o002` parity tests). |
| Home and temporary paths | Private `0700` temporary `HOME` and gate-managed `TMPDIR` in `tests/test_flow_finish_gate.py` and `controls/counter-model-enrolment`. |
| Tool discovery | Host `PATH`, fallback lane (`FLOW_GATE_CPP_DIR=""`), and standalone Codex bundle (`check-negative-controls.py` + `instrument-census-check.py` sibling pair). |
| CI environment | Not covered locally (`CI` unset); Woodpecker CI runs on PR. |

## Changed-output readers (append-only addendum to approved plan)

| Reader | Coverage |
|---|---|
| `.claude/commands/flow/auto.md` | Tested against real procedure contract (`test_auto_command_docs_require_pre_review_before_counter_model_review` with single-clause mutations) and `test_every_claude_source_gate_run_carries_the_same_rule`. |
| `.claude/commands/agy/auto.md` | Tested against real procedure contract and command word budget. |
| `templates/delegated-driver-core.md` and `.claude/commands/{codex,qwen,gemma,copilot}/auto.md` | Tested via `delegated-core-vendor.py check`, `test_auto_command_docs_require_pre_review_before_counter_model_review` (Step 5 pre-review + Step 6 post-receipt bare gate), `test_delegated_post_child_guards.py`, and command word budget. |
| `.claude/commands/flow/finish.md` & `.claude/commands/flow/merge.md` | Reader unchanged - invoke bare `flow-finish-gate.sh` without `--pre-review`; verified unchanged by `test_every_claude_source_gate_run_carries_the_same_rule` and `GATE_SITES`. |
| `lib/antigravity_commands.py` & generated AGY `flow-auto/SKILL.md` | Tested via `antigravity-skill-sync.py --check`, `tests/test_antigravity_command_skills.py`, and live execution of the extracted AGY `--pre-review` block with the real `scripts/flow-finish-gate.sh` across passing, blind, and absent-state cases. |
| `scripts/codex-skill-sync.py`, generated Codex `flow-auto`, & `tests/test_codex_skill_sync.py` | Tested against real output (`codex-skill-sync.py --check`, `GATE_SITES["flow-auto"] == 3`, `_gate_section_problems`, and live standalone execution of `codex/skills/flow-auto/scripts/flow-finish-gate.sh --pre-review` against passing and blind controls). |
| `tests/test_antigravity_codex_parity.py` & `controls/antigravity-skill-build/codex-baseline.json` | Tested against real output (`test_antigravity_codex_parity.py`, attributing both `check-negative-controls.py` and `instrument-census-check.py` bundles). |
| `scripts/check-doc-helper-flags.py` | Tested against real output (`check-doc-helper-flags.py` verifies `--pre-review` in `scripts/flow-finish-gate.sh` usage header against all 143 docs). |
| `scripts/check-driver-parity.py` | Static helper/verb membership check across all drivers and generated mirrors (`DRIVER_PARITY: ok`). |
| `controls/counter-model-enrolment`, `controls/counter-model-enrolment-ci`, & `.woodpecker.yml` (`--enrolment-only`) | Tested against real `scripts/flow-finish-gate.sh` output via `check-negative-controls.py --strict` on both controls plus `test_dangling_receipt_dir_symlink_fails_closed_in_bare_and_enrolment_only`. |
| `tests/test_flow_finish_gate.py` | Tested directly against real `scripts/flow-finish-gate.sh`, real `scripts/check-negative-controls.py`, and real `scripts/counter-model-receipt.py prepare-default-ref`. |
