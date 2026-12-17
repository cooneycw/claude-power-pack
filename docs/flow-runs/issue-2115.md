# Flow run record - issue #2115

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=de6d169eabea43e2982965d2faab2bf3 -->
## Run 1

- Run-id:            de6d169eabea43e2982965d2faab2bf3
- Run-start:         8770aa8ffff741703758c88a23aee6ebfbe76f36
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (session authorization for #2115 Option-B AGY wave + Kyle live CODEX_HOME disambiguation note, 2026-12-17)
- Recorded at:       2026-12-17T14:18:00Z

### Section B evidence
none - verified live in this AGY session at 8770aa8f: `flow-preflight.py --harness auto` exits 3 (`Active harness is ambiguous`), `flow-worktree-claim.sh` records transient shell PID with `FLOW_CLAIM_OWNER_SESSION=-` that immediately goes `stale` (`owner-exited`), `flow-plan-record.py` `run_identity()` ignores `ANTIGRAVITY_CONVERSATION_ID`, and `flow/auto.md` + `flow/finish.md` lack explicit AGY review/receipt instructions.

### Section C - the approved plan
1. `scripts/flow-preflight.py` - add `("agy", "ANTIGRAVITY_CONVERSATION_ID")` to `engine_check` `--harness auto` active-session detection (ignoring passive `CODEX_HOME`, validating `^[0-9A-Za-z][0-9A-Za-z-]{0,63}$`), accept `--harness agy`, and resolve AGY's host engine at `~/.claude/scripts/project-next.py`
2. `scripts/flow-worktree-claim.sh` - validate `ANTIGRAVITY_CONVERSATION_ID`, walk `$PROC_ROOT/<pid>/stat` up to the long-lived `agy` ancestor (`SELF_PID_SHARED=1`, falling back to `$PPID` only when absent), record `SELF_SESSION="agy:$ANTIGRAVITY_CONVERSATION_ID"`, and prevent malformed `ANTIGRAVITY_CONVERSATION_ID` from adopting session-less PID claims
3. `scripts/flow-plan-record.py` - add the `agy` run-owner namespace (`harness=agy`, `agy_conversation=<id>`) to `run_identity()`, `same_run_owner()`, and `ensure_run()` so an AGY conversation resumes its own uncommitted approved plan section without loss while another conversation mints a new run
4. `.claude/commands/flow/auto.md` - include AGY sessions in Step 5.1b review execution and document `--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"` in Step 5.1d for completed and skipped receipts
5. `.claude/commands/flow/finish.md` - document AGY review execution and `--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"` for completed and skipped receipts
6. `controls/antigravity-skill-build/codex-baseline.json` - re-attribute changed `flow-*` bundled script and reference digests in `attributed_input_delta`
7. `tests/test_flow_preflight.py` - regression tests for AGY-only `--harness auto`, mixed `ANTIGRAVITY_CONVERSATION_ID` + `CODEX_HOME` + `ANTIGRAVITY_AGENT=1`, ambiguous multi-harness env, invalid `ANTIGRAVITY_CONVERSATION_ID`, and explicit `--harness agy`
8. `tests/test_flow_worktree_claim_owner.py` - regression tests for AGY `agy`-ancestor PID + start witness + `session=agy:<id>` across shell exits (`self` to same conversation, `held` / exit-1 refusal to competing conversation, malformed `ANTIGRAVITY_CONVERSATION_ID` isolation)
9. `tests/test_flow_plan_record_runs.py` - regression tests for AGY same-conversation resume preserving uncommitted approved plan section + `step3-record-guard.sh` pass, distinct AGY conversation minting, cross-harness equal-ID separation across `claude`/`codex`/`agy`, and malformed `ANTIGRAVITY_CONVERSATION_ID` minting
10. `tests/test_antigravity_command_skills.py` - regression test packaging `flow/auto` and `flow/finish` via the real AGY command builder (`build_commands`) and exercising `counter-model-receipt.py write` (`ran` and `skipped`) with `--implementer-agy-conversation-id` in a mixed-harness environment (`CLAUDE_CODE_SESSION_ID` inherited)
11. `docs/flow-runs/issue-2115.lanes-demonstrated.md` - demonstrated lanes and changed-output readers table

### Lanes for this change

Reader search: `grep -rn "flow-preflight\|flow-worktree-claim\|FLOW_PREFLIGHT\|FLOW_CLAIM\|flow-plan-run" scripts/ lib/` (positive hits: `flow-start-resolve.sh`, `worktree-remove.sh`, `step3-record-guard.sh`, `lib/cicd/evidence.py`, `host-surface-observe.py`).

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree (and temporary primary/linked worktrees in claim & plan-record fixtures); main checkout not covered separately beyond preflight path check |
| Harness | will test - Claude install (`~/.claude/scripts/project-next.py` host engine shared by AGY, Codex mirrors via `codex-skill-sync.py`); Codex install tested via mirror build & parity control |
| Driver | will test - `/flow:auto` (and `/flow:finish` generated AGY command skills); delegated drivers (`/codex:auto`, `/qwen:auto`, `/gemma:auto`) not covered (unchanged) |
| Coordination | not applicable - no kyle-lock coordination change |
| CI provider | not covered - local verification until PR Woodpecker CI |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not (worktrees with and without locks or flow-plan-run-<N> state files) |
| Toolchain version | will test - host installed Python 3.11 / Bash / Git; CI's pinned uv and Python not covered until PR CI |
| Clone shape | will test - a full clone with all refs; depth-1 and depth-1 with filter=tree:0 not covered locally outside `ci-shape-check` |
| Run location | will test - invoked from the CPP root and from temporary target repositories (`--repo` / external `cwd`) |
| Gate target | will test - CPP itself; a consumer with its own interpreter and PATH not covered (preflight probes runner Python 3.11 unchanged) |
| Wave role state | not applicable - `flow-wave-registry.sh` is unchanged (#2057 already shipped AGY wave roles) |
| CI shape identity | will test - non-root local (`ci-shape-check` local tier during review); real uid 0 pinned image not covered locally |
| Source permissions | will test - ordinary umask (`0022`); umask 000 covered by `ci-shape-check` local clone lanes |
| Home and temporary paths | will test - private temporary `HOME` and `/proc` trees (`FLOW_CLAIM_PROC_ROOT`); symlink TMPDIR not covered separately |
| Tool discovery | will test - host PATH and stubbed binary directories; minimal runtime PATH covered by `ci-shape-check` |
| CI environment | not covered - local runs have `CI` unset (`ci-shape-check` exercises `CI=true`); Woodpecker CI runs on PR |
| Reader: `scripts/flow-start-resolve.sh` | tested against real output - `test_flow_preflight.py` validates `flow-preflight.py --harness auto` JSON report via `validate_report`, and `test_flow_worktree_claim_owner.py` verifies `FLOW_CLAIM:` / `FLOW_CLAIM_OWNER_PID=` / `FLOW_CLAIM_OWNER_SESSION=` markers |
| Reader: `scripts/worktree-remove.sh` | reader unchanged - parses `FLOW_CLAIM:` (`self`/`held`/`stale`) and `FLOW_CLAIM_OWNER_*` key-value lines whose grammar is unchanged (`agy:<id>` contains no whitespace) |
| Reader: `scripts/step3-record-guard.sh` | tested against real output - `test_flow_plan_record_runs.py` runs `step3-record-guard.sh` directly against the `flow-plan-run-42` file written by `flow-plan-record.py` for an AGY conversation |
| Reader: `lib/cicd/evidence.py` | reader unchanged - `plan_record_run_id` reads only the `run_id=<32-hex>` line from `flow-plan-run-<N>` |
| Reader: `lib/antigravity_commands.py` (`build_commands`) | tested against real output - `test_antigravity_command_skills.py` builds `flow/auto` and `flow/finish` from a snapshot and inspects the generated `SKILL.md` bytes |
| Reader: `scripts/counter-model-receipt.py write` | tested against real output - `test_antigravity_command_skills.py` runs `counter-model-receipt.py write` (`ran` and `skipped`) with `--implementer-agy-conversation-id` while `CLAUDE_CODE_SESSION_ID` is also set |
