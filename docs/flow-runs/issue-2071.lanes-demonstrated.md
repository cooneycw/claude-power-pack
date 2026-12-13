<!-- lanes-demonstrated run=2d4ade02b1614835983d958996654289 plan=d8eb7f12f8b79d43819a57f341e0acea6ef7508e5a51afeb29221630b0da5c58 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and fixture main checkout: `tests/test_agy_run.py` creates a fixture main git repo and ran from the linked `#2071` worktree (`80 passed` across `tests/test_agy_run.py` and `tests/test_antigravity_skill_sync.py` at `0daeabc4`) |
| Driver | passed | runner and adapter tests: `tests/test_agy_run.py::test_auto_update_disabled_in_version_probe_and_model_call` (`missing`, `false`, `true`) and `test_child_env_is_an_allowlist_injected_credentials_do_not_reach_agy` (both `version-record.json` and `record.json`), plus `controls/agy-run` (`NEGATIVE_CONTROL_VERDICT: PASS`, 12/12 cases + 10/10 blind anchor checks) at `0daeabc4` |
| Coordination | passed | without Kyle: targeted suite and `controls/agy-run` ran directly without Kyle coordination (`80 passed`, `controls/agy-run` `PASS`); with Kyle not covered |
| CI provider | not run | Woodpecker PR CI has not run yet; it will run after the PR is pushed and opened |
| Toolchain version | passed | host `uv` + Python 3.11: `ruff check`, `mypy lib/agy_run.py` (`0 issues`), `pytest` (`80 passed`), `check-claude-md-budget.py`, `check-negative-fixture-preconditions.py`, and `controls/agy-run` (`PASS`) at `0daeabc4`; CI's pinned image runs in Woodpecker PR CI |
| Clone shape | passed | full clone with all refs in the linked worktree at `0daeabc4`; depth-1 and `filter=tree:0` not covered per plan |
| Run location | passed | invoked from the CPP worktree root (`pytest`, `controls/agy-run`) and from fixture temporary directories outside the repo (`tests/test_agy_run.py` CLI and snapshot tests, `80 passed` at `0daeabc4`) |
| Gate target | passed | CPP itself: full `flow-finish-gate.sh` run (`finish-05afcb32`) at `244091a4` under `umask 022` returned `FLOW_FINISH_GATE: ok` (`exit 0`; `security_scan` PASS across 3,715 files, `ruff` clean, `mypy` clean across 629 files, `pytest` 15,931 passed / 0 failed / 12 skipped, full `negative-controls` PASS); consumer with its own interpreter/PATH not covered per plan |
| Home and temporary paths | passed | filtered `HOME` (`/nonexistent/agy-home`) and fixture-owned temporary paths in `tests/test_agy_run.py` (both `version-record.json` and `record.json` verified) and `controls/agy-run` (`PASS`) at `0daeabc4` |
| Tool discovery | passed | fake executable staged on `PATH` in `tests/test_agy_run.py` (`make_fake`) and `controls/agy-run` (`fake-agy.py.tmpl`), exercising both `--version` and model invocations (`80 passed`, `controls/agy-run` `PASS` at `0daeabc4`) |
