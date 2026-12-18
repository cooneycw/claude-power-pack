# Lanes demonstrated - issue #2137

<!-- lanes-demonstrated run=07d6a171ad094b30b973656286e13eb6 plan=e5fbcddccc509f8b1aad65cf16a705ddbdf1548ea5d63c1404cc452d44dd416e -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised both disposable `tmp_path` Git checkouts and a linked Git worktree (`git worktree add`, `test_write_refuses_full_scope_on_delta_base_and_accepts_same_review_on_default_base`), plus live worktree execution of `controls/counter-model-delta-base`; main checkout not covered separately. |
| Harness | passed | Direct CLI execution of `scripts/counter-model-receipt.py` and `scripts/flow-finish-gate.sh` with AGY + Codex runtime transcripts and gateway packets (`test_counter_model_delta_base.py`, `test_copilot.py`, `controls/counter-model-delta-base`), plus Codex skill mirror byte parity (`test_antigravity_codex_parity.py`); installed `~/.claude/scripts` copy not exercised separately until post-merge refresh. |
| Driver | passed | Exercised direct receipt writer/validator/renderer/enrolment CLI, `scripts/flow-finish-gate.sh --enrolment-only`, and `scripts/copilot-run.py code-review` -> `counter-model-receipt.py write` (`test_copilot.py`); Markdown driver prose relay in `/flow:auto` not re-executed end-to-end inside the unit suite. |
| Project state | passed | Exercised receipts with `review_delta` (`true`, `false`, non-boolean `"false"`/`0`/`1`/`null`, and deleted/historical omission), repositories with `main` vs non-`main` (`develop`) defaults, competing conventional refs (`origin/develop` + retained `origin/main`), stale `origin/HEAD` against a local bare `origin`, and missing default-branch refs (fail-closed). |
| Toolchain version | passed | Host Python 3.11, Git, Bash, `ruff`, and `mypy` verified all modified and added files. |
| Clone shape | passed | Full clone history with remote-tracking and local refs exercised in `test_counter_model_delta_base.py` and `controls/counter-model-delta-base`; `codex-review-run.sh` runs `ci-shape-check` (`depth-1` and `depth-1-tree-0` profiles over `ci_shape_check.py`'s fixed selector set, which does not include `test_counter_model_delta_base.py`). |
| Run location | passed | Exercised `check-negative-controls.py` from the CPP root and `validate --required` / `enrolment --root` from an external working directory (`cwd=tmp_path` outside `fx.repo`) as well as inside `fx.repo` and `linked-wt`. |
| Gate target | passed | Exercised on CPP itself via `check-negative-controls.py --verify-provenance --control controls/counter-model-delta-base` (`PASS`, `compared=1` against `8770aa8f`) and writer-bypass discrimination test (`test_negative_control_rejects_writer_that_emits_forbidden_receipt_even_if_validator_refuses`). |
| CI shape identity | passed | Non-root local `ci-shape-check` qualification ran during `codex-review-run.sh` over `ci_shape_check.py`'s fixed selector set. |
| Source permissions | passed | Executed under `umask 0022` and verified mode-independent parity checks (`test_antigravity_codex_parity.py`); receipt guard logic reads Git refs/objects rather than file permission bits. |
| Home and temporary paths | passed | Isolated `HOME`, `TMPDIR`, `AGY_BRAIN_DIR`, `CODEX_SESSIONS`, and `lib.disposable_git` environments verified immune to inherited `GIT_DIR`, `GIT_INDEX_FILE`, and `GIT_WORK_TREE` (`test_fixture_and_control_ignore_inherited_git_dir_and_index_env`). |
| Tool discovery | passed | Real `git`, `bash`, and Python interpreter on `PATH` exercised across unit tests and negative control cases. |

## Readers of the changed output

Reader search: `grep -rn "reviewed_artifact\|_git_artifact\|enrolment" scripts/ lib/ tests/ .claude/commands/`.

| Reader | Answer |
|---|---|
| Reader: `scripts/copilot-run.py` | tested against real output - `test_actual_launcher_output_feeds_receipt_writer_and_validator` in `tests/test_copilot.py` exercises `copilot-run.py code-review` -> `counter-model-receipt.py write` and `validate --required` on both default (`review_delta=False`, accepted) and delta (`review_delta=True`, refused for `scope=full`) bases |
| Reader: `scripts/counter-model-receipt.py` (`validate`, `required_review_problems`, `evaluate_enrolment`, `render_receipt`) | tested against real output - `test_counter_model_delta_base.py` and `controls/counter-model-delta-base` exercise `write`, `validate` (plain and `--required`), `render --required`, and `enrolment` (`gate` and `enrolment` modes) on honest receipts and `true` / `false` / deleted / non-boolean forgeries |
| Reader: `scripts/flow-finish-gate.sh` | tested against real output - `test_delta_receipt_refuses_true_false_missing_and_non_boolean_forgeries_across_all_readers` executes `bash scripts/flow-finish-gate.sh --enrolment-only` against a forged `review_delta=False` delta-base receipt and verifies `FLOW_FINISH_GATE: fail (counter-model line unknown)` (exit 1) |
| Reader: `scripts/review-yield-report.py` | reader unchanged - reads `reviewed_artifact.report_record` only |
| Reader: `tests/test_counter_model_adapter.py` | updated and tested against real output - asserts `reviewed_artifact.review_delta is False` on default-base `ran` scenarios while preserving byte-for-byte comparison against committed pre-extraction `#1929` golden fixtures (planned post-review reader update) |
| Reader: `.claude/commands/{flow,agy,codex,qwen,gemma,copilot}/auto.md` | reader unchanged - command documents already pass `--scope` from `review_effective_scope()` (`unverified` on `--since` passes, `#2136`) and `--review-base "$CODEX_REVIEW_BASE"` to `counter-model-receipt.py write`, which `#2137` now enforces mechanically |
