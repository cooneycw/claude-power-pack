# Lanes demonstrated - issue #2150

<!-- lanes-demonstrated run=0893f95a71014adb8a608b216eeaf6c5 plan=8ee8388df84a7efefc1ae8fcd89489c71d6716041b15ca23d8621dd37e6319dc -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Executed `tests/test_codex_ask.py`, `tests/test_antigravity_codex_parity.py`, and `tests/test_antigravity_command_skills.py` in disposable temporary repos from the `#2150` linked worktree. |
| Harness | passed | Exercised canonical Claude `.claude/commands/codex/ask.md`, generated AGY `codex-ask/SKILL.md` (`lib/antigravity_commands.py`), and Codex `flow-auto`/`flow-repair` mirrors (`make codex-skills` + `codex-baseline.json` attribution). |
| Project state | passed | Exercised both installed `~/.claude/scripts/codex-child-env.sh` with `--exec-ask` (all 5 variants pass with scrubbed env) and missing/stale pre-#2150 helper (fails closed without invoking `codex`). |
| Run location | passed | Executed ask procedures from both CPP root and temporary external consumer directories (`run_cwd` outside CPP). |
| Source permissions | passed | Built `make codex-skills` under `umask 0022` and passed `tests/test_antigravity_codex_parity.py` (`umask 0022` and `0002`). |
| Home and temporary paths | passed | Exercised homes and `TMPDIR` paths containing spaces plus `0700` `$HOME/.cache/cpp-codex-ask` capture directories. |
| Tool discovery | passed | Exercised host `PATH` and minimal `codex`-free `PATH` (`codex-child-env.sh --exec-ask` exits `127` with `CODEX_CHILD_ENV_EXIT=127`). |

## Changed-output readers

| Reader | Disposition / Coverage |
|---|---|
| `lib/antigravity_commands.py` (`build_commands` for `codex-ask`) | Tested against real output - `tests/test_codex_ask.py` builds real `codex-ask/SKILL.md` and executes all 5 extracted bash blocks. |
| `scripts/check-claude-md-budget.py` (`command-docs-budget-check`) | Tested against real output - verified `.claude/commands/codex/ask.md` stays within the 1,613-word budget. |
| `scripts/codex-skill-sync.py` & `tests/test_antigravity_codex_parity.py` | Tested against real output - derived `codex-baseline.json` attribution via `make codex-skills` + `attribute-input-delta.py --write` and passed parity + `test_codex_skill_sync.py`. |
| `scripts/codex-review-run.sh` & `scripts/codex-auto-run.sh` | Tested against real output - `tests/test_helper_exit_line.py` and existing 2-arg `codex-child-env.sh` contract verified green. |
| `scripts/flow-helpers-install.sh` | Tested against real output - `codex-child-env.sh` already listed at line 157 and verified via `tests/test_codex_ask.py` + `tests/test_antigravity_command_skills.py`. |
