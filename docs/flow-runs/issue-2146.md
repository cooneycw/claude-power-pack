# Flow run record - issue #2146

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=d8a7ee1a1f8f4eda917654d682aa9937 -->
## Run 1

- Run-id:            d8a7ee1a1f8f4eda917654d682aa9937
- Run-start:         b91bd70a3e574621d361c7542427170b34d23bdd
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (explicit "approve 2146" in session, 2026-12-19)
- Recorded at:       2026-12-19T19:45:00Z

### Section B evidence
none - verified at b91bd70a: `scripts/flow-finish-gate.sh` has no `--pre-review` flag and `.claude/commands/flow/auto.md`, `templates/delegated-driver-core.md`, `.claude/commands/agy/auto.md`, and `lib/antigravity_commands.py` invoke counter-model review before running the full deterministic `finish` quality-gate plan or affected `#: NEGATIVE-CONTROL:` checks.

### Section C - the approved plan
1. `scripts/flow-finish-gate.sh` - add `--pre-review` mode (mutually exclusive with `--enrolment-only`, `--check-summary`, `--branch`, and non-`finish` `--plan` -> exit 2), skip counter-model enrolment with `FLOW_FINISH_GATE_COUNTER_MODEL: not-applicable: --pre-review runs deterministic gates before counter-model review`, discover and execute affected `scripts/check-negative-controls.py --strict --control <c>` controls before emitting any passing verdict in `verdict()`, document `--pre-review` in the usage header, and treat a dangling `docs/measurements/counter-model` symlink as enrolled/evaluated rather than `not-enrolled`
2. `.claude/commands/flow/auto.md` - require `~/.claude/scripts/flow-finish-gate.sh --pre-review` before Step 5 counter-model review and before re-review passes after code fixes while keeping bare `flow-finish-gate.sh` post-receipt
3. `templates/delegated-driver-core.md` - require `~/.claude/scripts/flow-finish-gate.sh --pre-review` before Step 5 review across delegated drivers while keeping post-receipt gates intact
4. `.claude/commands/codex/auto.md` - re-vendor from `templates/delegated-driver-core.md` within command word budget
5. `.claude/commands/qwen/auto.md` - re-vendor from `templates/delegated-driver-core.md` within command word budget
6. `.claude/commands/gemma/auto.md` - re-vendor from `templates/delegated-driver-core.md` within command word budget
7. `.claude/commands/copilot/auto.md` - re-vendor from `templates/delegated-driver-core.md` within command word budget
8. `.claude/commands/agy/auto.md` - require `~/.claude/scripts/flow-finish-gate.sh --pre-review` before Step 5 counter-model review while keeping post-receipt `flow-finish-gate.sh`
9. `lib/antigravity_commands.py` - bind `flow-finish-gate.sh --pre-review` inside AGY `flow-auto` with `_flow_enter_wt` and regenerate `antigravity/skills/`
10. `controls/counter-model-enrolment/control.json` - register `good-pre-review-not-enforced`, `bad-pre-review-failing-control`, and `bad-dangling-receipt-dir-symlink` cases
11. `controls/counter-model-enrolment/cases/good-pre-review-not-enforced/setup.sh` - enrolled repo without receipt passing `--pre-review`
12. `controls/counter-model-enrolment/cases/bad-pre-review-failing-control/setup.sh` - enrolled repo under `--pre-review` failing closed when an affected negative control fails
13. `controls/counter-model-enrolment/cases/bad-dangling-receipt-dir-symlink/setup.sh` - dangling `docs/measurements/counter-model` symlink failing closed under bare `flow-finish-gate.sh`
14. `controls/antigravity-skill-build/codex-baseline.json` - update attributed input deltas for bundled `scripts/flow-finish-gate.sh`, `flow-auto/SKILL.md`, and `SHA256SUMS`
15. `tests/test_flow_finish_gate.py` - regression and negative-control tests covering `--pre-review` execution without receipt, affected control discovery (`#: NEGATIVE-CONTROL:` markers and `controls/<name>/` edits), fail-closed behavior on failing/unknown controls, exit-2 flag conflicts, bare `flow-finish-gate.sh` enrolment preservation, and dangling-symlink refusal

### Lanes for this change

Reader search: `grep -rn "flow-finish-gate" scripts/ lib/ tests/ .claude/commands/ templates/` (positive hits: `scripts/flow-finish-gate.sh`, `scripts/check-doc-helper-flags.py`, `scripts/check-driver-parity.py`, `scripts/codex-skill-sync.py`, `scripts/antigravity-skill-sync.py`, `lib/antigravity_commands.py`, `controls/counter-model-enrolment`, `tests/test_flow_finish_gate.py`).

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree (`claude-power-pack-issue-2146-...`) and disposable `tmp_path` git repositories; main checkout not covered separately |
| Harness | will test - Claude/AGY (`flow-finish-gate.sh`, `antigravity-skill-sync.py`, `test_antigravity_command_skills.py`); Codex install parity via `codex-skill-sync.py` and `test_antigravity_codex_parity.py` |
| Driver | will test - `/flow:auto`, delegated `auto.md` drivers (`codex`/`qwen`/`gemma`/`copilot`), `/agy:auto`, and AGY `flow-auto` via `check-driver-parity.py`, `check-claude-md-budget.py --commands`, and `check-doc-helper-flags.py` |
| Coordination | will test - without kyle (in disposable fixture repos and unit tests); with kyle covered by existing coordination tests in `tests/test_flow_finish_gate.py` |
| CI provider | not covered - local verification until PR Woodpecker CI |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not (repos with and without `docs/measurements/counter-model` and `scripts/check-negative-controls.py`, plus dangling `docs/measurements/counter-model` symlink) |
| Toolchain version | will test - the host or container's installed versions (Python 3.11 / bash / git); ci's pinned uv and python not covered locally until PR CI |
| Clone shape | will test - full clone with `origin/main`, single-branch repo without `origin/*` (`HEAD^` fallback), and `ci-shape-check` depth-1/tree:0 lanes |
| Run location | will test - invoked from the cpp root and from another directory (`tmp_path` fixture repositories) |
| Gate target | will test - CPP itself (`scripts/flow-finish-gate.sh --pre-review` live before Pass 1 review, plus `check-negative-controls.py --strict --control controls/counter-model-enrolment`) |
| Wave role state | not applicable - wave registry and roles unchanged |
| CI shape identity | will test - non-root local (`ci-shape-check` local tier); uid 0 image not covered locally |
| Source permissions | will test - `umask 0022` and `codex-skill-sync.py` / `antigravity-skill-sync.py` mode checks |
| Home and temporary paths | will test - private temporary `HOME` and `TMPDIR` inside `tests/test_flow_finish_gate.py` and `controls/counter-model-enrolment` |
| Tool discovery | will test - host `PATH` and fallback lane (`FLOW_GATE_CPP_DIR=""`) |
| CI environment | not covered - local runs have `CI` unset; Woodpecker CI runs on PR |
| Reader: `scripts/check-doc-helper-flags.py` | tested against real output - verifies `--pre-review` in `scripts/flow-finish-gate.sh` usage header matches every command-doc invocation |
| Reader: `scripts/check-driver-parity.py` | tested against real output - verifies all drivers and generated AGY `flow-auto` stay in parity |
| Reader: `controls/counter-model-enrolment` | tested against real output - runs `check-negative-controls.py --strict --control controls/counter-model-enrolment` against live gate and anchor |
| Reader: `scripts/codex-skill-sync.py` & `scripts/antigravity-skill-sync.py` | tested against real output - regenerates `codex/skills/` and `antigravity/skills/` and verifies parity tests |
