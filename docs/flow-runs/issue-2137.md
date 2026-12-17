# Flow run record - issue #2137

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=07d6a171ad094b30b973656286e13eb6 -->
## Run 1

- Run-id:            07d6a171ad094b30b973656286e13eb6
- Run-start:         6221a709d677681361bd4fc0aec6bcd175559d22
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (session authorization for CPP AGY wave #2115/#2117/#2109/#2137/#2138, 2026-12-17)
- Recorded at:       2026-12-17T16:51:00Z

### Section B evidence
none - verified at 6221a709: `_git_artifact` in `scripts/counter-model-receipt.py` computes `merge_base` against `--review-base` rather than the default branch, so `write --scope full --review-base <delta_sha>` succeeds with exit 0 and writes a full-scope receipt for a delta (`--since`) pass.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - add `_default_branch_merge_base()` and record boolean `review_delta` (`merge_base != default_merge_base`) in `_git_artifact`, add `_delta_scope_problems()` enforced in both `validate()` and `required_review_problems()` (preserving historical receipts without `review_delta` and `review-patch`'s `require_default_branch=False`), and register `#: NEGATIVE-CONTROL: controls/counter-model-delta-base`
2. `controls/counter-model-delta-base/control.json` - register committed negative control against historical `8770aa8ffff741703758c88a23aee6ebfbe76f36` anchor with `good-default-base-full-scope`, `good-delta-base-honest-skip`, and `bad-delta-base-full-scope` cases
3. `controls/counter-model-delta-base/run-case.py` - execute real `counter-model-receipt.py write`, `validate --required`, and `enrolment --mode gate` across delta vs default-branch review bases on an isolated two-commit feature branch
4. `controls/counter-model-delta-base/anchors/pre-2137-counter-model-receipt.py` - historical pre-#2137 `scripts/counter-model-receipt.py` anchor from `8770aa8ffff741703758c88a23aee6ebfbe76f36`
5. `controls/counter-model-delta-base/cases/good-default-base-full-scope/case.json` - positive full-scope review bound to `origin/main`
6. `controls/counter-model-delta-base/cases/good-delta-base-honest-skip/case.json` - positive delta-base review with `--scope unverified` and honest skip reason
7. `controls/counter-model-delta-base/cases/bad-delta-base-full-scope/case.json` - negative delta-base review claiming `--scope full`
8. `controls/antigravity-skill-build/codex-baseline.json` - re-attribute bundled `scripts/counter-model-receipt.py` and `SHA256SUMS` digests in Codex skills
9. `tests/test_counter_model_delta_base.py` - regression tests for plain and `--required` delta-base `scope: full` refusal, re-bound `origin/main` acceptance on the identical review, forged `scope: full` and non-boolean `review_delta` refusals in `validate --required` and `enrolment`, historical receipt compatibility, and fail-closed missing default-branch refusal
10. `docs/flow-runs/issue-2137.lanes-demonstrated.md` - demonstrated lanes and changed-output readers table

### Lanes for this change

Reader search: `grep -rn "reviewed_artifact\|_git_artifact" scripts/ lib/ tests/` (positive hits: `scripts/copilot-run.py`, `scripts/counter-model-receipt.py` `validate`/`required_review_problems`/`evaluate_enrolment`/`render_receipt`, `scripts/review-yield-report.py`).

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree (`claude-power-pack-issue-2137-receipt-refuse-delta-full-scope`) and disposable `tmp_path` git repositories; main checkout not covered separately |
| Harness | will test - Claude install (`scripts/counter-model-receipt.py` invoked directly and with AGY + Codex runtime transcripts); Codex install tested via `test_antigravity_codex_parity.py` |
| Driver | will test - `/flow:auto` (counter-model receipt writer, validator, and enrolment gate); delegated drivers not covered separately (`copilot-run.py` calls `_git_artifact` with identical shape) |
| Coordination | not applicable - no `kyle-lock` coordination change |
| CI provider | not covered - local verification until PR Woodpecker CI |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not (receipts with `review_delta` recorded vs pre-#2137 historical receipts without `review_delta`, and repos with vs without default-branch refs) |
| Toolchain version | will test - host installed Python 3.11 / Git; CI's pinned uv and Python not covered until PR CI |
| Clone shape | will test - a full clone with all refs; `depth-1` and `depth-1` with `filter=tree:0` covered by `ci-shape-check` |
| Run location | will test - invoked from the CPP root and from another directory (`tmp_path` fixture repositories) |
| Gate target | will test - CPP itself (`check-negative-controls.py --verify-provenance`); external consumer targets not covered |
| Wave role state | not applicable - wave registry and roles unchanged |
| CI shape identity | will test - non-root local (`ci-shape-check` local tier); real uid 0 pinned image not covered locally |
| Source permissions | will test - ordinary umask (`0022`) and `0002` parity test |
| Home and temporary paths | will test - private temporary `HOME`, `TMPDIR`, `AGY_BRAIN_DIR`, and `CODEX_SESSIONS` directories |
| Tool discovery | will test - host `PATH` with real `git` and Python interpreter |
| CI environment | not covered - local runs have `CI` unset; Woodpecker CI runs on PR |
| Reader: `scripts/copilot-run.py` | reader unchanged - calls `helper._git_artifact(args.base, before["head"])` and copies the returned `artifact` dict verbatim into `packet["reviewed_artifact"]`, matching `_gateway_artifact_binding`'s key-by-key check |
| Reader: `scripts/counter-model-receipt.py` (`validate` & `evaluate_enrolment`) | tested against real output - `test_counter_model_delta_base.py` and `controls/counter-model-delta-base` run real `write`, `validate --required`, and `enrolment --mode gate` against emitted and forged receipts |
| Reader: `scripts/review-yield-report.py` | reader unchanged - reads `reviewed_artifact.report_record` and ignores `review_delta` |
