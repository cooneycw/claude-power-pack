# Lanes demonstrated - issue #2117

<!-- lanes-demonstrated run=524fb18bb23a4390a558a5cffffd329e plan=9418ccfc60c54f1c715ecbc5a88f8bc68c1dc20221996170655b48d71ba37b57 -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised in the linked worktree `claude-power-pack-issue-2117-codex-ask-stream-attribution` and isolated `tmp_path` execution directories in `test_codex_ask.py`. |
| Harness | passed | Claude/AGY host resolution (`~/.claude/scripts/counter-model-receipt.py` and `CLAUDE_PLUGIN_ROOT` fallback) and generated AGY `codex-ask` `SKILL.md` exercised in `test_codex_ask.py`; Codex mirror parity verified across all 80 skills (`37 passed` in `test_antigravity_codex_parity.py`). |
| Driver | passed | Canonical `.claude/commands/codex/ask.md` and generated AGY `codex-ask` skill executed end-to-end in `test_codex_ask.py`; delegated-driver rendering gate verified via `tests/test_delegated_core_vendor.py` (`32 passed`), and changed `CM_RECEIPT` fallback expressions across `.claude/commands/{codex,copilot,gemma,qwen}/auto.md` executed directly with unset, empty, and populated `CLAUDE_PLUGIN_ROOT` in `test_codex_ask.py`. |
| Project state | passed | Exercised with `~/.claude/scripts/counter-model-receipt.py` present vs absent and `CLAUDE_PLUGIN_ROOT` set vs unset vs empty (`""`), confirming clean model attribution, structured error extraction, and fail-closed skip without `/scripts/...` expansion when absent. |
| Toolchain version | passed | Host Python 3.11, Bash, Git, `ruff`, and `mypy` verified all changed scripts, command budgets, and tests. |
| Clone shape | passed | Full clone exercised directly for `/codex:ask` execution (`test_codex_ask.py`); `ci-shape-check` qualifies mirror parity tests across `depth-1` and `depth-1-tree-0` clone lanes (mirror qualification only; `test_codex_ask.py` is not run inside shallow lanes). |
| Run location | passed | Executed from the CPP worktree root and from isolated scratch `tmp_path` working directories in `test_codex_ask.py`. |
| Gate target | passed | Exercised against CPP's own helpers, command word-budget gate (`116/116`), and negative controls. |
| CI shape identity | passed | Non-root local `ci-shape-check` verified mirror parity during `codex-review-run.sh` (`test_codex_ask.py` runs in the normal pytest suite, not inside `ci-shape-check`). |
| Source permissions | passed | Mirror qualification verified under `umask 0022` and `0002` in `test_antigravity_codex_parity.py` (and `0666`/`0777` via `ci-shape-check`); `/codex:ask` capture directories enforce `umask 077` and `0700` under `$HOME/.cache/cpp-codex-ask`. |
| Home and temporary paths | passed | Isolated `tmp_path` `HOME` (including spaces, missing `HOME`, and blocked `.cache` allocation), `CODEX_HOME`, and `TMPDIR` exercised in `test_codex_ask.py`, verifying `$ASK_DIR` lives under `$HOME/.cache/cpp-codex-ask` outside `TMPDIR` and `workspace-write` scratch roots. |
| Tool discovery | passed | Host `PATH`, offline real `codex` CLI parser checks, and controlled fake `codex` CLI binary shims exercised in `test_codex_ask.py`. |

## Readers of the changed output

Reader search: `grep -rn "codex/ask\|rollout-model\|stream-thread\|stream-errors\|CODEX_ASK_DIR\|CODEX_ASK_THREAD\|CLAUDE_PLUGIN_ROOT" .claude/commands/ lib/ scripts/ tests/`.

| Reader | Answer |
|---|---|
| Reader: `lib/antigravity_commands.py` (`build_commands`) | tested against real output - `test_generated_agy_codex_ask_procedure_and_git_routing_isolation` builds `.claude/commands/codex/ask.md` through `Snapshot` + `build_commands` (under `lib.disposable_git` isolated Git routing) and executes the generated `SKILL.md` bash blocks |
| Reader: `scripts/counter-model-receipt.py` (`rollout-model`, `stream-thread`, `stream-errors`) | tested against real output - `test_codex_ask.py` feeds captured `--json` `stream.jsonl` files (including nested tool-output JSON objects, duplicate top-level threads, and `turn.failed`/`error` events) into real `counter-model-receipt.py` subcommands |
| Reader: Background poller & Step 3 relay (`CODEX_ASK_DIR`, `.codex-ask-owner`, `exit`, `stream.jsonl`, `stderr.txt`, `answer.txt`) | tested against real output - `test_codex_ask_long_running_live_polling_structured_diagnostics_and_handoff` launches via `Popen`, polls `CODEX_ASK_DIR` and `stream.jsonl` while the child is paused mid-run (`exit` empty), releases the child, and relays through Step 3 |
| Reader: Same-thread follow-up `resume` procedure (`CODEX_ASK_THREAD`) | tested against real output - `test_codex_ask_long_running_live_polling_structured_diagnostics_and_handoff` and `test_codex_ask_options_nested_json_piped_resume_and_workspace_write_boundary` consume Step 3's emitted `CODEX_ASK_THREAD` in separate subprocesses to run `codex exec ... resume` and relay its answer through Step 3 |
| Reader: `lib/qwen_commands.py` (consumes `.claude/commands/flow/check.md` & `qwen/*.md`) | tested against real output - `tests/test_qwen_command_skills.py` (`11 passed`) builds and verifies Qwen command skill packages from the modified command sources |
| Reader: `scripts/codex-skill-sync.py` & `tests/test_antigravity_codex_parity.py` | tested against real output - `test_antigravity_codex_parity.py` (`37 passed`) builds all 80 Codex skills and verifies exact attributed baseline digests in `controls/antigravity-skill-build/codex-baseline.json` |
| Reader: `tests/test_host_update_command.py` (consumes `codex-baseline.json` & host sync manifests) | tested against real output - `tests/test_host_update_command.py` (`44 passed`) verifies host-update skill sync and baseline parity |
