# Lanes demonstrated - issue #2161

<!-- lanes-demonstrated run=836beede79bc44ffb275a4b883b9b4da plan=88680f5e39b5f76822778fc7a72c2711ca9feaa8bcb3c37667aaf281ead96dfb -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | `tests/test_template_enrolment.py`, `tests/test_enrolment_main_provenance.py`, and `controls/pinned-enrolment-default-ref` executed real detached single-ref consumer checkouts in temporary repos from the `#2161` linked worktree. |
| CI provider | passed | Executed the actual `woodpecker_step()` emitter (with `$$` expansion) across post-#2147, pre-#2147, non-`main` `release`, stale-default-ref, and fetch-failure cases; all existing GitHub Actions enrolment tests remained green. |
| Project state | passed | Exercised adopted post-#2147 and pre-#2147 pinned consumers, stale `refs/remotes/origin/main` after upstream merge, non-`main` `release` default branch, and unadopted states (absent `refs/remotes/origin/<default>`, unreachable `origin`). |
| Clone shape | passed | Exercised detached `depth: 0` single-ref PR checkouts (`refs/pull/12/head` without `refs/remotes/origin/<default>`) and `depth: 1` shallow detached PR checkouts through the full rendered Woodpecker pipeline; `depth-1` with `filter=tree:0` covered by `ci-shape-check.py`. |
| Run location | passed | Executed bootstrap from consumer checkout cwd invoking isolated `$cpp_tmp` helpers in `/tmp`; CPP root covered by existing repo tests. |
| Gate target | passed | `test_woodpecker_prepare_default_ref_never_imports_consumer_modules` planted hostile `json.py` in consumer cwd and proved `PYTHONPATH='' PYTHONNOUSERSITE=1 python3 -I` never executed consumer code. |
| Tool discovery | passed | Exercised real `git`, `bash`, `timeout`, `sed`, `head`, `grep`, `mktemp`, `sleep`, and `python3` under `shutil.which` skip guards. |
| CI environment | passed | Exercised Woodpecker `CI_PIPELINE_EVENT=pull_request`, `CI_COMMIT_SOURCE_BRANCH`, `CI_COMMIT_PULL_REQUEST`, `CI_REPO`, `CI_FORGE_TYPE`, and `CI_FORGE_URL` directly (with `CPP_PR_*` unset). |

## Changed-output readers

| Reader | Disposition / Coverage |
|---|---|
| `lib/cicd/pipeline.py` (`generate_woodpecker`, `generate_github_actions`) | Tested against real output - `tests/test_template_enrolment.py` and `tests/test_enrolment_main_provenance.py` render full provider YAML and execute the emitted bootstrap. |
| `lib/cicd/checks.py` (`derive_required_checks`) | Tested against real output - `tests/test_template_enrolment.py` feeds generated YAML into `derive_required_checks`. |
| `scripts/flow-finish-gate.sh` & `scripts/counter-model-receipt.py` (`enrolment`) | Tested against real output - `tests/test_template_enrolment.py` and `controls/pinned-enrolment-default-ref` execute real `prepare-default-ref --fetch` followed by real `flow-finish-gate.sh --enrolment-only` and `counter-model-receipt.py`. |
| `scripts/check-negative-controls.py` & `controls/census.md` (`instrument-census-check.py`) | Tested against real output - `check-negative-controls.py --strict --verify-provenance --control controls/pinned-enrolment-default-ref` and `instrument-census-check.py` both pass. |
