# Flow run record - issue #1892

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=dde2606c093841ab9353f2239e926374 -->
## Run 1

- Run-id:            dde2606c093841ab9353f2239e926374
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #1892
- Base SHA: 2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #1892
- Recorded at: 2026-12-14T03:08:00+00:00

### Section B evidence
Inspected `scripts/install-drift.sh`, `scripts/antigravity-skill-sync.py`, `scripts/cpp-host-update.py`, `lib/antigravity_skills.py`, `lib/host_update/antigravity.py`, `lib/host_update/driver.py`, `lib/host_update/store.py`, `.claude/commands/cpp/status.md`, `.claude/commands/cpp/update.md`, `controls/antigravity-skill-install-fidelity/`, `controls/census.md`, and `tests/test_install_drift.py` at `2509507392cab32c720ee938dd0d77bc5d5c0240`. `AntigravityAdapter` already manages Option B copies at `~/.gemini/config/skills/` via `lib/host_update/`, and `cpp/update.md` already invokes both `cpp-host-update.py refresh` and `install-drift.sh`. However, `scripts/install-drift.sh` does not yet inspect Option B `~/.gemini/config/skills/` at all, and `.claude/commands/cpp/status.md` does not yet run `install-drift.sh` to report AGY drift verdicts. Option A plugin-cache packaging is outside this delivery (Option B loose skills root is the chosen packaging).

### Section C - the approved plan
1. `scripts/antigravity-skill-sync.py` - add read-only `--host-check --home PATH --selected auto|yes|no` mode reusing `AntigravityAdapter` and `lib.host_update.driver.run(..., verify_only=True)` to compare `~/.gemini/config/skills/` against a fresh build from the pinned source revision.
2. `scripts/install-drift.sh` - integrate the read-only Option B Antigravity skills arm (`~/.gemini/config/skills/`) via `scripts/antigravity-skill-sync.py --host-check`, enforcing non-zero package/member membership floor (`expected_packages > 0` and `examined_members == expected_members > 0`), surfacing `antigravity_skills` in report, quiet, and JSON modes, supporting `--agy-selected` / `CPP_INSTALL_DRIFT_AGY_SELECTED`, and registering `#: NEGATIVE-CONTROL: controls/antigravity-install-drift`.
3. `.claude/commands/cpp/status.md` - add Step 8b running `scripts/install-drift.sh` (passing `--agy-selected yes` when the install receipt selected `antigravity`) and surface the Antigravity managed-skills drift status in Step 9 Summary while staying within the `#1669` word budget (`3817` words) and avoiding Step 7 Qwen lines.
4. `controls/census.md` - update row 46 (`install-drift.sh`) and row 144 (`antigravity-skill-sync.py`) to reflect `controls/antigravity-install-drift` and Option B host drift verification.
5. `controls/antigravity-install-drift/control.json` - register the discriminating Antigravity install-drift negative control with pristine, absent/unselected, altered-reference, altered-mode, missing-package, stale-owned-orphan, selected-absent, and unreadable/unknown cases plus a constructed blind comparator anchor.
6. `controls/antigravity-install-drift/run-case.py` - runner for `controls/antigravity-install-drift` verifying both JSON and human channels of `scripts/install-drift.sh` plus the untouched foreign sibling skill invariant.
7. `controls/antigravity-install-drift/anchors/blind-comparator.sh` - constructed blind comparator anchor that reports `current` / `ok` without checking installed files, modes, or ownership.
8. `controls/antigravity-install-drift/cases/good-pristine/case.json` - pristine installation + untouched foreign sibling skill case.
9. `controls/antigravity-install-drift/cases/good-absent-unselected/case.json` - absent/unselected host with foreign sibling skill only case.
10. `controls/antigravity-install-drift/cases/bad-altered-reference/case.json` - tampered reference file bytes case.
11. `controls/antigravity-install-drift/cases/bad-altered-mode/case.json` - altered POSIX file mode case.
12. `controls/antigravity-install-drift/cases/bad-missing-package/case.json` - missing expected package case.
13. `controls/antigravity-install-drift/cases/bad-stale-orphan/case.json` - stale owned orphan package case.
14. `controls/antigravity-install-drift/cases/bad-selected-absent/case.json` - explicitly selected host with absent installation case.
15. `controls/antigravity-install-drift/cases/unknown-unreadable/case.json` - unreadable/corrupt ownership ledger `unknown` case.
16. `tests/test_install_drift.py` - add real-git and linked-worktree regression tests covering pristine pass, tampered reference bytes, altered mode, missing package, stale owned orphan, unreadable `chmod 000` + corrupt ledger `unknown`, zero-validated-packages refusal, untouched foreign sibling skill, absent/unselected vs selected-absent, external `cwd`, and `/cpp:status` integration.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - both regular checkout and linked worktree source fixtures under isolated disposable homes |
| Harness | not applicable - read-only drift reporter, status doc, negative control, and tests only |
| Driver | not applicable - no delegated driver changes |
| Coordination | not applicable - standalone CPP host-install drift reporting |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - install receipt schema unchanged; read-only consumption in status.md |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | will test - a full clone with all refs and linked worktree; depth-1 and filter=tree:0 not covered |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - altered POSIX modes and unreadable ownership/package permissions (`chmod 000`) |
| Home and temporary paths | will test - isolated `HOME`, `CPP_INSTALL_DRIFT_HOME`, `GIT_CONFIG_NOSYSTEM=1`, and tmpfs scratch homes |
| Tool discovery | not applicable - uses standard bash, python3, and git |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/cpp:status`, `/cpp:update`, SessionStart (`install-drift.sh --quiet`), and machine consumers of `install-drift.sh --json` consume Option B Antigravity drift verdicts.

### Post-review addendum
17. `lib/host_update/host.py` - skip unrelated foreign sibling symlinks (and non-regular `SKILL.md` symlinks) in `ManagedSkillsAdapter.legacy()` without following them so foreign sibling symlinks in `~/.gemini/config/skills/` do not trigger false `DRIFT (unmanaged)` while managed/expected package symlinks remain strictly refused in `snapshot()`.
