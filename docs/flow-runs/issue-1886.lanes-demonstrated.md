<!-- lanes-demonstrated run=95b62bb472c14bc5beca71351369a5b7 plan=e807e16bbce875bc72fcd75c25178b4fd77a10343d468fc0ec5ac4d817ce983c -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated main-checkout fixture repos: `tests/test_counter_model_agy.py` and `controls/counter-model-agy` create fixture git repos and ran from the linked worktree at `820ffa76` |
| Driver | passed | delegated drivers (AGY, Claude, and Codex runtime-evidence adapters in both roles): `tests/test_counter_model_agy.py` (15 passed, including PYTHONOPTIMIZE=1 and real enrolment exit 10), `controls/counter-model-agy --strict` (8/8 cases, 6/6 blind anchor misses, PASS), and live read-only dry-run resolving `agy/gemini-4-neon-high` + `codex/gpt-6.3-astra` at `820ffa76`; `/flow:auto` not tested directly |
| Run location | passed | invoked from the cpp root (`pytest`, `check-negative-controls.py --strict`) and from another directory (isolated temp repos outside checkout in `tests/test_counter_model_agy.py` and `controls/counter-model-agy/run-case.py`) at `820ffa76` |
| Home and temporary paths | passed | home-account redaction, conversation-id traversal/separator refusal (`test_agy_conversation_id_rejects_traversal_and_path_separators`), symlink escape refusal (`test_agy_conversation_rejects_symlink_escape`), and temp brain directories in `tests/test_counter_model_agy.py` and `controls/counter-model-agy` at `820ffa76` |

<!-- lanes-demonstrated run=cec986cea27c436590e72004a4b0223f plan=f91cf63b34d81b60062bdaebd3d63e239ff90d5949ab2f18f562f699341b628a -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated fixture repos in `tests/test_codex_review_run.py` (`repair-copy`) and `tests/test_template_enrolment.py` |
| Run location | passed | invoked from the cpp root (`pytest`, `check-host-account-paths.py`, `check-negative-controls.py --strict`) and from isolated temp directories (`tests/test_helper_exit_line.py`, `tests/test_template_enrolment.py`) |
| Gate target | passed | cpp itself (`make verify` / `flow-finish-gate.sh`) and a consumer with its own interpreter and path (`tests/test_template_enrolment.py::test_real_trusted_checker_checks_consumer_ancestry`) |
| Home and temporary paths | passed | home-account redaction (`test_home_redaction_covers_extra_adapter_evidence_and_source_fields`) and `scripts/check-host-account-paths.py --root .` (6,033 files, 0 findings) |
