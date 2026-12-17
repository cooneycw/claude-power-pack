# Lanes demonstrated - issue #2137

<!-- lanes-demonstrated run=07d6a171ad094b30b973656286e13eb6 plan=e5fbcddccc509f8b1aad65cf16a705ddbdf1548ea5d63c1404cc452d44dd416e -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised in the linked worktree `claude-power-pack-issue-2137-receipt-refuse-delta-full-scope` and disposable `tmp_path` git repositories (`test_counter_model_delta_base.py`, `controls/counter-model-delta-base`). |
| Harness | passed | Direct CLI and AGY + Codex runtime transcripts exercised in `test_counter_model_delta_base.py` and `controls/counter-model-delta-base`; Codex skill mirror parity verified in `test_antigravity_codex_parity.py`. |
| Driver | passed | Counter-model receipt writer, `validate --required`, and `enrolment --mode gate` verified across delta and default-branch review bases. |
| Project state | passed | Exercised repositories and receipts with `review_delta` recorded (True and False) vs pre-#2137 historical receipts without `review_delta`, plus repos missing default-branch refs (fail-closed refusal). |
| Toolchain version | passed | Host Python 3.11, Git, `ruff`, and `mypy` verified all modified and added files. |
| Clone shape | passed | Full clone with `origin/main` and feature branch commits exercised in unit and control suites; `ci-shape-check` runs `depth-1` and `depth-1-tree-0` clone lanes during review. |
| Run location | passed | Invoked from the CPP root (`check-negative-controls.py`) and from another directory (`cwd=fx.repo` inside `tmp_path`). |
| Gate target | passed | Exercised on CPP itself (`check-negative-controls.py --verify-provenance --control controls/counter-model-delta-base` `PASS`, `compared=1` against `8770aa8f`). |
| CI shape identity | passed | Non-root local `ci-shape-check` runs during review. |
| Source permissions | passed | Executed under `umask 0022` and `0002` parity checks. |
| Home and temporary paths | passed | Private `tmp_path` `HOME`, `TMPDIR`, `AGY_BRAIN_DIR`, and `CODEX_SESSIONS` directories exercised in `test_counter_model_delta_base.py` and `controls/counter-model-delta-base`. |
| Tool discovery | passed | Real `git` and Python interpreter on `PATH` exercised across all cases. |

## Readers of the changed output

Reader search: `grep -rn "reviewed_artifact\|_git_artifact" scripts/ lib/ tests/`.

| Reader | Answer |
|---|---|
| Reader: `scripts/copilot-run.py` | reader unchanged - calls `helper._git_artifact(args.base, before["head"])` and stores the returned dict in `packet["reviewed_artifact"]`, matching `_gateway_artifact_binding` |
| Reader: `scripts/counter-model-receipt.py` (`validate` & `evaluate_enrolment`) | tested against real output - `test_counter_model_delta_base.py` and `controls/counter-model-delta-base` exercise `write`, `validate --required`, and `enrolment --mode gate` on real and forged delta-base receipts |
| Reader: `scripts/review-yield-report.py` | reader unchanged - reads `reviewed_artifact.report_record` only |
