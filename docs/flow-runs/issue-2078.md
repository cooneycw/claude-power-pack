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
