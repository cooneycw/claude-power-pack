# Flow run record - issue #2208

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=36ff24934d45479c82c251ea6952ee1a -->
## Run 1

- Run-id:            36ff24934d45479c82c251ea6952ee1a
- Run-start:         861b7713cdc62df26a3d85fdfb33ae47804e1234
- Issue:             #2208
- Base SHA:          861b7713cdc62df26a3d85fdfb33ae47804e1234
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, outbox-worker-04.md rev 22, GATE: GO-WITH-CONDITIONS #2208)
- Recorded at:       2026-12-24T00:30:00Z

### Section B evidence
Commits since 2026-12-23T10:51:05Z: 861b7713 (#2221/#2192+#2206), 499b9f8c (#2222/#2148), 10410bc8 (#2219/#2205), 1666d694 (#2218/#2052), bd446942 (#2217/#2194), 6c693792 (#2216/#2133), 558ec4b4 (#2215/#2191), 786805ff (#2210/#2197+#2198), 083b2212 (#2214/#2188), bfd75cc3 (#2199/#2195); none touching `.claude/commands/`.
Merged PRs since 2026-12-23: #2222, #2221, #2219, #2218, #2217, #2216, #2215, #2214, #2210, #2207, #2203, #2201, #2199.
Duplicate/superseding issues: #2148 (CLOSED blocker now merged), #2206 (CLOSED), #1957 (OPEN Nit Store comment #issuecomment-7989635294), #2223 (OPEN follow-up filed by orchestrator for the 26 non-flow command docs).
Host sibling worktrees: worker-01 #2189 unpushed commits 30690d13 and 47ea4022 touch `.claude/commands/agy/*.md` only (disjoint); worker-02 #2192 commit c8e2f62e touches no `.claude/commands/`; all other worktrees have no unpushed commits touching `.claude/commands/`.

### Section C - the approved plan
Scope split approved by orchestrator (Option 1): all 5 `.claude/commands/flow/**` docs with executable `-m lib.` invocations (`finish.md`, `deploy.md`, `check.md`, `auto.md`, `doctor.md`: 14 invocations), plus Codex/AGY/Qwen copies, doc-scan test with named scope constant for `#2223`, and real shadowing reproductions; the 26 non-flow command docs are tracked in `#2223`.

1. `.claude/commands/flow/finish.md` - Update L106 (`lib.cicd flow-host`) and L260 (`lib.security gate flow_finish`) to pin `PYTHONPATH="$CPP_DIR"`, scrub the 7 `#2148` launcher/venv env vars via `env -u`, and invoke `python -P`.
2. `.claude/commands/flow/deploy.md` - Update all 7 invocations (L121, L147, L167, L252, L259, L272, L298) to pin `PYTHONPATH="$CPP_DIR"`, scrub the 7 launcher/venv env vars, and invoke `python -P` while preserving `CPP_RUNNER_TARGET_PATH` and `CPP_RUNNER_TARGET_PATH_PRESENT` on the 6 `lib.cicd` target calls.
3. `.claude/commands/flow/check.md` - Update L107 (`lib.security gate flow_finish`) to pin `PYTHONPATH="$CPP_DIR"`, scrub the 7 launcher/venv env vars, and invoke `python -P` (propagating to Codex, AGY, and Qwen `flow-check` skills).
4. `.claude/commands/flow/auto.md` - Update L1288 and L1298 (`lib.cicd verify`) to pin `PYTHONPATH="$CPP_DIR"`, scrub all 7 launcher/venv env vars, and invoke `python -P` while preserving `CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT*`, `CPP_RUNNER_TARGET_PATH*`, and `--python 3.11 --no-python-downloads`.
5. `.claude/commands/flow/doctor.md` - Update L279 (`lib.cicd detect`) and L282 (`lib.cicd check`) to pin `PYTHONPATH="$CPP_DIR"`, scrub the 7 launcher/venv env vars, and invoke `python -P` while preserving `CPP_RUNNER_TARGET_PATH*` on L282.
6. `lib/antigravity_commands.py` - Update the 4 exact source-string anchors in `_FLOW_FINISH_AGY_REPLACEMENTS` and `_FLOW_AUTO_AGY_REPLACEMENTS` to match the updated source docs so rendered AGY skills stay unchanged or stricter and anchor mismatches fail loudly.
7. `tests/test_flow_command_import_isolation.py` - Add doc-scan test (named scope constant `COMMAND_DOC_SCAN_DIRS`, scanning `.claude/commands/flow/**` plus generated `flow-*` Codex/AGY/Qwen copies, catching `-m lib.<x>` without `-P` including across backslash continuations and inside `$(...)`, and flagging `:$PYTHONPATH` / `$PWD` in `PYTHONPATH`), AGY anchor-match proof test, and real consumer-shadowing reproductions for `finish`, `check`, `deploy` (`lib/security.py` forging PASS) and `finish` Step 1c (`lib/cicd.py` forging `FLOW_CI_HOST: ready`).
8. `controls/antigravity-skill-build/codex-baseline.json` - Re-derive under `umask 022` via `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` for the changed `flow-*/reference.md` rows once `#2211` clears the serialized `codex-baseline` queue.

Scope: 8 files, ~360 lines.
Risks: AGY exact-anchor drift in `lib/antigravity_commands.py`; strict token expectations in `tests/test_cicd_launch_handoff.py`, `tests/test_flow_finish_security_fallback.py`, `tests/test_flow_deploy_target.py`, and `tests/test_pythonpath_lib_depth.py`; serialized `codex-baseline.json` re-derivation after `#2211` merges.

### Lanes for this change
Reader search: `git grep -n -E 'flow/(finish|deploy|check)|lib\.security gate|flow-host|deploy\.md' -- tests/ lib/ scripts/` (found known readers `lib/antigravity_commands.py`, `scripts/codex-skill-sync.py`, `lib/qwen_commands.py`, `tests/test_flow_finish_security_fallback.py`, `tests/test_flow_deploy_target.py`, `tests/test_cicd_launch_handoff.py`, `tests/test_pythonpath_lib_depth.py`, `tests/test_antigravity_command_skills.py`).

| Lane | Disposition | Values / evidence |
|---|---|---|
| Checkout | will test | Linked worktree (this run) and temp consumer git repos (main-checkout layout) in `tests/test_flow_command_import_isolation.py` |
| Harness | will test | Claude install (`.claude/commands/flow/*.md`) and Codex install (`codex-skill-sync.py` + `make codex-skills-check`), plus generated AGY and Qwen skills |
| Driver | not applicable | Updates fallback command invocations in flow docs only, not delegated-driver parity verbs |
| Coordination | not applicable | No Kyle/wave coordination code or protocol touched |
| CI provider | not applicable | No CI provider detection or workflow generation touched |
| Project state | will test | a repository that has adopted a feature's file or record (clean consumer) and one that has not (unconfigured consumer with malicious `lib/security.py` + `lib/cicd.py` + CRITICAL finding) |
| Toolchain version | not covered | Uses host/CI pinned Python 3.11 + `uv` (`-P` requires Python 3.11+, matching CPP's floor); CI has no version matrix |
| Clone shape | not applicable | No git-history or shallow-clone inspection changed |
| Run location | will test | invoked from the CPP root (doc-scan + skill-build tests) and from another directory (fallback blocks executed with `cwd=<consumer-repo>` outside `CPP_DIR`) |
| Gate target | will test | CPP itself (repo finish gate) and a consumer with its own interpreter and PATH (consumer checkout with own `lib/security.py` / `lib/cicd.py` + ambient `UV_PROJECT_ENVIRONMENT`/`VIRTUAL_ENV` with `.pth` canary) |
| Wave role state | not applicable | No wave registry or role lifecycle code touched |
| CI shape identity | not applicable | No CI-shape harness change; final verification runs through full finish gate |
| Source permissions | will test | `codex-baseline.json` re-derived under `umask 022` in fresh clone via `attribute-input-delta.py --write` (verified by `controls/antigravity-skill-build`) |
| Home and temporary paths | will test | Tests isolate `HOME`, `FIXTURE_OPT`, and `FLOW_STATE_FILE` under `tmp_path` |
| Tool discovery | will test | Existing `UV_STUB` PATH tests (`test_flow_finish_security_fallback.py`, `test_flow_deploy_target.py`) plus real `uv` discovery via `uv_child_env()` |
| CI environment | not applicable | No `CI=true` branching changed |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | `tests/test_flow_command_import_isolation.py` runs real `codex-skill-sync.py` generation and scans emitted `flow-*/reference.md`; plus `make codex-skills-check` |
| Reader: `lib/antigravity_commands.py` | tested against real output | `tests/test_antigravity_command_skills.py` and `tests/test_flow_command_import_isolation.py` run real `build(head())`, verify every anchor matches, and execute generated `flow-check/SKILL.md` |
| Reader: `lib/qwen_commands.py` | tested against real output | `tests/test_flow_command_import_isolation.py` and `tests/test_qwen_command_skills.py` run real Qwen `build(head())` |
| Reader: `controls/antigravity-skill-build` | tested against real output | `scripts/check-negative-controls.py --strict --allow-unavailable --control controls/antigravity-skill-build` |
| Reader: `tests/test_cicd_launch_handoff.py` | tested against real output | Runs full `complete_inventory(ROOT)` over real `.claude/commands/**` and generated `codex/skills/**` |
| Reader: `tests/test_flow_finish_security_fallback.py` | tested against real output | Runs actual bash block extracted verbatim from `.claude/commands/flow/finish.md` |
| Reader: `tests/test_flow_deploy_target.py` | tested against real output | Runs actual bash blocks extracted verbatim from `.claude/commands/flow/deploy.md` |
| Reader: `tests/test_pythonpath_lib_depth.py` | tested against real output | Scans real `.claude/commands/**` directly |

<!-- flow-run n=2 id=6d01dadee8ad4371b3b79b2d1a400444 -->
## Run 2

- Run-id:            6d01dadee8ad4371b3b79b2d1a400444
- Run-start:         17c8146e40d20f66ad6dd823524ab3cf394e6ab2
- Issue:             #2208
- Base SHA:          250ccf7f45137ebc23980c54d954da8555402266
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, outbox-worker-new-01.md rev 28, GATE: GO-WITH-CONDITIONS #2208)
- Recorded at:       2026-12-24T20:40:00Z

### Section B evidence
Run 1 (worker-04) approved and built the inline #2148 shape; it was reviewed four times and failed only the command-doc word budgets (217 words over on five flow docs). Owner ruling 2026-12-24: budgets are not raised; one audited launcher instead (#2233, merged as 250ccf7f, PR #2240). This run re-plans #2208 on that launcher, by worker-new-01, in a standalone clone on the same branch (origin head 573d3a22, main 250ccf7f merged in).
Commits on origin/main since run 1's base 861b7713: through 250ccf7f (#2240/#2233); none converts a flow document.
Duplicate/superseding issues: none. #2233 (CLOSED, prerequisite), #2223 (OPEN, follows this), #2148 (CLOSED).
Measured word counts, main / inline / launcher / cap: auto 9132/9158/9106/9132; check 1837/1853/1832/1837; deploy 1561/1679/1508/1561; doctor 3677/3726/3657/3686; finish 4633/4665/4623/4648.
Recorded after the code: approval arrived before any commit, and this section was written once the conversion was committed.

### Section C - the approved plan
Gate conditions: the 16 launches in the five flow docs call the launcher; --existing-env is a fourth launcher mode for doctor-ci (<root>/.venv/bin/python -P -B by absolute path, never uv, never create or sync, refuse 64 when absent or not executable); the four AGY anchors' source strings become the launcher lines byte for byte and AGY's emitted text keeps its #2148 prefix (one Nit Store comment records moving it); the inline-shape detector and its scans are deleted and the shadowing reproductions, the adopted-clean-consumer case, the UV_PROJECT_ENVIRONMENT scrub test and the deploy-runner test are kept, with deleted and kept counts in the PR body; the launch-handoff inventory credits a launch through the launcher and refuses a look-alike or a foreign option; a stub uv that must move moves, the launcher's PATH filter is never loosened; cpp/init and cicd/* literals in shared test files stay for #2223. Reviews: the whole branch diff, make shellcheck on pretest50 before the first pass, Codex --required from a standalone clone, a native Claude review, cap 3, the suite and gate on pretest50.

1. `.claude/commands/flow/auto.md` - 2 launches call the launcher with --uv-python 3.11
2. `.claude/commands/flow/check.md` - 1 launch
3. `.claude/commands/flow/deploy.md` - 7 launches; the CPP_RUNNER_TARGET_* words go
4. `.claude/commands/flow/doctor.md` - 2 `-m` launches, the `-c` detect block, and doctor-ci through --existing-env
5. `.claude/commands/flow/finish.md` - 2 launches
6. `scripts/cpp-python.sh` - the --existing-env mode
7. `docs/scripts/cpp-python.md` - the mode and why it exists
8. `tests/test_cpp_python_launcher.py` - the mode runs the module, never starts uv, refuses when absent, accepts the usual symlinked interpreter
9. `lib/antigravity_commands.py` - four anchor source strings
10. `tests/test_flow_command_import_isolation.py` - detector and scans deleted; reproductions and the three anchor tests kept and re-pinned
11. `tests/test_command_launcher_doc_scan.py` - scope gains .claude/commands/flow; exact counts for the five docs
12. `tests/test_cicd_launch_handoff.py` - credit the launcher; negative cases
13. `docs/measurements/runner-target-path-1801.md` - the committed launch inventory, regenerated
14. `tests/test_check_claude_md_behavior.py` - the step ledger's replacement chain
15. `tests/fixtures/flow-command-steps.fixture` - the two ledger rows
16. `tests/test_cicd_verify_invocation.py` - the flow verify guard pins the launcher spellings
17. `tests/test_cpp_init_preflight.py` - the flow/auto site check only
18. `tests/test_step9_verify_executes.py` - extractor shapes and mutation controls
19. `tests/fixtures/step9_verify_contract/blind_extractor.py` - the blind anchor's shape
20. `tests/test_flow_finish_security_fallback.py` - the stand-in checkout carries the launcher
21. `tests/test_flow_deploy_target.py` - the same, and the location assertion reads --project
22. `controls/antigravity-skill-build/codex-baseline.json` - re-derived in a fresh umask-022 clone

Scope: 22 files; about 16 doc lines, 60 lines of launcher, a net deletion of about 700 test lines.
Risks: the launch-handoff inventory; AGY anchors must match byte for byte; the stub-uv fixtures; the shared test files overlap #2223, which merges main after this lands.

### Lanes for this change

| Lane | Disposition | Values / evidence |
|---|---|---|
| Checkout | will test | main checkout (temporary consumer repositories, and this run's standalone clone); linked worktree is not tested by this change (covered for the launcher in #2233) |
| Harness | will test | Claude install (the flow documents' own blocks run), Codex install (real generation and the launch inventory over the mirrors), real AGY build |
| Driver | not applicable | no driver parity verb changed |
| Coordination | not applicable | no coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | will test | a repository that has adopted a feature's file or record (adopted clean consumer) and one that has not (consumer with decoy lib/ modules) |
| Toolchain version | not covered | host and CI pinned uv and Python only |
| Clone shape | not applicable | no history inspection |
| Run location | will test | invoked from the CPP root (scans) and from another directory (documents' blocks run in a consumer repository) |
| Gate target | will test | CPP itself and a consumer with its own interpreter and PATH (the deploy-runner UV_PROJECT_ENVIRONMENT and PATH test) |
| Wave role state | not applicable | no registry or role code touched |
| CI shape identity | not applicable | no CI-shape harness change; demonstrated by the PR pipeline |
| Source permissions | will test | codex-baseline.json re-derived under umask 022 in a fresh clone |
| Home and temporary paths | will test | throwaway HOME under tmp_path |
| Tool discovery | will test | a recording uv outside the project, and real uv |
| CI environment | not applicable | no CI=true branching |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | real generation of the flow mirrors, scanned and inventoried |
| Reader: `lib/antigravity_commands.py` | tested against real output | real AGY build; anchor drift and duplicate tests |
| Reader: `tests/test_cicd_launch_handoff.py` | tested against real output | the committed inventory against the real sources and mirrors |
| Reader: `lib/cicd/__main__.py` | tested against real output | the deploy-runner test runs a real lib.cicd run through the launcher |
| Reader: `scripts/check-claude-md-behavior.py` | tested against real output | the flow-auto step ledger against the real document |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | make command-docs-budget-check |
