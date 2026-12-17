# Flow run record - issue #2117

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=524fb18bb23a4390a558a5cffffd329e -->
## Run 1

- Run-id:            524fb18bb23a4390a558a5cffffd329e
- Run-start:         6221a709d677681361bd4fc0aec6bcd175559d22
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (session authorization for CPP AGY wave #2115/#2117/#2109/#2137/#2138, 2026-12-17)
- Recorded at:       2026-12-17T16:48:30Z

### Section B evidence
none - verified at 6221a709: `.claude/commands/codex/ask.md` Step 2 passes neither `--json` nor a stream redirection, Long-running delegations mixes stderr into `$LOG` without `--json`, Step 3 omits `rollout-model` attribution, and 18 executable `CLAUDE_PLUGIN_ROOT` fallback expansions across `codex/ask.md`, delegated driver templates/commands, `flow/{doctor,repair}.md`, `scripts/codex-review-run.sh`, and `scripts/flow-finish-gate.sh` expand unset or empty `CLAUDE_PLUGIN_ROOT` to `/scripts/...`.

### Section C - the approved plan
1. `.claude/commands/codex/ask.md` - capture `--json` output in per-invocation `$STREAM` alongside `$ANSWER` in Step 2, Option pipes/resumes, and Long-running delegations (separating stderr to `$ERR`), attribute `$MODEL` via `counter-model-receipt.py rollout-model --exec-log "$STREAM"` in Step 3 using a `${CLAUDE_PLUGIN_ROOT:+...}` guarded lookup loop, and trim duplicate Options prose within the 1613-word budget
2. `templates/delegated-driver-values/codex.md` - guard `CLAUDE_PLUGIN_ROOT` fallback with `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}`
3. `templates/delegated-driver-values/copilot.md` - guard `CLAUDE_PLUGIN_ROOT` fallbacks with `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}`
4. `templates/delegated-driver-values/gemma.md` - guard `CLAUDE_PLUGIN_ROOT` fallback with `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}`
5. `templates/delegated-driver-values/qwen.md` - guard `CLAUDE_PLUGIN_ROOT` fallback with `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}`
6. `.claude/commands/codex/auto.md` - re-vendored from `templates/delegated-driver-values/codex.md`
7. `.claude/commands/copilot/auto.md` - re-vendored from `templates/delegated-driver-values/copilot.md`
8. `.claude/commands/gemma/auto.md` - re-vendored from `templates/delegated-driver-values/gemma.md`
9. `.claude/commands/qwen/auto.md` - re-vendored from `templates/delegated-driver-values/qwen.md`
10. `.claude/commands/flow/doctor.md` - guard `CLAUDE_PLUGIN_ROOT` helper fallback with `[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]` and `${CLAUDE_PLUGIN_ROOT:+...}` within word budget
11. `.claude/commands/flow/repair.md` - guard `CLAUDE_PLUGIN_ROOT` helper fallback with `[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]` and `${CLAUDE_PLUGIN_ROOT:+...}` within word budget
12. `scripts/codex-review-run.sh` - guard all three `CM_RECEIPT` `CLAUDE_PLUGIN_ROOT` fallbacks with `${CLAUDE_PLUGIN_ROOT:+...}`
13. `scripts/flow-finish-gate.sh` - guard `_gate_lib_dir` / `_gate_lib` and `CM_RECEIPT_HELPER` `CLAUDE_PLUGIN_ROOT` fallbacks with `${CLAUDE_PLUGIN_ROOT:+...}`
14. `controls/antigravity-skill-build/codex-baseline.json` - re-attribute bundled Codex mirror digests for the guarded helper and command inputs
15. `tests/test_codex_ask.py` - regression tests executing canonical and generated-AGY `/codex:ask` procedures against recorded Codex streams and verifying unset/empty `CLAUDE_PLUGIN_ROOT` skips `/scripts/...` across the repository
16. `docs/flow-runs/issue-2117.lanes-demonstrated.md` - demonstrated lanes and changed-output readers table

### Lanes for this change

Reader search: `grep -rn "codex/ask\|rollout-model\|CLAUDE_PLUGIN_ROOT" lib/ scripts/ tests/` (positive hits: `lib/antigravity_commands.py`, `scripts/counter-model-receipt.py`, `scripts/codex-skill-sync.py`).

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree (`claude-power-pack-issue-2117-codex-ask-stream-attribution`) and isolated `tmp_path` execution directories; main checkout not covered separately |
| Harness | will test - Claude install (`~/.claude/scripts/counter-model-receipt.py` and generated AGY `codex-ask` command skill via `build_commands`); Codex install tested via `test_antigravity_codex_parity.py` |
| Driver | will test - `/flow:auto` (and `/codex:ask` canonical + generated AGY skill, plus re-vendored delegated drivers via `test_copilot.py`); live delegated child runs not covered |
| Coordination | not applicable - no `kyle-lock` coordination change |
| CI provider | not covered - local verification until PR Woodpecker CI |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not (`HOME` with `~/.claude/scripts/counter-model-receipt.py` present vs absent, `CLAUDE_PLUGIN_ROOT` set vs unset/empty) |
| Toolchain version | will test - host installed Python 3.11 / Bash / Git; CI's pinned uv and Python not covered until PR CI |
| Clone shape | will test - a full clone with all refs; `depth-1` and `depth-1` with `filter=tree:0` covered by `ci-shape-check` during review |
| Run location | will test - invoked from the CPP root and from external scratch `tmp_path` directories |
| Gate target | will test - CPP itself; a consumer with its own interpreter and PATH not covered |
| Wave role state | not applicable - wave registry and roles unchanged |
| CI shape identity | will test - non-root local (`ci-shape-check` local tier); real uid 0 pinned image not covered locally |
| Source permissions | will test - ordinary umask (`0022`) and `0002` parity test; `0666`/`0777` covered by `ci-shape-check` |
| Home and temporary paths | will test - private temporary `HOME`, `CODEX_HOME`, and `TMPDIR`; symlink `TMPDIR` not covered separately |
| Tool discovery | will test - host `PATH` and fake `codex` binary shims in `test_codex_ask.py` |
| CI environment | not covered - local runs have `CI` unset (`ci-shape-check` exercises `CI=true`); Woodpecker CI runs on PR |
| Reader: `lib/antigravity_commands.py` (`build_commands`) | tested against real output - `test_codex_ask.py` renders `.claude/commands/codex/ask.md` through `Snapshot` + `build_commands` and executes the generated `SKILL.md` bash blocks |
| Reader: `scripts/counter-model-receipt.py` (`rollout-model`) | tested against real output - `test_codex_ask.py` feeds the captured `--json` `$STREAM` from both default and long-running procedures into real `counter-model-receipt.py rollout-model` |
| Reader: `scripts/codex-skill-sync.py` | tested against real output - `test_antigravity_codex_parity.py` builds all 80 Codex skills and verifies exact attributed digests |
