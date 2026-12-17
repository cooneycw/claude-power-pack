# Lanes demonstrated - issue #2117

<!-- lanes-demonstrated run=524fb18bb23a4390a558a5cffffd329e plan=9418ccfc60c54f1c715ecbc5a88f8bc68c1dc20221996170655b48d71ba37b57 -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised in the linked worktree `claude-power-pack-issue-2117-codex-ask-stream-attribution` and isolated `tmp_path` execution directories in `test_codex_ask.py`. |
| Harness | passed | Claude/AGY host resolution (`~/.claude/scripts/counter-model-receipt.py` and `CLAUDE_PLUGIN_ROOT` fallback, including stale installed helper fallback to current plugin helper) and generated AGY `codex-ask` `SKILL.md` exercised in `test_codex_ask.py`; Codex mirror parity verified across all 80 skills (`37 passed` in `test_antigravity_codex_parity.py`). |
| Driver | passed | Canonical `.claude/commands/codex/ask.md` and generated AGY `codex-ask` skill executed end-to-end (including `bash -e`, option-shaped prompts, context redirection, `resume`, and `workspace-write`) in `test_codex_ask.py`; delegated-driver rendering gate verified via `tests/test_delegated_core_vendor.py` (`32 passed`), and changed `CM_RECEIPT` fallback expressions across `.claude/commands/{codex,copilot,gemma,qwen}/auto.md` executed directly in `test_codex_ask.py`. |
| Project state | passed | Exercised with `~/.claude/scripts/counter-model-receipt.py` current, stale (pre-`codex-ask-relay`), or absent, and `CLAUDE_PLUGIN_ROOT` set vs unset vs empty (`""`), confirming clean attribution, structured error extraction, and fail-closed skip without `/scripts/...` expansion. |
| Toolchain version | passed | Host Python 3.11, Bash (default and `-e`), Git, `ruff`, and `mypy` verified all changed scripts, command budgets, and tests. |
| Clone shape | passed | Full clone exercised directly for `/codex:ask` execution (`test_codex_ask.py`); `ci-shape-check` qualifies mirror parity tests across `depth-1` and `depth-1-tree-0` clone lanes (mirror qualification only; `test_codex_ask.py` runs in the primary pytest suite). |
| Run location | passed | Executed from the CPP worktree root and from isolated scratch `tmp_path` working directories in `test_codex_ask.py`. |
| Gate target | passed | Exercised against CPP's own helpers, command word-budget gate (`116/116`), `flow-helpers-install.sh --check` / install verification tests, and negative controls. |
| CI shape identity | passed | Non-root local `ci-shape-check` verified mirror parity during `codex-review-run.sh`; real uid 0 container lane runs in PR Woodpecker CI. |
| Source permissions | passed | Mirror qualification verified under `umask 0022` and `0002` in `test_antigravity_codex_parity.py` (and `0666`/`0777` via `ci-shape-check`); `/codex:ask` capture directories enforce `umask 077` and `0700` under `$HOME/.cache/cpp-codex-ask`. |
| Home and temporary paths | passed | Isolated `tmp_path` `HOME` (spaces, missing `HOME`, blocked `.cache`), `CODEX_HOME`, and `TMPDIR` exercised in `test_codex_ask.py`, verifying `$ASK_DIR` stays under `$HOME/.cache/cpp-codex-ask` outside `TMPDIR` and `workspace-write` writable roots. |
| Tool discovery | passed | Host `PATH`, offline real `codex` CLI parser checks (`--` terminator, `resume` positionals, `writable_roots=[]`), and controlled fake `codex` CLI binary shims exercised in `test_codex_ask.py`. |

## Readers of the changed output and Run 1 plan reconciliation

`docs/flow-runs/issue-2117.md` is preserved byte-for-byte unchanged so Step 4's append-only approval digest (`PLAN_RECORD_STABILITY`, `#1320`/`#1821`) remains intact. During counter-model review, two approved plan areas expanded locally within `#2117`'s scope:
1. Inline `CLAUDE_PLUGIN_ROOT` fallback instructions across `.claude/commands/{codex/exec,flow/auto,flow/check,flow/finish,flow/register,gemma/exec,qwen/exec,qwen/status}.md` and `templates/delegated-driver-core.md` were guarded alongside the 18 script/command sites named in Run 1.
2. `scripts/counter-model-receipt.py` gained the narrow capture-validating `codex-ask-relay` subcommand so `.claude/commands/codex/ask.md` needs no unrestricted file-reading or interpreter permissions (`awk`, `cat`, or broad `counter-model-receipt.py:*`).

Complete inventory of changed-output consumers (Run 1 rows plus reconciled consumers added by those review fixes):

| Reader | Source | Coverage and remaining gaps |
|---|---|---|
| `lib/antigravity_commands.py` (`build_commands`) | Run 1 approved plan | Tested against real output - `test_generated_agy_codex_ask_procedure_and_git_routing_isolation` builds `.claude/commands/codex/ask.md` through `Snapshot` + `build_commands` under `lib.disposable_git` isolated Git routing and executes the generated `SKILL.md` bash blocks. |
| `scripts/counter-model-receipt.py` (`rollout-model` / `codex-ask-relay`) | Run 1 approved plan + Pass 3/4 reconciliation | Tested against real output - `test_codex_ask.py` exercises `codex-ask-relay` across owned vs unowned/symlinked directories, recorded streams, genuinely nested JSON objects, Unicode `U+2028` JSONL diagnostics, missing `answer.txt`, unreadable files, and stale-helper fallback. |
| `scripts/codex-skill-sync.py` | Run 1 approved plan | Tested against real output - `tests/test_antigravity_codex_parity.py` (`37 passed`) builds all 80 Codex skills from the changed commands and `counter-model-receipt.py`. |
| Background poller & Step 3 capture relay (`CODEX_ASK_DIR`, `.codex-ask-owner`, `exit`, `stream.jsonl`, `stderr.txt`, `answer.txt`) | Reconciled consumer | Tested against real output - `test_codex_ask_long_running_live_polling_structured_diagnostics_and_handoff` exercises live `Popen` polling while paused mid-run (`exit` empty), `bash -e` nonzero status recording, and Step 3 relay + cleanup. |
| Same-thread follow-up `resume` procedure (`CODEX_ASK_THREAD`) | Reconciled consumer | Tested against real output - exercised in separate subprocesses consuming Step 3's emitted `CODEX_ASK_THREAD` for both foreground and polled background runs, plus empty-thread and swapped-positional refusals. |
| `lib/qwen_commands.py` (consumes `.claude/commands/flow/check.md` and `qwen/*.md`) | Reconciled consumer | Tested against real output - `tests/test_qwen_command_skills.py` (`11 passed`) builds and verifies Qwen command skills from the modified command documents. |
| `controls/antigravity-skill-build/tools/attribute-input-delta.py`, `tests/test_antigravity_codex_parity.py`, and `tests/test_host_update_command.py` | Reconciled consumer | Tested against real output - `attribute-input-delta.py` derived the attributed baseline rows from the committed implementation tree; `test_attributed_codex_baseline_entries_reproduce_from_recorded_source_commit` verifies the recorded `source_commit` reproduces every `#2117` candidate digest; `test_antigravity_codex_parity.py` (`37 passed`) and `test_host_update_command.py` (`43 passed, 1 skipped`) pass. |
| `scripts/flow-helpers-install.sh` (installs `counter-model-receipt.py`, `codex-review-run.sh`, `flow-finish-gate.sh` and verifies bundled `SHA256SUMS`) | Reconciled consumer | Tested against real output - `tests/test_flow_helpers_install.py` verifies helper installation and `SHA256SUMS` integrity against the modified scripts (live `~/.claude/scripts/` refresh runs post-merge on `main`). |
