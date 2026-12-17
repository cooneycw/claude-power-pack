# Lanes demonstrated - issue #2115

<!-- lanes-demonstrated run=de6d169eabea43e2982965d2faab2bf3 plan=7ebbd94b83fd4b49fb4066e126521cad4e2eb9cf24c91b7df2700d88cfa7a942 -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | Exercised both in the live linked worktree `claude-power-pack-issue-2115-agy-session-identity` (`flow-worktree-claim.sh claim`/`check` against live `agy` PID `2073118`, `flow-preflight.py --harness auto`) and in isolated `tmp_path` primary + linked worktree fixtures (`test_flow_worktree_claim_owner.py`, `test_flow_plan_record_runs.py`). |
| Harness | passed | Claude/AGY shared host engine (`~/.claude/scripts/project-next.py`) verified under `--harness auto` with `ANTIGRAVITY_CONVERSATION_ID` + passive `CODEX_HOME` (`test_agy_auto_harness_resolves_host_engine_even_with_passive_codex_home`); Codex skill mirrors rebuilt and checked via `codex-skill-sync.py --write` and `controls/antigravity-skill-build`. |
| Driver | passed | `/flow:auto` and `/flow:finish` built through the real `lib/antigravity_commands.py` (`build_commands`) pipeline in `test_flow_auto_and_finish_render_agy_review_and_receipt_instructions_and_override_inherited_claude_env`, verifying rendered `SKILL.md` review and `--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"` instructions. |
| Project state | passed | Exercised both repositories that have adopted lock / `flow-plan-run-<N>` state files (`self` resume, competing-conversation refusal, uncommitted approved plan preservation) and fresh repositories without prior claim or run state (`free` -> `self`, initial `FLOW_PLAN_RUN: minted`). |
| Toolchain version | passed | Host Python 3.11, Bash, Git, and `uv` executed all unit, shell-helper, and negative-control suites. |
| Clone shape | passed | Full clone with all refs exercised in the linked worktree and disposable fixture checkouts; local `ci-shape-check` runs both `depth-1` and `depth-1-tree-0` clone lanes before review. |
| Run location | passed | Exercised from the CPP worktree root and against isolated external `--repo` / `cwd` directories (`test_flow_preflight.py`, `test_flow_worktree_claim_owner.py`, `test_flow_plan_record_runs.py`). |
| Gate target | passed | Exercised on CPP itself (`flow-preflight.py` runner check, negative controls, and finish gate). |
| CI shape identity | passed | Non-root local `ci-shape-check` (`depth-1` and `depth-1-tree-0`) verified during `codex-review-run.sh`. |
| Source permissions | passed | Executed under `umask 0022`; `ci-shape-check` exercises `0666`/`0777` source modes. |
| Home and temporary paths | passed | Private `tmp_path` `HOME`, `AGY_BRAIN_DIR`, and `FLOW_CLAIM_PROC_ROOT` synthetic `/proc` trees exercised in `test_flow_preflight.py`, `test_flow_worktree_claim_owner.py`, and `test_antigravity_command_skills.py`. |
| Tool discovery | passed | Host `PATH` and stubbed tool shims (`FLOW_CLAIM_GIT`, `shutil.which` stubs) exercised across `test_flow_preflight.py` and `test_flow_worktree_claim_owner.py`. |

## Readers of the changed output

Reader search: `grep -rn "flow-preflight\|flow-worktree-claim\|FLOW_PREFLIGHT\|FLOW_CLAIM\|flow-plan-run" scripts/ lib/`.

| Reader | Answer |
|---|---|
| Reader: `scripts/flow-start-resolve.sh` | tested against real output - `test_agy_auto_harness_resolves_host_engine_even_with_passive_codex_home` validates real `flow-preflight.py --harness auto` JSON output through `validate_report`, and `test_an_agy_claim_names_the_agy_ancestor_and_holds_across_separate_commands` exercises `FLOW_CLAIM:` / `FLOW_CLAIM_OWNER_SESSION=agy:<id>` |
| Reader: `scripts/worktree-remove.sh` | reader unchanged - parses `FLOW_CLAIM:` (`self`/`held`/`stale`) and `FLOW_CLAIM_OWNER_*=` lines; `agy:<id>` satisfies `valid_agy_conversation_id` (no whitespace or control chars) |
| Reader: `scripts/step3-record-guard.sh` | tested against real output - `test_native_agy_resume_preserves_uncommitted_approved_plan_and_distinct_conversation_mints` runs `step3-record-guard.sh` directly against the `flow-plan-run-42` file written by `flow-plan-record.py` for an AGY session |
| Reader: `lib/cicd/evidence.py` | reader unchanged - `plan_record_run_id` reads only `run_id=<32-hex>` from `flow-plan-run-<N>` |
| Reader: `lib/antigravity_commands.py` (`build_commands`) | tested against real output - `test_flow_auto_and_finish_render_agy_review_and_receipt_instructions_and_override_inherited_claude_env` builds `flow/auto` and `flow/finish` from a real `Snapshot` and checks the generated `SKILL.md` bytes |
| Reader: `scripts/counter-model-receipt.py write` | tested against real output - `test_flow_auto_and_finish_render_agy_review_and_receipt_instructions_and_override_inherited_claude_env` invokes `counter-model-receipt.py write` with `--implementer-agy-conversation-id` while `CLAUDE_CODE_SESSION_ID` is also set in `env`, asserting `receipt["implementer"] == "agy/gemini-4-carbon"` |
