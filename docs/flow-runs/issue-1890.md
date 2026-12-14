# Flow run record - issue #1890

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=42cd20396f0f423eb0040f0279cdfb7f -->
## Run 1

- Run-id:            42cd20396f0f423eb0040f0279cdfb7f
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #1890
- Base SHA: 2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #1890
- Recorded at: 2026-12-14T03:25:00+00:00

### Section B evidence
Inspected ADR 0014 (`docs/decisions/0014-antigravity-capability.md`), `agy-customizations/docs/rules.md`, B2 probe report (`#1887#issuecomment-7079368856`), `scripts/codex-global-agents.py`, `controls/codex-global-agents/`, `lib/host_update/antigravity.py`, `Makefile`, `docs/scripts.md`, and `controls/census.md` at `2509507392cab32c720ee938dd0d77bc5d5c0240`. Under ADR 0014 Option B, global standalone rules live at `~/.gemini/config/GEMINI.md` (with optional host-local additions at `~/.gemini/config/GEMINI.local.md`), leaving any user `~/.gemini/config/AGENTS.md` untouched and never overwriting unmanaged or hand-edited files without explicit `--adopt`. B2 established that a 23,800-byte fixture loads completely while a 26,000-byte fixture silently truncates its tail below the documented 24,000-byte per-file ceiling; verified live with isolated-HOME `agy 1.5.30` that `$HOME/.gemini/config/GEMINI.md` loads in headless `-p` sessions.

### Section C - the approved plan
1. `lib/antigravity_global_rules.py` - implement shared Option B global rules builder, classifier, check, and atomic locked write/adopt logic (`~/.claude/CLAUDE.md` + optional `~/.gemini/config/GEMINI.local.md` -> `~/.gemini/config/GEMINI.md`), enforcing hard byte ceiling `<= 23,800` bytes at both build and install time (fail closed, no silent truncation), no-symlink confinement, advisory CPP lock at `~/.gemini/config/.cpp-skill-install.lock`, and `codex-global-agents.py` verdict vocabulary (`current` 0, `stale`/`hand-edited`/`unmanaged`/`absent`/`oversize` 3, `unknown` 4, `not-applicable` 5).
2. `scripts/antigravity-global-rules.py` - executable CLI (`--check`/`--write`/`--adopt`/`--selected`/`--home`/`--agy-config`/`--quiet`/`--json`) with `HOST-SURFACE` declarations and `#: NEGATIVE-CONTROL: controls/antigravity-global-rules`.
3. `lib/host_update/antigravity.py` - integrate real `check_global_rules` / `sync_global_rules` methods on `AntigravityAdapter` delegating to `lib/antigravity_global_rules.py` while keeping `HostReport` schema 2 and `antigravity-skill-sync.py` untouched.
4. `Makefile` - add `antigravity-global-rules` and `antigravity-global-rules-check` targets with `verify-coverage` classifications mirroring `codex-global-agents`.
5. `docs/scripts.md` - add inventory entry for `antigravity-global-rules`.
6. `docs/scripts/antigravity-global-rules.md` - add concise script reference documenting Option B target, hard 23,800-byte ceiling, verdict vocabulary, and live probe boundaries.
7. `controls/census.md` - register `antigravity-global-rules.py` (`controls/antigravity-global-rules`).
8. `controls/antigravity-global-rules/control.json` - register negative-control suite covering within-limit current, not-applicable, stale, hand-edited, unmanaged, absent, oversize (>23,800 bytes), and unreadable/unknown cases plus a constructed blind presence-only anchor.
9. `controls/antigravity-global-rules/run-case.py` - runner executing `scripts/antigravity-global-rules.py` or its blind anchor against each committed case.
10. `controls/antigravity-global-rules/anchors/blind-presence-only.py` - constructed blind anchor checking only whether `GEMINI.md` exists and missing stale, hand-edited, unmanaged, oversize, and unreadable inputs.
11. `controls/antigravity-global-rules/cases/good-within-limit/case.json` - within-limit (~23,800-byte) fresh pair with tail marker.
12. `controls/antigravity-global-rules/cases/good-not-applicable/case.json` - absent `~/.gemini/config` unselected host (`not-applicable`, exit 5).
13. `controls/antigravity-global-rules/cases/bad-stale/case.json` - source gained a rule after target was built (`stale`, exit 3).
14. `controls/antigravity-global-rules/cases/bad-hand-edited/case.json` - generated target edited by hand (`hand-edited`, exit 3).
15. `controls/antigravity-global-rules/cases/bad-unmanaged/case.json` - hand-written `GEMINI.md` without CPP header (`unmanaged`, exit 3).
16. `controls/antigravity-global-rules/cases/bad-absent/case.json` - `~/.gemini/config` present with no `GEMINI.md` (`absent`, exit 3).
17. `controls/antigravity-global-rules/cases/bad-oversize/case.json` - 26,000-byte rules with tail marker exceeding 23,800-byte ceiling (`oversize`, exit 3).
18. `controls/antigravity-global-rules/cases/unknown-unreadable/case.json` - unreadable/invalid-UTF-8 target (`unknown`, exit 4).
19. `tests/test_antigravity_global_rules.py` - comprehensive pytest suite covering every verdict/exit code, exact 23,800 vs 23,801 byte boundary at build and write time, `--adopt` backup preservation, no-symlink guard, local additions, user `AGENTS.md` preservation, `AntigravityAdapter` integration, and unreadable permissions.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree and disposable sandboxed homes |
| Harness | not applicable - global rules sync helper, negative control, and tests only |
| Driver | not applicable - no delegated driver changes |
| Coordination | not applicable - standalone CPP global rules helper |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no install receipt schema changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - no git clone-shape behavior changes |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - unreadable source/target/local-additions (`chmod 000`) and symlink refusal |
| Home and temporary paths | will test - isolated `HOME`, `--home`, `--agy-config`, and `GIT_CONFIG_NOSYSTEM=1` |
| Tool discovery | not applicable - standard Python stdlib + live `agy` probe verification |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/cpp:status`, host updater (`AntigravityAdapter`), `make antigravity-global-rules`, and AGY sessions reading `~/.gemini/config/GEMINI.md` consume this helper and its emitted rules.

### Post-review addendum
20. `lib/host_update/host.py` - wire `AntigravityAdapter` global rules verification and synchronization into `run_host()` when Antigravity is selected and `~/.claude/CLAUDE.md` is present (or uninspectable), preserving `HostReport` schema 2 and explicit selection semantics.
21. `scripts/cpp-host-update.py` - declare the `HOST-SURFACE` entries for `~/.gemini/config/GEMINI.md` and `~/.gemini/config/GEMINI.md.pre-cpp-<ts>` written during `refresh`.
