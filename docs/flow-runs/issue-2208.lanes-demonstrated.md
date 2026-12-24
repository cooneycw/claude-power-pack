<!-- lanes-demonstrated run=6d01dadee8ad4371b3b79b2d1a400444 plan=38260dbeb67fbfa0a41b7e3b63960f0f96219fc9e0fca077219984ea3bed612c -->

Run 2 (the launcher rework). Run 1's rows, for the inline shape that never shipped, are kept below as history.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | main checkout: temporary consumer repositories with a real `git init` (`tests/test_flow_command_import_isolation.py`, `tests/test_flow_deploy_target.py`), and this run's standalone clone. Linked worktree not tested by this change (covered for the launcher by #2233's `tests/test_cpp_python_launcher.py`) |
| Harness | passed | Claude install: the flow documents' own blocks run through the launcher (`tests/test_flow_command_import_isolation.py`, 11 tests; `tests/test_flow_finish_security_fallback.py`; `tests/test_flow_deploy_target.py`). Codex install: real generation scanned and inventoried (`tests/test_command_launcher_doc_scan.py`, `tests/test_cicd_launch_handoff.py`, `tests/test_driver_parity.py`). AGY: real build, anchor drift and duplicate tests, and the generated `flow-check` skill's block executed |
| Driver | not applicable | no driver parity verb changed; the parity table gains four exempt rows for the launcher, since delegated drivers never run the Step 7b deploy |
| Coordination | not applicable | no coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | passed | a repository that has adopted a feature's file or record (`test_adopted_clean_consumer_passes_fallbacks_despite_decoy_lib_modules`) and one that has not (the consumer with decoy `lib/security.py` and `lib/cicd.py`) |
| Toolchain version | not covered | host and CI pinned uv and Python only |
| Clone shape | not applicable | no history inspection |
| Run location | passed | invoked from the CPP root (the scans, inventory and parity checks) and from another directory (every document block runs with its working directory in a consumer repository) |
| Gate target | passed | CPP itself (the finish gate on pretest50) and a consumer with its own interpreter and PATH: `test_deploy_runner_preserves_consumer_uv_project_environment_and_path` runs a real `lib.cicd run --plan deploy` through the launcher and its target sees the consumer's `UV_PROJECT_ENVIRONMENT` and the caller's whole `PATH` |
| Wave role state | not applicable | no registry or role code touched |
| CI shape identity | demonstrated by the PR pipeline, recorded in the PR body | - |
| Source permissions | passed | `codex-baseline.json` re-derived by `attribute-input-delta.py` in a fresh clone under umask 022 (the derivation is run by hand at each baseline turn; `tests/test_antigravity_codex_parity.py` compares the generated members' hashes and modes, green on pretest50, which runs under umask 022) |
| Home and temporary paths | passed | throwaway HOME under `tmp_path` in every runtime test; a temporary directory containing a space is handled by the deploy location assertion |
| Tool discovery | passed | a recording uv outside the project (`tests/test_flow_finish_security_fallback.py`, `tests/test_flow_deploy_target.py`) and real uv (`tests/test_flow_command_import_isolation.py`); `--existing-env` proved never to start a trusted uv |
| CI environment | not applicable | no `CI=true` branching |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | real generation of the flow mirrors, scanned and inventoried |
| Reader: `lib/antigravity_commands.py` | tested against real output | real AGY build; four drift cases, one duplicate; emitted prefixes pinned by literal text |
| Reader: `tests/test_cicd_launch_handoff.py` | tested against real output | the committed inventory against the real sources and mirrors (132 rows, 0 errors) |
| Reader: `lib/cicd/__main__.py` | tested against real output | the deploy-runner test: a real `lib.cicd run` through the launcher, the caller's whole PATH restored for the target |
| Reader: `scripts/check-claude-md-behavior.py` | tested against real output | the flow-auto step ledger against the real document |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | `make command-docs-budget-check` |
| Reader: `scripts/check-driver-parity.py` with `controls/driver-parity` (added after the plan) | tested against real output | the real generated flow-auto skill; control `--strict` PASS with two GOOD and four BAD launcher cases; the helper's quoting rule pinned directly |
| Reader: `tests/test_command_launcher_doc_scan.py`, `tests/test_cicd_verify_invocation.py`, `tests/test_cpp_init_preflight.py`, `tests/test_step9_verify_executes.py`, `tests/test_check_claude_md_behavior.py`, `tests/test_flow_finish_security_fallback.py`, `tests/test_flow_deploy_target.py`, `tests/test_flow_command_import_isolation.py` (readers of the changed command text; added after the plan) | tested against real output | each reads or runs the real documents |
| Reader: `tests/test_cpp_python_launcher.py` and `flow/doctor.md` (the `--existing-env` mode and its one call site; added after the plan) | tested against real output | the mode's tests, and the call-site pin on the real document |
| Reader: `controls/antigravity-skill-build` (the changed generated artifacts; added after the plan) | tested against real output | the baseline derivation and `tests/test_antigravity_codex_parity.py` |
| Reader: `lib/qwen_commands.py`, `tests/test_pythonpath_lib_depth.py`, `tests/test_antigravity_command_skills.py` (named by run 1) | tested against real output | their suites on pretest50; Qwen packages only `flow-check` of these documents |
| Reader: harness allowed-tools matcher | not covered | `flow/check.md` and `flow/doctor.md` gained the launcher pattern; how the harness matches it is unmeasured. Owner verifies `/flow:check` and `/flow:doctor` run without a new permission prompt |

Changed after approval, each on the orchestrator's ruling: `flow/merge.md` joined the scope (its prose told the reader to run `python -m lib.cicd flow-host` directly; native review), and the scan now reads inline code spans in prose; `scripts/check-driver-parity.py` credits the launcher at its exact `$CPP_DIR` address as a checkout launch, with four exempt rows in `docs/agents/driver-parity.json`.

Measured for the second of these: with the launcher ABSENT from the discovered checkout, the finish and deploy security fallbacks stop as a gate failure (`STOP: scan did not pass (exit 127)`), never a pass or a skip (`test_a_checkout_without_the_launcher_is_a_gate_failure_never_a_pass`, `test_a_checkout_without_the_launcher_stops_the_deploy`).

Readers `tests/test_driver_parity.py` and `tests/test_antigravity_codex_parity.py` consume the changed parity and generated-artifact contracts; both run against the real generated output. The Gate target lane's CPP half and the Source permissions lane rest on the finish gate run on pretest50 and the fresh-clone derivation, which are runs, not tests in this diff.

Not fixed here, recorded: a launcher refusal (exit 64) around the Step 7b deploy is classified `proceed/review` by the document's existing verdict expression, as any non-1 exit already was; and checkout discovery selects the first checkout with `lib/security/__init__.py`, which may be an older one without the launcher.

---

# Lanes demonstrated - issue #2208

Verified on branch `issue-2208-security-flow-commands-finish-deploy-check-fallbac` after merging `origin/main` (`c457c88e`) and re-deriving `controls/antigravity-skill-build/codex-baseline.json` in a fresh `umask 022` clone.

<!-- lanes-demonstrated run=36ff24934d45479c82c251ea6952ee1a plan=f40a549dc388a8a2224dd8e107f32c56008d748313a61efd87d8ad7d862ca93c -->
| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`claude-power-pack-issue-2208-...`) plus temp consumer git repos in `tests/test_flow_command_import_isolation.py` (`65 passed`) |
| Harness | passed | Claude (`.claude/commands/flow/*.md`), Codex (`codex-skill-sync.py --write` / `--check` + `codex-baseline.json`), AGY (`lib/antigravity_commands.py` + `tests/test_antigravity_command_skills.py`), Qwen (`lib/qwen_commands.py` + `tests/test_qwen_command_skills.py`) |
| Project state | passed | Adopted clean consumer positive fallback test plus unconfigured consumer with malicious `lib/security.py` / `lib/cicd.py` + CRITICAL finding in `tests/test_flow_command_import_isolation.py` |
| Run location | passed | Doc-scan and skill-build tests run from CPP root; fallback blocks executed with `cwd=<consumer-repo>` outside `CPP_DIR` including space-containing paths |
| Gate target | passed | CPP repo finish gate (`flow-finish-gate.sh`) plus consumer checkout with own venv/`.pth` canary (`UV_PROJECT_ENVIRONMENT`/`VIRTUAL_ENV`), PATH, and shadowing `lib/security.py`/`lib/cicd.py` |
| Source permissions | passed | `controls/antigravity-skill-build/codex-baseline.json` re-derived under `umask 022` in fresh clone via `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` and verified by `controls/antigravity-skill-build` (`PASS`) |
| Home and temporary paths | passed | All tests isolate `HOME`, `FIXTURE_OPT`, and `FLOW_STATE_FILE` under `tmp_path` |
| Tool discovery | passed | `UV_STUB` PATH tests (`test_flow_finish_security_fallback.py`, `test_flow_deploy_target.py`) plus real `uv` discovery via `uv_child_env()` |
| Reader: `scripts/codex-skill-sync.py` | passed | `tests/test_flow_command_import_isolation.py` runs real generation and scans emitted `flow-*/reference.md`; `scripts/codex-skill-sync.py --check` passes |
| Reader: `lib/antigravity_commands.py` | passed | `tests/test_antigravity_command_skills.py` and per-anchor drift tests in `tests/test_flow_command_import_isolation.py` verify every anchor and execute rendered `flow-check/SKILL.md` |
| Reader: `lib/qwen_commands.py` | passed | `tests/test_flow_command_import_isolation.py` and `tests/test_qwen_command_skills.py` run real Qwen `build(head())` |
| Reader: `controls/antigravity-skill-build` | passed | `scripts/check-negative-controls.py --control controls/antigravity-skill-build` -> `PASS` (`tracked`) |
| Reader: `tests/test_cicd_launch_handoff.py` | passed | Full `complete_inventory(ROOT)` over `.claude/commands/**` and generated `codex/skills/**` |
| Reader: `tests/test_flow_finish_security_fallback.py` | passed | Executes verbatim bash fallback extracted from `.claude/commands/flow/finish.md` |
| Reader: `tests/test_flow_deploy_target.py` | passed | Executes verbatim bash blocks extracted from `.claude/commands/flow/deploy.md` |
| Reader: `tests/test_pythonpath_lib_depth.py` | passed | Scans `.claude/commands/**` directly |

## Additional notes (Codex Pass 2 plan-bookkeeping & scope split)
- Scope split: `.claude/commands/flow/**` (14 invocations across 5 files) is delivered here; the 26 non-flow command docs are tracked in `#2223`.
- Non-flow documentation reader note for `#2223`: `docs/reference/flow-auto-rationale.md:1922,1933` references historical `-m lib.` examples outside `.claude/commands/flow/**` and is left for `#2223`.
- Direct execution of `flow/auto.md` and `flow/doctor.md` fallback snippets is covered by exact-inventory + flag/env structural assertions in `tests/test_flow_command_import_isolation.py` and `tests/test_cicd_launch_handoff.py` (subprocess shadowing tests execute `finish.md`, `check.md`, and `deploy.md`).
