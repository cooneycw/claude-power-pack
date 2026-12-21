# Flow run record - issue #2176

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=95db4be98f144ddfa98671f364af546a -->
## Run 1

- Run-id:            95db4be98f144ddfa98671f364af546a
- Run-start:         c5bcd190829ab1bbd4f6537b98959233dc0f4ce4
- Issue:             #2176
- Base SHA:          c5bcd190829ab1bbd4f6537b98959233dc0f4ce4
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave claude-finish, GATE: GO-WITH-CONDITIONS #2176, outbox rev 15)
- Recorded at:       2026-12-21T18:47:00Z

### Section B evidence
Inspected since issue creation (2026-12-21T14:45:17Z):
- Commits (all): c5bcd190 (#2178 / #2165), eeafeb53 (#2174 / #2167); none touching `lib/antigravity_commands.py`, `.claude/commands/flow/wave.md`, `.claude/commands/flow/register.md`, `scripts/flow-wave-mailbox.sh`, `scripts/flow-wave-registry.sh`, or `antigravity/skills/README.md`.
- Merged PRs (since 2026-12-21): #2178, #2174, #2172, #2171 (none address #2176).
- Duplicate/superseding issues: none (#2176 open; #2145 closed original AGY packaging; #2078 closed Qwen adapter).
- Host sibling worktrees (unpushed commits touching target paths): none (`git worktree list --porcelain`).
- Tree verification at base c5bcd190: `lib/antigravity_commands.py:2960, 3034-3036`, `.claude/commands/flow/register.md:388`, `.claude/commands/flow/wave.md:356`, `scripts/flow-wave-mailbox.sh:2679`, `scripts/flow-wave-registry.sh:4607, 4639, 5295`, and `antigravity/skills/README.md:53` all still recommend or suggest native `send_message` without same-PID restriction or cross-process split-brain prohibition.

### Section C - the approved plan
1. `lib/antigravity_commands.py` - Update `_WAVE_SESSION`, `_wave_mailbox`, `_WAVE_AUTHORITY`, and `_WAVE_AGY` so generated AGY `flow-wave` and `flow-register` skills explicitly forbid cross-process native `send_message` across distinct `agy` PIDs (multi-terminal split-brain, #2176), restrict `send_message` strictly to single-process `--subagents` peers sharing the identical live `agy` ancestor PID (`FLOW_WAVE_PID`) on the same host with distinct conversation IDs, and clarify honest multi-terminal AGY identity verification without `send_message`. Keep all bounded acknowledgement patterns and `_adapt_wave` construct checks intact.
2. `.claude/commands/flow/register.md` - Update line 388 AGY section (preserving `agy 1.5.30`, `watch --peek`, `agy-passive`, and avoiding stray `\bsubagents?\b` / `\bSendMessage\b` matches) to restrict AGY-peer `send_message` strictly to same-process instances (identical `agy` ancestor PID), explicitly forbid cross-process `send_message` in multi-terminal mode (#2176), and clarify honest multi-terminal AGY identity verification.
3. `.claude/commands/flow/wave.md` - Update line 356 AGY section (preserving `agy 1.5.30`, `agy-passive`, `agy-watch`, and avoiding stray `\bsubagents?\b` / `\bSendMessage\b` matches) to scope AGY-peer `send_message` strictly to same-process instances (identical `agy` ancestor PID) and require mailbox-only `watch --peek` + explicit `ack` in multi-terminal mode (#2176).
4. `scripts/flow-wave-mailbox.sh` - Add `valid_agy_conversation_id()` and `resolve_agy_pid()` (matching `scripts/flow-wave-registry.sh`, honoring `FLOW_WAVE_AGY_ANCESTOR_PID` / `FLOW_WAVE_AGY_PID` positive-integer overrides) and parse recipient `FLOW_WAVE_PID`, `FLOW_WAVE_LIVENESS_BASIS`, and `FLOW_WAVE_AGY_ANCESTRY` from the existing `registry.sh get` call. Fail-closed require proven `agy` ancestry on both caller and recipient (never `unresolved`/`unknown`/`none`/`-`), identical positive-integer PID on the same host, live status, and distinct valid `ANTIGRAVITY_CONVERSATION_ID`s before mentioning same-instance `send_message`; otherwise emit mailbox-only `watch --peek` + explicit `ack` or human relay guidance without `send_message` (keeping `FLOW_MAILBOX_NOTIFY=agy-passive` and `FLOW_MAILBOX_NOTIFY_THREAD` unchanged).
5. `scripts/flow-wave-registry.sh` - Add fail-closed `agy_same_instance_as_caller()` enforcing identical proven `agy` ancestry on both caller and recipient (never `unresolved`/`unknown`/`none`/`-`), identical positive-integer PID on `SELF_HOST`, live status, and distinct valid `ANTIGRAVITY_CONVERSATION_ID`s. Update lines 4607, 4639, and 5295 so `WATCH_DEAF` omits `send_message` for non-same-PID roles and emits `same-instance AGY send_message` only for proven same-PID peers, and the line 5295 `NOTE for an 'agy PASSIVE' role` omits `send_message` for cross-PID-only waves and in mixed/same-PID waves explicitly restricts `send_message` to same-PID `--subagents` peers while warning that cross-process AGY is mailbox-only (#2176).
6. `antigravity/skills/README.md` - Update line 53 to state that native `send_message` is restricted to same-process `--subagents` peers (identical `agy` ancestor PID) while multi-terminal AGY peers use mailbox-only `watch --peek` + explicit `ack` (#2176).
7. `controls/antigravity-skill-build/codex-baseline.json` - Regenerate attributed Codex skill mirror checksum delta rows via `make codex-skills` and `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` for the updated mirrors (`flow-cleanup`, `flow-register`, `flow-wave`).
8. `tests/test_antigravity_command_skills.py` - Add regression tests asserting generated AGY `flow-wave` and `flow-register` skills explicitly prohibit cross-process `send_message` in multi-terminal mode, restrict `send_message` strictly to same-PID `--subagents`, and document honest multi-terminal AGY identity verification (red on `c5bcd190`, green after fix).
9. `tests/test_agy_wave_worker.py` - Add negative-control and regression tests (red on `c5bcd190`, green after fix) verifying `flow-wave-mailbox.sh send` and `flow-wave-registry.sh list` (pre-mailbox and in-use) omit `send_message` for different-PID AGY peers, non-AGY callers, unresolved-PID peers, and `other-host` peers, allow same-instance `send_message` only for distinct live conversations sharing the identical `agy` PID on the same host, handle mixed same-PID + cross-PID waves accurately per role and in the summary note, and verify `.claude/commands/flow/{register,wave}.md` carry the #2176 rule.

Scope: 9 files (~180-240 lines changed/added across Python generator, 2 shell helpers, 3 docs, baseline JSON, and 2 test suites).

Risks:
- Any test or consumer expecting literal `send_message` in `flow-wave-mailbox.sh send` or `flow-wave-registry.sh list` output for a non-same-PID caller would fail (audited via `git grep`: zero existing tests assert that; only `test_antigravity_command_skills.py` asserts `send_message` and `Recipient: "<conversation-id>"` in generated AGY skills, which stay present for same-PID `--subagents`).
- Worktree edits to `scripts/flow-wave-{mailbox,registry}.sh` intentionally leave `~/.claude/scripts/` untouched during the live wave; host installs update only after merge.

### Lanes for this change
LANE_FILE_AGE: fresh - last reviewed 37 days ago (threshold 60)

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (this #2176 worktree running targeted pytest, `make codex-skills`, and `make verify`); main checkout not run directly |
| Harness | will test | Claude install (canonical `.claude/commands/flow/{register,wave}.md` and `scripts/flow-wave-{mailbox,registry}.sh`) and Codex install (`make codex-skills` + `tests/test_codex_skill_sync.py` + `tests/test_antigravity_codex_parity.py` + `tests/test_antigravity_command_skills.py`) |
| Driver | not applicable | no `/flow:auto`, `/codex:auto`, `/qwen:auto`, or `/gemma:auto` driver-parity command verbs changed |
| Coordination | not applicable | wave transport hint changes are host-local and do not alter Kyle coordination behavior |
| CI provider | not applicable | no Woodpecker or GitHub Actions CI-provider helper output changes |
| Project state | not applicable | no repository adoption file or record schema changed |
| Toolchain version | will test | the host or container's installed versions (host bash, jq, flock, uv, Python via targeted pytest and `make verify`); CI's pinned uv and Python exercised on Woodpecker PR CI |
| Clone shape | not applicable | skill generation and wave helpers do not depend on shallow/partial clone depth |
| Run location | not applicable | scripts resolve siblings via `readlink -f "$0"` and tests resolve `ROOT` from `__file__`, independent of cwd |
| Gate target | not applicable | CPP itself; consumer-owned Python/PATH gate targets are unchanged |
| Wave role state | will test | a fresh role (fresh AGY registrations in same-PID, cross-PID, unresolved-PID, non-AGY, and mixed waves) and a released role returning to work (`test_agy_wave_worker.py` release/re-register lifecycle) |
| CI shape identity | not covered | local `ci-shape-check` tier `local` runs as non-root local; real uid 0 pinned image is exercised on Woodpecker's uid 0 CI image |
| Source permissions | not applicable | changes do not alter file permission handling (`umask 0022` used for local checks) |
| Home and temporary paths | not applicable | `FLOW_WAVE_REGISTRY_DIR` / `FLOW_WAVE_MAILBOX_DIR` test isolation unchanged |
| Tool discovery | will test | host PATH (`bash`, `jq`, `flock`, `python3` in `test_agy_wave_worker.py` and `test_antigravity_command_skills.py`); minimal runtime PATH with staged Git and Make covered via `ci-shape-check` |
| CI environment | will test | CI unset (local pytest) and CI=true (local `CI=true` targeted run + Woodpecker PR CI) |
| Reader: `lib/antigravity_commands.py` and `tests/test_antigravity_command_skills.py` (parse `.claude/commands/flow/{register,wave}.md` and build AGY skills; found via `git grep -n "flow/register\|flow/wave"`) | tested against real output | `tests/test_antigravity_command_skills.py` builds real `flow-wave` and `flow-register` packages from the edited canonical command docs and asserts bounded acknowledgements, anchors, and #2176 transport rules |
| Reader: `scripts/codex-skill-sync.py` and `controls/antigravity-skill-build/codex-baseline.json` (mirror `.claude/commands/flow/{register,wave}.md` and `scripts/flow-wave-{mailbox,registry}.sh`; found via `codex-skill-sync.py --list-mirrors`) | tested against real output | `make codex-skills`, `tests/test_codex_skill_sync.py`, and `tests/test_antigravity_codex_parity.py` verify the regenerated mirrors and updated attributed baseline |
| Reader: `tests/test_agy_wave_worker.py`, `tests/test_flow_wave_mailbox.py`, `tests/test_flow_wave_registry.py` (parse `FLOW_MAILBOX_*` and `FLOW_WAVE_*` outputs; found via `git grep -n "FLOW_MAILBOX_NOTIFY\|wake_route" tests/`) | tested against real output | all machine-readable keys (`FLOW_MAILBOX_NOTIFY=agy-passive`, `FLOW_MAILBOX_NOTIFY_THREAD`, `wake_route="agy-passive"`, `FLOW_WAVE_WATCH_UNARMED`) stay backward-compatible and tested against real script execution |
