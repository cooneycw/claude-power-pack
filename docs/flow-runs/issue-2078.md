# Flow run record - issue #2078

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=5f2740ef59684d91b66754baab4e606a -->
## Run 1

- Run-id:            5f2740ef59684d91b66754baab4e606a
- Run-start:         b4243bf37ddae7180fd1a3e1cfb0c0fa0cd464c4
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Stage 1b GO (#2078 Slice 2 / #2078-B: Qwen global rules ~/.qwen/QWEN.md)

### Section B evidence
Issue #2078 Slice 2 (#2078-B) delivers Option B managed global rules for Qwen Code `0.15.10` (`~/.qwen/QWEN.md` built from `~/.claude/CLAUDE.md` verbatim plus optional host-local `~/.qwen/QWEN.local.md`), mirroring `scripts/codex-global-agents.py` (#1441) while incorporating full root-to-leaf `O_NOFOLLOW` confinement, non-blocking regular-file checks, advisory coordination locking (`~/.qwen/.cpp-skill-install.lock`) acquired before reading, strict canonical header verification, lexical+physical deferral checks, restrictive backup permissions (`existing_mode & 0o600`), coexisting `~/.qwen/AGENTS.md` reporting (verified live on `qwen 0.15.10` across two temp git repos), and a strict negative control (`controls/qwen-global-rules`) while leaving `lib/host_update/` and `scripts/mcp-drift.py` untouched for zero merge overlap with `#1890`/`#1891`/`#2078-A`.

### Section C - the approved plan
1. `lib/qwen_global_rules.py` - implement Option B global rules builder, checker, and writer for `~/.qwen/QWEN.md` with root-to-leaf `O_NOFOLLOW` confinement, non-blocking `S_ISREG` reads, coordination lock acquisition before reads, unlocked snapshot consistency check, strict canonical header parsing, lexical+physical deferral matching, restrictive `existing_mode & 0o600` adoption backups, umask-respecting atomic writes, and coexisting `~/.qwen/AGENTS.md` reporting.
2. `scripts/qwen-global-rules.py` - CLI entry point (`--check`/`--write`/`--adopt`/`--selected`/`--home`/`--qwen-config`/`--defer-surface`/`--lock-timeout`/`--quiet`/`--json`) with `#: HOST-SURFACE:` and `#: NEGATIVE-CONTROL: controls/qwen-global-rules` declarations and fail-closed explicit input validation.
3. `controls/qwen-global-rules/` - strict negative control (`control.json`, `PYTHONOPTIMIZE=1`-safe `run-case.py`, constructed blind anchor, 8 cases) exercising `scripts/qwen-global-rules.py`.
4. `controls/census.md` - register `qwen-global-rules.py` (`controls/qwen-global-rules`) in the instrument census.
5. `Makefile` - add `qwen-global-rules`, `qwen-global-rules-check`, `qwen-global-rules-controls`, and `test-qwen-global-rules` with `verify-coverage:` markers.
6. `docs/scripts.md` - index `qwen-global-rules` in the scripts inventory.
7. `docs/scripts/qwen-global-rules.md` - document `scripts/qwen-global-rules.py` behavior, verdicts, exit codes, and controls.
8. `docs/HOST_MANAGED_ARTIFACTS.md` - document Qwen global rules managed surface (`~/.qwen/QWEN.md`, backups, lock, and coexisting `AGENTS.md`).
9. `docs/measurements/qwen-global-rules-2078b.md` - record sanitized live `qwen 0.15.10` measurement across two unrelated temp git repos (sentinel present, sentinel removed, and `AGENTS.md` coexistence).
10. `tests/test_qwen_global_rules.py` - comprehensive test suite for build/classify/header-tampering, confinement (symlinked home/ancestors/targets), FIFO/non-regular/unreadable handling, lock contention and unlocked snapshot races, lexical+physical deferrals, `0400`/`0600` backup modes and umask preservation, `AGENTS.md` coexistence, and CLI validation under `PYTHONOPTIMIZE=1`.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated disposable homes in pytest and controls |
| Harness | not applicable | standalone Qwen global rules library/CLI; no `.claude/commands/**` edits in Slice 2 |
| Driver | not applicable | no delegated driver execution changes |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv and live `qwen 0.15.10` probe only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from repo root and from another directory (`tests/test_qwen_global_rules.py`, `controls/qwen-global-rules`) |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | disposable homes, root-to-leaf `O_NOFOLLOW` confinement, symlinked home/ancestor/FIFO refusal, restrictive `0400`/`0600` backup modes, umask preservation, lexical+physical deferral, and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |
