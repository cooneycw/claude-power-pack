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
