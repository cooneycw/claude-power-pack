<!-- lanes-demonstrated run=aae03eb96ea4463080fae6c5c5221d83 plan=e0e54ba6fb024121c758b3fc7c1d64e6f2132f16b5575a50af904c022690f722 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked git worktree (`issue-2011-cpp-update-release-tags`) plus real temporary bare/clone fixtures in `tests/test_cpp_checkout_freshness.py` (30 passed) and `tests/test_cpp_update_self_check.py` (11 passed) |
| Coordination | passed | Standalone CPP verified via targeted pytest (146 passed across 6 test files + 99 AGY skill tests) and `controls/cpp-checkout-freshness` negative control; downstream release-builder pin read is outside this repo |
| CI provider | not run | PR not yet pushed; Woodpecker CI runs after peer review and authorized finish gate |
| Toolchain version | passed | Host installed `bash`, `git`, `shellcheck`, `uv`, `ruff`, and Python 3.11.16 (`pytest` 9.1.1) all passed targeted checks; CI pinned toolchain runs on PR |
| Clone shape | passed | Full clone with side-branch tags (`test_a_side_branch_release_tag_arrives_even_when_main_is_current`, `test_annotated_release_tag_on_side_branch_resolves_to_commit`) and shallow depth-1 clone (`test_a_shallow_clone_is_unknown_not_a_false_divergence`) passed |
| Run location | passed | Invoked both from the CPP worktree root (`scripts/cpp-checkout-freshness.sh`) and against external temporary clones via `--path` in `tests/test_cpp_checkout_freshness.py` and `controls/cpp-checkout-freshness/run-case.sh` |
| Gate target | not run | Targeted CPP checks passed (`shellcheck`, `ruff`, 146 targeted pytest tests, 99 AGY skill tests, `command-docs-budget-check`, `codex-skills-check`, `check-negative-controls.py --strict`); full `flow-finish-gate.sh` deferred until post-review serialization slot |
| Source permissions | passed | Read-only `.git` (`test_a_read_only_checkout_reads_unknown_not_a_stale_count`), unwritable `refs/tags` (`test_unwritable_refs_tags_reports_checkout_not_writable`), and ref-lock failure (`test_a_ref_the_fetch_cannot_update_reads_unknown_for_any_uid`) passed |
| Home and temporary paths | passed | `tmp_path` and `mktemp -d` fixtures with inherited `GIT_*` stripped (`test_an_inherited_git_dir_does_not_redirect_the_measurement` and `controls/cpp-checkout-freshness/run-case.sh`) passed |
| Tool discovery | passed | Minimal PATH without `timeout` (`test_a_host_without_timeout_still_measures` and `tests/test_host_tooling_regressions.py::test_checkout_freshness_ssh_without_timeout`) passed |
