# Lanes demonstrated - issue #2196

<!-- lanes-demonstrated run=0673bd7f05df4493acb42aa4fb317dc4 plan=a13efea9794e5cd92bcc81848c730cdddd513a34a01d9e8d00f98a981514ff70 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | `tests/test_agy_run.py` (220 passed): both linked worktree (`_linked_pair`, `test_sibling_worktree_commit_during_agy_run_completes_and_fingerprints_match`, `test_agy_linked_worktree_accepts_the_main_checkout_working_as_a_sibling`) and main checkout (`test_agy_main_checkout_layout_accepts_sibling_work_and_refuses_its_own_changes`, `test_agy_main_checkout_review_accepts_real_sibling_push_and_fetch`, `test_agy_main_checkout_private_state_stays_bound`). |
| Harness | passed | `tests/test_flow_helpers_install.py` (Claude install of `agy_run.py` + `MANIFEST`), `umask 022 && make codex-skills-check` (80 skills in sync), `controls/antigravity-skill-build --strict` (`PASS`). |
| CI provider | not run | Woodpecker PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) runs after push. |
| Clone shape | passed | Full clone + real `git clone --depth=1` shallow test (`test_agy_shallow_clone_accepts_sibling_commit_and_refuses_owned_edit`) + `CI_SHAPE: GOOD` (`depth-1` and `depth-1-tree-0`, `534s` at `2bc543c5`); Woodpecker `ci-shape` runs on push. |
| Run location | passed | `tests/test_agy_run.py` exercises `agy_run` against disposable temp repos outside the CPP checkout, including real `scripts/agy-run.py` subprocess execution from an external working directory (`test_agy_cli_entrypoint_from_external_cwd_accepts_sibling_and_refuses_owned_mutation`); static checks and negative controls run from CPP worktree root. |
| Source permissions | passed | `umask 022` enforced for `make codex-skills`, `attribute-input-delta.py` (verified canonical `0o644`/`0o755` modes), and `controls/antigravity-skill-build`; `umask 000` runs on Woodpecker `ci-shape`. |
| Home and temporary paths | passed | `tests/test_agy_run.py` re-ran private HOME and symlink/checkout-interior `TMPDIR` refusal tests. |
| CI environment | not run | `CI` unset locally; `CI=true` runs on Woodpecker PR pipeline. |
| CI shape identity | not run | Demonstrated by the PR pipeline, recorded in the PR body. |
| Reader: scripts/agy-run.py (ask, code-review, status, exec) | passed | `tests/test_agy_run.py` end-to-end library + real CLI subprocess (`test_agy_cli_entrypoint_from_external_cwd_accepts_sibling_and_refuses_owned_mutation`, exit 0 on sibling commit, exit 3 on owned mutation) + `controls/agy-run --strict` (`PASS`, all 32 GOOD/BAD cases and 26 anchors). |
| Reader: scripts/flow-helpers-install.sh and scripts/codex-skill-sync.py (`lib/agy_run.MANIFEST.sha256` & `codex-baseline.json`) | passed | `tests/test_flow_helpers_install.py`, `make codex-skills-check`, and `controls/antigravity-skill-build --strict` (`PASS`). |
| Reader: tests/test_agy_version_single_source.py & tests/test_test_binary_guards.py | passed | `tests/test_agy_version_single_source.py` + `tests/test_test_binary_guards.py` + `tests/test_flow_helpers_install.py` (`271 passed in 65.22s`); `make binary-guards-check` ok. |
