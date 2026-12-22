# Lanes demonstrated - issue #2150

<!-- lanes-demonstrated run=0893f95a71014adb8a608b216eeaf6c5 plan=8ee8388df84a7efefc1ae8fcd89489c71d6716041b15ca23d8621dd37e6319dc -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Executed `test_codex_ask_scrubs_antigravity_and_session_credentials_across_all_variants`, `test_flow_helpers_install_installs_executable_codex_child_env_for_ask`, `test_antigravity_codex_parity.py`, and `test_antigravity_command_skills.py` across disposable repos and the `#2150` linked worktree. |
| Harness | passed | Exercised canonical Claude `.claude/commands/codex/ask.md`, generated AGY `codex-ask/SKILL.md` (`lib/antigravity_commands.py`), real `scripts/flow-helpers-install.sh` installation into an isolated `0700` home, and Codex `flow-auto`/`flow-repair` mirrors (`make codex-skills` + `codex-baseline.json`). |
| Project state | passed | Exercised installed `~/.claude/scripts/codex-child-env.sh` with `--exec-ask` (all 5 variants pass with scrubbed env) and both missing and real historical pre-#2150 (`4ff858df:scripts/codex-child-env.sh`) helpers failing closed through Step 2 and Step 3 relay without invoking `codex`. |
| Run location | passed | Executed ask procedures from both CPP `ROOT` (foreground variant in `test_codex_ask_scrubs_*`) and temporary external directories (`tmp_path` across all other variants and `_assert_two_call_handoff_and_attribution`). |
| Source permissions | passed | Exercised `umask 000` in `test_codex_ask_scrubs_*` asserting `0700` `$ASK_DIR` permissions, `umask 0022` for `make codex-skills` canonical `0644`/`0755` modes, and `umask 0022`/`0002` in `tests/test_antigravity_codex_parity.py`. |
| Home and temporary paths | passed | Exercised both ordinary homes (with spaces) and explicit `0700` private homes asserting `0700` `$HOME/.cache/cpp-codex-ask/ask.*` capture directories and `TMPDIR` paths with spaces. |
| Tool discovery | passed | Exercised host `PATH`, minimal `codex`-free `PATH`, and exported bash function `codex()` without an executable (`type -P codex` exits `127` with `CODEX_CHILD_ENV_EXIT=127`). |

## Changed-output readers

| Reader | Disposition / Coverage |
|---|---|
| `lib/antigravity_commands.py` (`build_commands` for `codex-ask`) | Tested against real output - `tests/test_codex_ask.py` builds real `codex-ask/SKILL.md` and executes all 5 extracted bash blocks. |
| `scripts/check-claude-md-budget.py` (`command-docs-budget-check`) | Tested against real output - verified `.claude/commands/codex/ask.md` (`1579 / 1613` words) stays within budget. |
| `scripts/check-doc-helper-flags.py` (`tests/test_check_doc_helper_flags.py`) | Tested against real output - `ok - 518 flag(s) on 443 invocation(s) in 143 doc(s) checked`. |
| `scripts/codex-skill-sync.py` & `tests/test_antigravity_codex_parity.py` | Tested against real output - derived `codex-baseline.json` attribution via `make codex-skills` + `attribute-input-delta.py --write` and passed parity + `test_codex_skill_sync.py`. |
| `scripts/codex-review-run.sh` & `scripts/codex-auto-run.sh` | Tested against real output - `tests/test_helper_exit_line.py` and existing 2-arg `codex-child-env.sh` contract verified green. |
| `scripts/flow-helpers-install.sh` | Tested against real output - `test_flow_helpers_install_installs_executable_codex_child_env_for_ask` runs real `flow-helpers-install.sh` into an isolated home and executes Step 2 scrubbing through the installed helper. |
| Claude `allowed-tools` & `tests/test_codex_ask.py` Step 3 relay/fallback | Tested against real output - `test_ask_allowed_tools_exact_inventory` validates exact inventory and all 5 blocks; `test_codex_ask_fails_closed_when_child_env_helper_missing_or_stale` verifies Step 3 propagates exit `127`/`2` without emitting an answer banner. |
