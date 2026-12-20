# Lanes demonstrated - issue #2146

## Owner narrowing ruling (2026-12-20, Pass 4 -> Pass 5)

The owner ruled to narrow `#2146` before Pass 5: drop the custom `pre_review_negative_controls_check` discovery/execution loop from `scripts/flow-finish-gate.sh` (and its `bad-pre-review-failing-control` case) because both CPP (`Makefile:635`) and Kyle (`Makefile:689,766`) already run `negative-controls` inside `make verify`, which `flow-finish-gate.sh --pre-review` runs as part of the `finish` plan. All core `#2146` deliverables remain intact: `--pre-review` mode, exit-2 flag conflict guards, dangling `docs/measurements/counter-model` symlink guard, wiring `--pre-review` before counter-model review across all `auto.md` drivers + AGY `flow-auto` + Codex `flow-auto`, and `controls/counter-model-enrolment` coverage. `docs/flow-runs/issue-2146.md` remains byte-for-byte unchanged (`PLAN_RECORD_STABILITY: unchanged`).

## Demonstrated lanes

<!-- lanes-demonstrated run=d8a7ee1a1f8f4eda917654d682aa9937 plan=e70e77b38cb0ee03142ba6e68ce8d2b5b4ad3bb19716bd4eb451dade7b6c4dba -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`claude-power-pack-issue-2146-...`) and disposable `tmp_path` repos created via `lib.disposable_git.init_disposable_repository()` in `tests/test_flow_finish_gate.py::test_pre_review_coordination_and_linked_worktree`. |
| Harness | passed | Claude/AGY (`scripts/flow-finish-gate.sh`, `scripts/antigravity-skill-sync.py`, `tests/test_antigravity_command_skills.py`, live execution of extracted AGY `flow-auto` `--pre-review` block across valid/absent/conflicting `WT_PATH`/`FLOW_STATE_FILE` cases + live `.claude/commands/agy/auto.md` worktree block) and Codex standalone bundle (`codex/skills/flow-auto/reference.md` extracted command executed with `CPP_SKILL_DIR`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`). |
| Driver | passed | `/flow:auto`, delegated `auto.md` drivers (`codex`, `qwen`, `gemma`, `copilot`), `/agy:auto`, generated AGY `flow-auto`, and generated Codex `flow-auto` verified by `test_auto_command_docs_require_pre_review_before_counter_model_review` (executable fenced-block checks + 9 single-clause mutations), `check-driver-parity.py`, `check-doc-helper-flags.py`, and `check-claude-md-budget.py --commands`. |
| Coordination | passed | Without kyle (default disposable fixtures) and with kyle (`CPP_COORDINATION_ADMISSION_FILE=on` + `kyle-lock` supervisor stub witnessing `--pre-review` continuation AND lost-lease exit-12 refusal in `test_pre_review_coordination_and_linked_worktree`). |
| Project state | passed | Enrolled repos without receipt (pass `--pre-review`, fail bare gate), repos with passing vs failing `make verify` (including `make verify` running real `scripts/check-negative-controls.py --strict`), repos without `docs/measurements/counter-model`, and dangling `docs/measurements/counter-model` symlinks (`test_dangling_receipt_dir_symlink_fails_closed_in_bare_and_enrolment_only`). |
| Toolchain version | passed | Host Python 3.11 / bash / git / make / uv (guarded via `@requires_make`, `@requires_git`, `@requires_bash`, `shutil.which("uv")`); pinned Woodpecker image covered on PR CI. |
| Clone shape | passed | Full clone with `origin/main` and linked worktrees in `tests/test_flow_finish_gate.py`; `ci-shape-check` runs its existing depth-1 and depth-1-tree-0 manifest (note: `lib/ci_shape_check.py`'s root-receipt selector manifest does not include `tests/test_flow_finish_gate.py`). |
| Run location | passed | Disposable `tmp_path` fixture repos, linked worktrees, real CPP runner lane (`FLOW_GATE_CPP_DIR=ROOT`), and CPP worktree root (`check-negative-controls.py --strict` across all 14 controls on `scripts/flow-finish-gate.sh` plus full `flow-finish-gate.sh` before PR). |
| Gate target | passed | Disposable consumer repos (fallback and real `lib.cicd` runner lane `FLOW_GATE_CPP_DIR=ROOT` running `make verify` with real `scripts/check-negative-controls.py --strict`), plus CPP itself via all 14 controls registered on `scripts/flow-finish-gate.sh` and full `scripts/flow-finish-gate.sh`. |
| CI shape identity | not run | `lib/ci_shape_check.py`'s root-receipt selector manifest does not include `tests/test_flow_finish_gate.py` (modifying `SELECTORS` would invalidate `docs/measurements/ci-shape-check/root-receipt.json`); `ci-shape-check` verifies its existing non-root local tier while the new `--pre-review` tests run in standard pytest (`make test`/`make verify`). Real uid 0 pinned image not covered locally. |
| Source permissions | passed | Explicit `umask 0022` in `test_pre_review_runs_finish_plan_without_receipt_while_bare_gate_still_enforces` and skill sync mode checks (`0o022` and `0o002` in `tests/test_antigravity_codex_parity.py`). |
| Home and temporary paths | passed | Private `0700` temporary `HOME` and gate-managed `TMPDIR` in `tests/test_flow_finish_gate.py` and `controls/counter-model-enrolment`. |
| Tool discovery | passed | Host `PATH`, fallback lane (`FLOW_GATE_CPP_DIR=""`), real CPP runner lane (`FLOW_GATE_CPP_DIR=ROOT`), and standalone Codex bundle (`codex/skills/flow-auto/scripts/flow-finish-gate.sh`). |

## Changed-output readers (append-only addendum to approved plan)

| Reader | Coverage |
|---|---|
| `.claude/commands/flow/auto.md` | Tested against real procedure contract (`test_auto_command_docs_require_pre_review_before_counter_model_review` with executable-command, comment, echo, order, and single-clause mutations) and `test_every_claude_source_gate_run_carries_the_same_rule`. |
| `.claude/commands/agy/auto.md` | Tested against real procedure contract, command word budget, AND live execution of the extracted `cd -- "<WORKTREE>" && ~/.claude/scripts/flow-finish-gate.sh --pre-review` block from a green main checkout with a failing linked worktree. |
| `templates/delegated-driver-core.md` and `.claude/commands/{codex,qwen,gemma,copilot}/auto.md` | Tested via `delegated-core-vendor.py check`, `test_auto_command_docs_require_pre_review_before_counter_model_review` (Step 5 pre-review + Step 6 post-receipt bare gate), `test_delegated_post_child_guards.py`, and command word budget. |
| `.claude/commands/flow/finish.md` & `.claude/commands/flow/merge.md` | Reader unchanged - invoke bare `flow-finish-gate.sh` without `--pre-review`; verified unchanged by `test_every_claude_source_gate_run_carries_the_same_rule` and `GATE_SITES`. |
| `lib/antigravity_commands.py` & generated AGY `flow-auto/SKILL.md` | Tested via `antigravity-skill-sync.py --check`, `tests/test_antigravity_command_skills.py`, and live execution of the extracted AGY `--pre-review` block with real `scripts/flow-finish-gate.sh` across valid-state, absent-state, direct conflicting `WT_PATH`, and unsafe `FLOW_STATE_FILE` cases. |
| `scripts/codex-skill-sync.py`, generated Codex `flow-auto`, & `tests/test_codex_skill_sync.py` | Tested against real output (`codex-skill-sync.py --check`, `GATE_SITES["flow-auto"] == 3`, `_gate_section_problems`, and live standalone execution of the extracted `codex/skills/flow-auto/reference.md` `--pre-review` command with `CPP_SKILL_DIR`). |
| `tests/test_antigravity_codex_parity.py` & `controls/antigravity-skill-build/codex-baseline.json` | Tested against real output (`test_antigravity_codex_parity.py` verifying every attributed digest delta). |
| `scripts/check-doc-helper-flags.py` | Tested against real output (`check-doc-helper-flags.py` verifies `--pre-review` in `scripts/flow-finish-gate.sh` usage header against all 143 docs). |
| `scripts/check-driver-parity.py` | Static helper/verb membership check across all drivers and generated mirrors (`DRIVER_PARITY: ok`). |
| `lib/cicd/enrolment.py` (generated GitHub Actions & Woodpecker bootstraps) | Tested against real `--enrolment-only` dangling-symlink output (`status=1`, single `FLOW_FINISH_GATE: fail (counter-model line unknown)` line) in `test_dangling_receipt_dir_symlink_fails_closed_in_bare_and_enrolment_only`. |
| `.woodpecker.yml` (`--enrolment-only`) | Reader unchanged; invokes `flow-finish-gate.sh --enrolment-only` covered by `controls/counter-model-enrolment-ci` and `test_dangling_receipt_dir_symlink_fails_closed_in_bare_and_enrolment_only`. |
| `controls/counter-model-enrolment` | Tested against real `scripts/flow-finish-gate.sh` output via `check-negative-controls.py --strict` including `good-pre-review-not-enforced` and `bad-dangling-receipt-dir-symlink`. |
| `controls/counter-model-enrolment-ci` | Tested against real `scripts/flow-finish-gate.sh` output via `check-negative-controls.py --strict`. |
| `controls/counter-model-enrolment-selection` | Tested against real `scripts/flow-finish-gate.sh` output via `check-negative-controls.py --strict`. |
| `tests/test_flow_finish_gate.py` | Tested directly against real `scripts/flow-finish-gate.sh`, real `lib.cicd` runner (`FLOW_GATE_CPP_DIR=ROOT`), and real `scripts/check-negative-controls.py --strict` invoked through `make verify`. |
