# Lanes demonstrated - issue #2117

<!-- lanes-demonstrated run=524fb18bb23a4390a558a5cffffd329e plan=9418ccfc60c54f1c715ecbc5a88f8bc68c1dc20221996170655b48d71ba37b57 -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised in the linked worktree `claude-power-pack-issue-2117-codex-ask-stream-attribution` and isolated `tmp_path` execution directories in `test_codex_ask.py`. |
| Harness | passed | Claude/AGY host resolution (`~/.claude/scripts/counter-model-receipt.py` and `CLAUDE_PLUGIN_ROOT` fallback) and generated AGY `codex-ask` `SKILL.md` exercised in `test_codex_ask.py`; Codex mirror parity verified across all 80 skills (`37 passed` in `test_antigravity_codex_parity.py`). |
| Driver | passed | Canonical `.claude/commands/codex/ask.md` and generated AGY `codex-ask` skill executed end-to-end in `test_codex_ask.py`; re-vendored delegated drivers verified in `test_copilot.py` (`259 passed`). |
| Project state | passed | Exercised with `~/.claude/scripts/counter-model-receipt.py` present vs absent and `CLAUDE_PLUGIN_ROOT` set vs unset vs empty (`""`), confirming clean model attribution when available and fail-closed skip without `/scripts/...` expansion when absent. |
| Toolchain version | passed | Host Python 3.11, Bash, Git, `ruff`, and `mypy` verified all changed scripts, command budgets, and tests. |
| Clone shape | passed | Full clone exercised locally; `ci-shape-check` runs `depth-1` and `depth-1-tree-0` clone lanes during review. |
| Run location | passed | Executed from the CPP worktree root and from isolated scratch `tmp_path` working directories in `test_codex_ask.py`. |
| Gate target | passed | Exercised against CPP's own helpers, command word-budget gate (`116/116`), and negative controls. |
| CI shape identity | passed | Non-root local `ci-shape-check` verified during `codex-review-run.sh`. |
| Source permissions | passed | Executed under `umask 0022` and `0002` in `test_antigravity_codex_parity.py`. |
| Home and temporary paths | passed | Private `tmp_path` `HOME`, `CODEX_HOME`, and `TMPDIR` exercised in `test_codex_ask.py` (including cleanup of temporary `$ANSWER` and `$STREAM` files). |
| Tool discovery | passed | Host `PATH` and controlled fake `codex` CLI binary shims exercised in `test_codex_ask.py`. |

## Readers of the changed output

Reader search: `grep -rn "codex/ask\|rollout-model\|CLAUDE_PLUGIN_ROOT" lib/ scripts/ tests/`.

| Reader | Answer |
|---|---|
| Reader: `lib/antigravity_commands.py` (`build_commands`) | tested against real output - `test_codex_ask_procedure_captures_json_stream_and_attributes_answering_model[generated_agy]` builds `.claude/commands/codex/ask.md` through `Snapshot` + `build_commands` and executes the generated `SKILL.md` bash blocks |
| Reader: `scripts/counter-model-receipt.py` (`rollout-model`) | tested against real output - `test_codex_ask.py` feeds the `--json` `$STREAM` captured by both default and background `/codex:ask` blocks into `counter-model-receipt.py rollout-model`, asserting `codex/gpt-6.3-astra` and ignoring a newer distractor rollout |
| Reader: `scripts/codex-skill-sync.py` | tested against real output - `test_antigravity_codex_parity.py` (`37 passed`) builds all 80 Codex skills and verifies exact attributed digests |
