# Lanes demonstrated - issue #2208

Verified on branch `issue-2208-security-flow-commands-finish-deploy-check-fallbac` after merging `origin/main` (`c457c88e`) and re-deriving `controls/antigravity-skill-build/codex-baseline.json` in a fresh `umask 022` clone.

| Lane | Status | Evidence |
|---|---|---|
| Checkout | demonstrated | Linked worktree (`claude-power-pack-issue-2208-...`) plus temp consumer git repos in `tests/test_flow_command_import_isolation.py` (`65 passed`) |
| Harness | demonstrated | Claude (`.claude/commands/flow/*.md`), Codex (`codex-skill-sync.py --write` / `--check` + `codex-baseline.json`), AGY (`lib/antigravity_commands.py` + `tests/test_antigravity_command_skills.py`), Qwen (`lib/qwen_commands.py` + `tests/test_qwen_command_skills.py`) |
| Driver | not applicable | Updates fallback command invocations in flow docs only, not delegated-driver parity verbs |
| Coordination | not applicable | No Kyle/wave coordination code or protocol touched |
| CI provider | not applicable | No CI provider detection or workflow generation touched |
| Project state | demonstrated | Adopted clean consumer positive fallback test plus unconfigured consumer with malicious `lib/security.py` / `lib/cicd.py` + CRITICAL finding in `tests/test_flow_command_import_isolation.py` |
| Toolchain version | not covered | Uses host/CI pinned Python 3.11 + `uv` (`-P` requires Python 3.11+, matching CPP floor); CI has no version matrix |
| Clone shape | not applicable | No git-history or shallow-clone inspection changed |
| Run location | demonstrated | Doc-scan and skill-build tests run from CPP root; fallback blocks executed with `cwd=<consumer-repo>` outside `CPP_DIR` including space-containing paths |
| Gate target | demonstrated | CPP repo finish gate (`flow-finish-gate.sh`) plus consumer checkout with own venv/`.pth` canary (`UV_PROJECT_ENVIRONMENT`/`VIRTUAL_ENV`), PATH, and shadowing `lib/security.py`/`lib/cicd.py` |
| Wave role state | not applicable | No wave registry or role lifecycle code touched |
| CI shape identity | demonstrated | `CI_SHAPE_REVIEW: GOOD` (tier=local) in Codex Pass 1 & Pass 2; final verification through slotted `flow-finish-gate.sh` |
| Source permissions | demonstrated | `controls/antigravity-skill-build/codex-baseline.json` re-derived under `umask 022` in fresh clone via `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` |
| Home and temporary paths | demonstrated | All tests isolate `HOME`, `FIXTURE_OPT`, and `FLOW_STATE_FILE` under `tmp_path` |
| Tool discovery | demonstrated | `UV_STUB` PATH tests (`test_flow_finish_security_fallback.py`, `test_flow_deploy_target.py`) plus real `uv` discovery via `uv_child_env()` |
| CI environment | not applicable | No `CI=true` branching changed |
| Reader: `scripts/codex-skill-sync.py` | demonstrated | `tests/test_flow_command_import_isolation.py` runs real generation and scans emitted `flow-*/reference.md`; `scripts/codex-skill-sync.py --check` passes |
| Reader: `lib/antigravity_commands.py` | demonstrated | `tests/test_antigravity_command_skills.py` and per-anchor drift tests in `tests/test_flow_command_import_isolation.py` verify every anchor and execute rendered `flow-check/SKILL.md` |
| Reader: `lib/qwen_commands.py` | demonstrated | `tests/test_flow_command_import_isolation.py` and `tests/test_qwen_command_skills.py` run real Qwen `build(head())` |
| Reader: `controls/antigravity-skill-build` | demonstrated | `scripts/check-negative-controls.py --control controls/antigravity-skill-build` -> `PASS` (`tracked`) |
| Reader: `tests/test_cicd_launch_handoff.py` | demonstrated | Full `complete_inventory(ROOT)` over `.claude/commands/**` and generated `codex/skills/**` |
| Reader: `tests/test_flow_finish_security_fallback.py` | demonstrated | Executes verbatim bash fallback extracted from `.claude/commands/flow/finish.md` |
| Reader: `tests/test_flow_deploy_target.py` | demonstrated | Executes verbatim bash blocks extracted from `.claude/commands/flow/deploy.md` |
| Reader: `tests/test_pythonpath_lib_depth.py` | demonstrated | Scans `.claude/commands/**` directly |

## Additional notes (Codex Pass 2 plan-bookkeeping & scope split)
- Scope split: `.claude/commands/flow/**` (14 invocations across 5 files) is delivered here; the 26 non-flow command docs are tracked in `#2223`.
- Non-flow documentation reader note for `#2223`: `docs/reference/flow-auto-rationale.md:1922,1933` references historical `-m lib.` examples outside `.claude/commands/flow/**` and is left for `#2223`.
- Direct execution of `flow/auto.md` and `flow/doctor.md` fallback snippets is covered by exact-inventory + flag/env structural assertions in `tests/test_flow_command_import_isolation.py` and `tests/test_cicd_launch_handoff.py` (subprocess shadowing tests execute `finish.md`, `check.md`, and `deploy.md`).
