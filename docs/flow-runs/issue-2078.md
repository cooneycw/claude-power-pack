# Flow run record - issue #2078

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=21ce2b6121074ca39d7b2f72dc2d77aa -->
## Run 1

- Run-id:            21ce2b6121074ca39d7b2f72dc2d77aa
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Slice 1 GO (#2078-A: shared command skill builder + Qwen skills adapter)

### Section B evidence
Issue #2078 adds Qwen Code (`~/.qwen/`) as a first-class installed harness in the shared host updater (`cpp:update` / `cpp:init`) and packages CPP commands as Qwen skills. Measured Qwen Code 0.15.10 loads user skills from `~/.qwen/skills/<name>/SKILL.md` (with `name`, `description`, optional `allowedTools`), matching the Antigravity managed-copy contract (`#1889`, `#2056`). Slice 1 extracts the harness-neutral command inventory/scanner/renderer from `lib/antigravity_commands.py` into `lib/skill_command_builder.py`, implements Qwen topic (18) + starter command (13) packaging (`lib/qwen_commands.py`, `lib/qwen_skills.py`, `scripts/qwen-skill-sync.py`), registers `QwenAdapter(CopyAdapter)` (`lib/host_update/qwen.py`) in `lib/host_update/host.py` and `scripts/cpp-host-update.py`, and adds strict negative controls and tests while leaving `scripts/install-drift.sh` untouched to avoid merge churn with #1892.

### Section C - the approved plan
1. `lib/skill_command_builder.py` - extract harness-neutral command inventory, Claude-only construct scanner, relative-link/slash rewriter, and skill renderer shared by AGY and Qwen.
2. `lib/antigravity_commands.py` - delegate shared command packaging logic to `lib/skill_command_builder.py` while preserving byte-identical AGY output and all public symbols.
3. `lib/qwen_commands.py` - declare Qwen Stage 1 command inventory (13 clean starter commands matching #2056 plus explicit Unavailable reasons including circular `qwen:*` inside Qwen).
4. `lib/qwen_skills.py` - build Qwen topic (18) and command skill packages reusing `Snapshot`/`TOPICS`/portable `references/` with `harness: qwen`, plus `BuildAdapter`, `coverage`, and `manifest`.
5. `lib/host_update/qwen.py` - implement `QwenAdapter(CopyAdapter)` (`harness = "qwen"`, `prefix = (".qwen",)`, Option B managed copies, `O_NOFOLLOW` confinement, foreign skill preservation, lazy builder import, `PYTHONOPTIMIZE=1`-safe checks).
6. `lib/host_update/host.py` - add `"qwen"` to `INCLUDED`, `BACKENDS`, `registry()`, and remove `"qwen"` from `DEFERRED`.
7. `lib/host_update/source.py` - bump `PRODUCTION-HOST-ENTRY: 3` to `PRODUCTION-HOST-ENTRY: 4` for the updated `INCLUDED`/`DEFERRED` report envelope.
8. `scripts/cpp-host-update.py` - bump `PRODUCTION-HOST-ENTRY: 4`, add `"qwen"` to `--select` and `--adopt`, declare `#: HOST-SURFACE:` entries for `~/.qwen`, `~/.qwen/skills`, `~/.qwen/skills/<skill>`, and `~/.qwen/.cpp-skill-install.lock`, and register `controls/qwen-skill-install-fidelity`.
9. `scripts/qwen-skill-sync.py` - add thin build/check CLI for ignored `qwen/skills/` output with `QWEN_SKILLS:` verdict and `controls/qwen-skill-build` registration.
10. `qwen/skills/README.md` - document Qwen build output, packaged command list (`qwen-packaged:begin/end`), and unavailable commands.
11. `.gitignore` - ignore generated `qwen/skills/*` while keeping `!qwen/skills/README.md` tracked.
12. `docs/scripts/qwen-skill-sync.md` - document `scripts/qwen-skill-sync.py` build/check contract.
13. `docs/scripts.md` - add `qwen-skill-sync` to the script inventory.
14. `docs/HOST_MANAGED_ARTIFACTS.md` - document Qwen managed skill copies (`~/.qwen/skills/`, `.cpp-managed/`, `~/.qwen/.cpp-skill-install.lock`).
15. `Makefile` - add `qwen-skills`, `qwen-skills-check`, `test-qwen-skills`, `qwen-skills-controls` (with `verify-coverage:` markers) and include `controls/qwen-skill-install-fidelity` in `host-update-adapter-controls`.
16. `controls/census.md` - add `controls/qwen-skill-install-fidelity` to row 141 (`cpp-host-update.py`) and add row 154 for `qwen-skill-sync.py` (`controls/qwen-skill-build`).
17. `controls/qwen-skill-install-fidelity/` - strict negative control (`control.json`, `run-case.py`, constructed blind anchor, 9 cases) exercising `QwenAdapter` through `scripts/cpp-host-update.py`.
18. `controls/qwen-skill-build/` - strict negative control (`control.json`, `run-case.py`, constructed blind anchor, 4 cases) exercising Qwen command inventory and construct policy through `scripts/qwen-skill-sync.py`.
19. `controls/antigravity-skill-install-fidelity/run-case.py` - overlay Qwen modules in synthetic source repo and compare `len(report["results"])` against `len(INCLUDED)`.
20. `controls/cpp-update-host-refresh/run-case.py` - update `PRODUCTION-HOST-ENTRY: 4` in `bad-summary` scenario.
21. `tests/test_qwen_skill_sync.py` - unit, CLI, confinement, foreign-preservation, legacy-migration, and `PYTHONOPTIMIZE=1` tests for Qwen skills and `QwenAdapter`.
22. `tests/test_qwen_command_skills.py` - tests for `lib/skill_command_builder.py`, `lib/qwen_commands.py`, byte-identical AGY parity, construct refusal, README sync, and host install/drift.
23. `tests/test_host_update_adapters.py` - include Qwen + shared command builder modules in `source_template` and add Qwen adapter coverage.
24. `tests/test_host_update_ci_shape.py` - include `"qwen"` in source-shape refresh check and update `PRODUCTION-HOST-ENTRY: 4` / `len(INCLUDED)` envelope assertions.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated main-checkout fixture repos in pytest and controls |
| Harness | not applicable | no slash-command or skill prompt wording changes in `.claude/commands/**` |
| Driver | not applicable | Slice 1 builds static skill packages and copy-adapter host updates without invoking delegated model drivers |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | will test | a full clone with all refs and depth-1 in `tests/test_host_update_ci_shape.py`; depth-1 with filter=tree:0 not tested |
| Run location | will test | invoked from the cpp root and from isolated temp directories (`tests/test_qwen_skill_sync.py`, `tests/test_host_update_ci_shape.py`) |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | disposable homes, symlink/prefix confinement (`O_NOFOLLOW`), scratch home tmpfs fallback, and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=2 id=7c17c6f2f8014c88b651f0f668065cf4 -->
## Run 2

- Run-id:            7c17c6f2f8014c88b651f0f668065cf4
- Run-start:         0fff556be1bc07972430b2530f6e95b97f3ee757
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Pass 1 review remediation (#2078-A, 9 Codex findings)

### Section B evidence
Host Codex Pass 1 on `0fff556b` surfaced 9 findings: equivalent lexical/physical deferred-path matching, symlinked default-output overlap bypass, foreign sibling symlinks during legacy discovery, read-only verify creating scratch files under protected `TMPDIR`, `bad-revision` missing `--persistent-source`, strengthened GOOD assertions & anchors on both Qwen controls, `PYTHONOPTIMIZE=1`-safe assertions in updated existing controls, uncaught `AdapterError` on traversal-shaped `--output-root`, and masking Markdown link destinations during prose `/family:cmd` rewriting.

### Section C - the approved plan
1. `lib/host_update/host.py` - compare lexical and physical forms for deferred paths; skip unrelated foreign sibling symlinks and symlinked `SKILL.md` in `CopyAdapter.legacy()`.
2. `lib/host_update/source.py` - add `safe_scratch_parent()` validating physical and lexical scratch paths outside protected roots and wire it into `pinned_source()`.
3. `lib/host_update/qwen.py` - pass protected roots cleanly and align preflight with hardened deferral/confinement checks.
4. `lib/antigravity_skills.py` - load pinned markdown link parser inside `safe_scratch_parent()` so read-only verify never creates temp files inside protected roots.
5. `lib/qwen_skills.py` - disallow symlinked default-output exemption for canonical source overlap, pass protected roots to link parser, and validate output confinement cleanly.
6. `lib/skill_command_builder.py` - mask inline link destinations and reference link definitions before prose `/family:cmd` rewriting.
7. `scripts/cpp-host-update.py` - pass protected home/source roots into `pinned_source()`.
8. `scripts/qwen-skill-sync.py` - catch `AdapterError` from `BuildAdapter` construction and emit structured verdict/JSON with zero traceback.
9. `controls/qwen-skill-install-fidelity/run-case.py` - pass `--persistent-source` for `bad-revision`, assert revision-mismatch failure, and pin GOOD package/member/schema/revision assertions.
10. `controls/qwen-skill-install-fidelity/anchors/constructed-always-current.py` - emit valid GOOD JSON contract while remaining blind on all BAD and UNKNOWN cases.
11. `controls/qwen-skill-install-fidelity/control.json` - update anchor sha256.
12. `controls/qwen-skill-build/run-case.py` - pin GOOD package population (`31`), members, coverage, and on-disk files.
13. `controls/qwen-skill-build/anchors/constructed-always-current.py` - emit valid GOOD JSON & output while remaining blind on all BAD and UNKNOWN cases.
14. `controls/qwen-skill-build/control.json` - update anchor sha256.
15. `controls/antigravity-skill-install-fidelity/run-case.py` - replace load-bearing `assert` statements with explicit runtime checks surviving `PYTHONOPTIMIZE=1`.
16. `controls/cpp-update-host-refresh/run-case.py` - replace load-bearing `assert` statements with explicit runtime checks surviving `PYTHONOPTIMIZE=1`.
17. `tests/test_qwen_skill_sync.py` - add regression tests for equivalent deferred paths, symlinked default-output overlap bypass, foreign sibling symlinks, protected `TMPDIR` (direct & aliased) during verify, and traversal-shaped `--output-root --json`.
18. `tests/test_qwen_command_skills.py` - add regression test verifying Markdown inline/reference link destinations containing `/family:cmd` are not rewritten.
19. `tests/test_host_update_adapters.py` - add regression tests for equivalent deferred paths and foreign sibling symlinks via CLI/env.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated fixture repos in pytest and controls |
| Harness | not applicable | no `.claude/commands/**` edits |
| Driver | not applicable | static skill packaging and managed-copy host updates only |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only |
| Clone shape | not applicable | no git ref/shallow logic changed in Run 2 |
| Run location | will test | invoked from the cpp root and from another directory (`tests/test_qwen_skill_sync.py`) |
| Gate target | not covered | full finish gate held until Codex APPROVE |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | lexical + physical deferred paths, symlinked default-output overlap, foreign sibling symlinks, and direct/aliased `TMPDIR` inside managed packages |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=3 id=7c9287b48ab240d4bc738f777898493b -->
## Run 3

- Run-id:            7c9287b48ab240d4bc738f777898493b
- Run-start:         e09a4110d8c282621f1f74bc50c67445a9fc2adc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Pass 2 review remediation (#2078-A, 6 Codex findings)

### Section B evidence
Host Codex Pass 2 on `e09a4110` confirmed all HIGH findings resolved and identified 5 MEDIUM + 1 LOW findings: combined AGY+Codex+Qwen scratch isolation under protected `TMPDIR`, returning canonical resolved absolute paths from `safe_scratch_parent()` for relative/dotdot `TMPDIR`, propagating `EACCES`/`PermissionError` instead of skipping unreadable `chmod 000` legacy package dirs, tightening `bad-revision` diagnostic validation to parsed JSON reason fields, pinning full GOOD contract (including `selected`, `revision`, `examined_members`, and 31 on-disk packages) in `controls/qwen-skill-build`, and masking Markdown link destinations with balanced parens, spaces in angle brackets, or next-line reference definitions before prose slash rewriting.

### Section C - the approved plan
1. `lib/host_update/source.py` - add `home_protected_roots()`, return canonical absolute resolved path from `safe_scratch_parent()`, accept validated `scratch_parent` in `pinned_source()`, and propagate safe `TMPDIR` (unsetting `TEMP`/`TMP`) into `execute_snapshot()` child env.
2. `lib/host_update/antigravity.py` - pass full `home_protected_roots(self.home)` + source + install root into `lib.antigravity_skills.build()`.
3. `lib/host_update/codex.py` - allocate `cpp-codex-build-*` inside `safe_scratch_parent()` and propagate safe `TMPDIR` (unsetting `TEMP`/`TMP`) to child `codex-skill-sync.py`.
4. `lib/host_update/qwen.py` - pass full `home_protected_roots(self.home)` + source + install root into `lib.qwen_skills.build()`.
5. `lib/host_update/host.py` - only skip `ELOOP`/`ENOENT`/`ENOTDIR` during `CopyAdapter.legacy()` and propagate `EACCES`/permission errors as `AdapterError(..., exit_code=4)`.
6. `lib/skill_command_builder.py` - mask inline destinations with balanced parens or angle-bracket spaces and multi-line reference definitions before prose `/family:cmd` rewriting.
7. `scripts/cpp-host-update.py` - compute validated `scratch_parent` once for the full home+source protected set and pass it to both `pinned_source()` and `execute_snapshot()`.
8. `controls/qwen-skill-install-fidelity/run-case.py` - parse JSON report on `bad-revision` and assert revision-unavailability wording inside parsed `reason` fields rather than raw JSON keys.
9. `controls/qwen-skill-build/run-case.py` - verify `row["selected"]`, `row["revision"]`, `examined_members == expected_members > 0`, and 31 generated package directories with `SKILL.md` on disk for GOOD.
10. `controls/qwen-skill-build/anchors/constructed-always-current.py` - emit 31 stub packages and full GOOD report fields while remaining blind on BAD/UNKNOWN cases.
11. `controls/qwen-skill-build/control.json` - update pinned blind anchor sha256.
12. `tests/test_qwen_skill_sync.py` - add regression tests for combined AGY+Codex+Qwen scratch isolation under protected `TMPDIR`, relative and harmless-`..` `TMPDIR`, and `chmod 000` legacy `boot` returning `unknown` (exit 4).
13. `tests/test_qwen_command_skills.py` - add regression tests for balanced-paren URLs, angle-bracket spaced URLs, and next-line reference definitions containing `/family:cmd`.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated fixture repos in pytest and controls |
| Harness | not applicable | no `.claude/commands/**` edits |
| Driver | not applicable | static skill packaging and managed-copy host updates only |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only |
| Clone shape | not applicable | no git ref/shallow logic changed in Run 3 |
| Run location | will test | invoked from the cpp root and from another directory with relative `TMPDIR=scratch` and harmless-`..` scratch paths |
| Gate target | not covered | full finish gate held until Codex APPROVE |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | combined AGY+Codex+Qwen scratch isolation under protected `TMPDIR`, relative/dotdot `TMPDIR`, and `chmod 000` legacy package permission propagation |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=4 id=5f2740ef59684d91b66754baab4e606a -->
## Run 4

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
