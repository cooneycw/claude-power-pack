# Flow run record - issue #2061

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=dad47726ca1c4f33bd0820cc35b40634 -->
## Run 1

- Run-id:            dad47726ca1c4f33bd0820cc35b40634
- Run-start:         4c39767fa3d5aa2f402f305d4b490fe852ed6045
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061

### Section B evidence
Inspected `lib/agy_run.py`, `scripts/agy-run.py`, `lib/counter_model/claude.py`, `scripts/counter-model-receipt.py`, `scripts/codex-skill-sync.py`, `lib/antigravity_commands.py`, `antigravity/skills/README.md`, `tests/test_antigravity_command_skills.py`, `controls/agy-run/`, `controls/census.md`, `.gitignore`, `.claude/command-word-budgets.tsv`, and `Makefile` at `4c39767fa3d5aa2f402f305d4b490fe852ed6045`. Verified local `claude --version` (`2.1.322 (Claude Code)`), `claude --help`, and `claude auth status --json` (zero paid model calls; exits 1 with `{"loggedIn": false, ...}` in isolated empty `HOME` + `XDG_*`). Confirmed `lib/counter_model/claude.py` (`ClaudeAdapter`) already supports `role="reviewer"` and `scripts/counter-model-receipt.py` already supports `--reviewer-session-id`.

### Section C - the approved plan
1. `lib/claude_run.py` - read-only Claude Code runner library with 5-layer defense in depth (CLI read-only flags `--tools Read,Glob,Grep`, optional `--network`, `--restricted`, `--safe-mode`, `--permission-mode dontAsk`, `--permission-prompts none`, `--strict-mcp-config`, `--disable-slash-commands`, `--no-chrome`; committed 0444/0500 snapshot outside checkout and linked-worktree git metadata; allowlisted child env preserving operator `HOME`/`XDG_*`; before/after checkout and snapshot fingerprinting; strict stream-json tool allowlist, served-model extraction, strict UTF-8 decode + tolerant egress observation, process-group SIGTERM/SIGKILL cleanup, pre-flight `claude auth status --json` refusing not-signed-in by name without echoing account/raw stderr, quota-exhausted vs not-signed-in named refusals, `--no-session-persistence` for `ask`, explicit `--session-id <uuid>` + `claude_projects_dir` for receipt-grade `code-review`).
2. `scripts/claude-run.py` - executable CLI entry point (`ask`, `code-review`, `validate`) with exit 0 answered / 3 refused / 2 usage and zero raw stderr or account leaks.
3. `.claude/commands/claude/ask.md` - `/claude:ask` command document for non-Claude harnesses.
4. `.claude/commands/claude/code_review.md` - `/claude:code_review` command document emitting `/codex:code_review` `## Findings` schema and counter-model receipt wiring via `--reviewer-session-id`.
5. `.claude/command-word-budgets.tsv` - word budgets for `claude/ask.md` and `claude/code_review.md`.
6. `docs/scripts/claude-run.md` - runner reference documenting layers, flags, credentials, receipt integration, and pending live-call qualification after quota reset.
7. `docs/scripts.md` - index entry for `claude-run`.
8. `docs/commands-reference.md` - section documenting `/claude:ask` and `/claude:code_review`.
9. `scripts/codex-skill-sync.py` - add `"claude"` to `FAMILIES` and allow `_` in `_SLASH_REF` so Codex skills `claude-ask` and `claude-code_review` generate and verify cleanly.
10. `lib/antigravity_commands.py` - add `claude/ask` and `claude/code_review` to `PACKAGED` and allow `_` in `SLASH`.
11. `antigravity/skills/README.md` - add `/claude:ask` and `/claude:code_review` to the packaged AGY command list.
12. `tests/test_antigravity_command_skills.py` - update `RULED` set and README row regex for `claude/ask` and `claude/code_review`.
13. `.gitignore` - add narrow negation `!controls/claude-run/control.json`.
14. `Makefile` - add `claude-run-check` target with verify-coverage declaration.
15. `controls/census.md` - register `claude-run.py` (`controls/claude-run`).
16. `controls/claude-run/control.json` - strict negative-control manifest with constructed blind anchor and GOOD/BAD cases.
17. `controls/claude-run/run-case.py` - control harness verifying exit code, stdout+stderr forbidden markers, packet absence on refusal, timing, and planted-write / zero-tmpdir-write / no-model-run witnesses under `PYTHONOPTIMIZE=1`.
18. `controls/claude-run/fake-claude.py.tmpl` - fake Claude CLI fixture shared between negative controls and unit tests.
19. `controls/claude-run/anchors/blind.py` - constructed unguarded anchor that answers every BAD case.
20. `controls/claude-run/cases/good/case.fixture` - GOOD read-only case.
21. `controls/claude-run/cases/good-denied-write/case.fixture` - GOOD case where a denied write attempt (`is_error: true`) is accepted.
22. `controls/claude-run/cases/planted-write/case.fixture` - BAD case where a broken claude writes to the checkout and is caught by observation + stream.
23. `controls/claude-run/cases/disallowed-tool/case.fixture` - BAD case where a completed `Edit` tool is refused.
24. `controls/claude-run/cases/unknown-tool/case.fixture` - BAD case where an unmeasured tool fails closed.
25. `controls/claude-run/cases/network-egress/case.fixture` - BAD case where `WebFetch`/`WebSearch` completes without `--network` and discloses egress.
26. `controls/claude-run/cases/not-signed-in/case.fixture` - BAD case where `claude auth status --json` reports `loggedIn: false` and refuses by name without launching the model or echoing account/stderr.
27. `controls/claude-run/cases/quota-exhausted/case.fixture` - BAD case where quota/rate-limit failure refuses by name without echoing raw stderr.
28. `controls/claude-run/cases/generic-failure-no-raw-stderr/case.fixture` - BAD case where generic non-zero exit refuses without echoing planted raw stderr.
29. `controls/claude-run/cases/incomplete/case.fixture` - BAD case where missing final result refuses.
30. `controls/claude-run/cases/tmpdir-linked-git-dir/case.fixture` - BAD case where `TMPDIR` inside a linked worktree's git metadata is refused with zero transient writes.
31. `tests/test_claude_run.py` - unit, fake-claude, CLI, findings-schema, and end-to-end `counter-model-receipt.py write --reviewer-session-id` integration tests.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos and linked worktree fixtures |
| Harness | will test - codex install (`make codex-skills-check`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (counter-model receipt written via `--reviewer-session-id`) and one that has not (`/claude:ask` with no receipt) |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME/XDG, operator HOME preservation, and self-cleaning TMPDIR |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: Codex skills (`claude-ask`, `claude-code_review`), AGY command skills (`claude-ask`, `claude-code_review`), `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.

<!-- flow-run n=2 id=465f883b9c484213981a3b85d706c247 -->
## Run 2

- Run-id:            465f883b9c484213981a3b85d706c247
- Run-start:         9d0d588ef143d12bd8caa362aa44daebff1c1b2e
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061 pass-2

### Section B evidence
Same Codex Pass 1 review findings on `9d0d588ef143d12bd8caa362aa44daebff1c1b2e`, plus updating `plugin_source` and `bundle_source` fixtures in `tests/test_flow_helpers_install.py` to include the new paired `lib/claude_run.py` required by `scripts/flow-helpers-install.sh` when `claude-run.py` is installed from a non-checkout bundle.

### Section C - the approved plan
1. `lib/claude_run.py` - address Pass 1 findings 1, 2, 5, 6, 7, 8, 9, 10 (interleaved `git cat-file --batch`, stdin prompt delivery, extended checkout observation, strict unique-key/role-specific stream validation and `server_tool_use` egress, verified `ClaudeAdapter` transcript check, shared findings parser and canonical kinds, strict `auth status --json` validation, full `validate_packet()` invariants).
2. `scripts/claude-run.py` - normalize malformed/deep JSON in `validate` to exit 3 without traceback.
3. `scripts/codex-skill-sync.py` - restore frozen `FAMILIES`/`_SLASH_REF` and prepend `"claude"` to `UNPACKAGED_FAMILIES`.
4. `tests/test_codex_skill_sync.py` - append `"claude"` to `_APPROVED_UNPACKAGED_FAMILIES`.
5. `scripts/flow-helpers-install.sh` - install `claude-run.py` and paired `lib/claude_run.py` + `lib/counter_model/` in non-checkout bundles.
6. `tests/test_flow_helpers_install.py` - include paired `lib/claude_run.py` in `plugin_source` and `bundle_source` fixtures alongside `lib/counter_model/`.
7. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for `flow-helpers-install.sh`, `codex-skill-sync.py`, and bundled `claude-run.py` / `lib/claude_run.py`.
8. `docs/scripts/claude-run.md` - document stdin prompt delivery, verified `session-persisted` check, shared findings schema, `flow-helpers-install.sh`, and frozen `codex-skill-sync.py` status.
9. `controls/claude-run/fake-claude.py.tmpl` - read prompt from stdin and support Pass 2 test scenarios.
10. `controls/claude-run/run-case.py` - run full `claude_run.validate_packet()` plus case-specific assertions on `GOOD` verdicts under `PYTHONOPTIMIZE=1`.
11. `controls/claude-run/cases/good/case.fixture` - declare expected model, answer, and tool outcomes.
12. `controls/claude-run/cases/good-denied-write/case.fixture` - declare expected model, answer, and denied tool outcomes.
13. `tests/test_claude_run.py` - add red-on-`9d0d588e` regression tests covering all 11 Pass 1 findings.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos, large 2,500-file snapshot repo, and linked worktree fixtures |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`, `scripts/flow-helpers-install.sh`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (counter-model receipt written via `--reviewer-session-id`) and one that has not (`/claude:ask` with no receipt) |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits, checkout file/dir mode mutation observation, and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME/XDG, operator HOME preservation, and self-cleaning TMPDIR |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: AGY command skills (`claude-ask`, `claude-code_review`), `scripts/flow-helpers-install.sh`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.

<!-- flow-run n=3 id=743ebb0070b94b1b8917a7f084047f1a -->
## Run 3

- Run-id:            743ebb0070b94b1b8917a7f084047f1a
- Run-start:         04b1ff510e3ba696a788a8d7dd5a4c35a9ac52b1
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061 pass-3

### Section B evidence
Inspected Host Codex Pass 2 review findings (11 findings) against `04b1ff510e3ba696a788a8d7dd5a4c35a9ac52b1` in `lib/claude_run.py`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, `scripts/flow-helpers-install.sh`, `controls/claude-run/run-case.py`, `controls/claude-run/fake-claude.py.tmpl`, `tests/test_claude_run.py`, `tests/test_flow_helpers_install.py`, and `controls/antigravity-skill-build/codex-baseline.json`. Confirmed `parse_review()` returns `PARSE_CLEAN` (`"clean"`), `_ROOT_DATA_PATH` in byte-frozen `scripts/codex-skill-sync.py` auto-bundles `lib/claude_run.MANIFEST.sha256` when declared on `scripts/claude-run.py`, and all 11 findings map directly to concrete code/test/control fixes with zero paid Claude calls.

### Section C - the approved plan
1. `lib/claude_run.py` - address Pass 2 findings 1, 2, 3, 4, 5, 6, 8, 10: accept `PARSE_CLEAN` and `PARSE_FINDINGS` in `validate_review_answer`; preserve actual stdin bytes written and refuse incomplete prompt delivery on exit 0; verify persisted transcript patch frame and final review report agreement using strict unique-key JSONL and fixed diagnostics; fail closed on unreadable checkout/git-metadata entries, walk non-ignored directories for empty-dir modes, content-hash mutable git metadata (`objects/info/*`, non-object files) and linked worktree `.git` pointer; enforce strict `tool_result.is_error` boolean, strict content block payload schemas, and placeholder model rejection (`claude-unknown`, etc.); require unique contiguous `0..N-1` tool step indices in `validate_packet`; reject `NaN`/`Infinity` via `parse_constant` in `strict_json_loads` and enforce strict RFC3339 separator regex in `_validate_expiry_timestamp`.
2. `lib/claude_run.MANIFEST.sha256` - tracked SHA-256 manifest for `lib/claude_run.py` bundled alongside `claude-run.py` and verified by `scripts/flow-helpers-install.sh`.
3. `scripts/claude-run.py` - declare `CLAUDE_RUN_ROOT` and `CLAUDE_RUN_LIB_MANIFEST` so byte-frozen `codex-skill-sync.py` auto-bundles `lib/claude_run.MANIFEST.sha256`.
4. `scripts/flow-helpers-install.sh` - require full runtime dependency set (`counter-model-receipt.py`, `lib/claude_run.py`, `lib/claude_run.MANIFEST.sha256`, `lib/counter_model/*`) when `claude-run.py` is bundled, and verify `lib/claude_run.py` digest + `PROVENANCE.md` presence in bundle verification and `--check`.
5. `controls/claude-run/run-case.py` - pin resolved `source.root`, requested `command`, and expected `network` flag on `GOOD` verdicts under `PYTHONOPTIMIZE=1`.
6. `controls/claude-run/fake-claude.py.tmpl` - support Pass 3 test scenarios (immediate stdin close for incomplete prompt delivery, transcript tampering/malformation).
7. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for bundled `flow-doctor` and `flow-repair` files (`lib/claude_run.py`, `lib/claude_run.MANIFEST.sha256`, `scripts/claude-run.py`, `scripts/flow-helpers-install.sh`, `PROVENANCE.md`, `SHA256SUMS`).
8. `tests/test_claude_run.py` - add red-on-`04b1ff51` regression tests for all 11 Pass 2 findings, deterministic pipe-deadlock test, manifest drift test, and installed-bundle `ask` + `code-review` + tamper verification.
9. `tests/test_flow_helpers_install.py` - update `bundle_source` fixture to write `lib/claude_run.MANIFEST.sha256` and its `PROVENANCE.md` entry.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos, empty non-ignored dir mode changes, unreadable untracked files, mutable `.git/objects/info/*`, and linked worktree `.git` pointer fixtures |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`, `scripts/flow-helpers-install.sh`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (counter-model receipt written via `--reviewer-session-id` for both clean and findings reviews) and one that has not (`/claude:ask` with no receipt) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `shellcheck`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory (including installed isolated bundle) |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits, unreadable mode-0200 checkout files, empty dir mode changes, and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME/XDG, isolated helper bundle installs, and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: AGY command skills (`claude-ask`, `claude-code_review`), `scripts/flow-helpers-install.sh`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.

<!-- flow-run n=4 id=bf612138150648f1bde6d1f346e3ca6c -->
## Run 4

- Run-id:            bf612138150648f1bde6d1f346e3ca6c
- Run-start:         cfb247045d4368dbc560bed1ba201e8b5286f506
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061 pass-4

### Section B evidence
Inspected all 8 remaining Host Codex Pass 3 findings against `cfb247045d4368dbc560bed1ba201e8b5286f506` in `lib/claude_run.py`, `lib/counter_model/adapter.py`, and `tests/test_claude_run.py`. Zero paid Claude calls will be made.

### Section C - the approved plan
1. `lib/claude_run.py` - address Pass 3 findings 1, 2, 3, 4, 5, 8: return incomplete-stdin flag alongside `stdout_egress` so `seen["stdout"]` is recorded before raising incomplete-delivery refusal (preserving observed web egress disclosure); enforce the shared `128`-level JSON nesting depth limit (`_exceeds_json_depth`) in persisted transcript verification; prune Git-ignored directories and initialized submodules/gitlinks BEFORE descending during `_non_ignored_worktree_dirs` walk; handle both `text` and `input_text` user blocks cleanly before `tool_result` processing; catch `UnicodeEncodeError` (unpaired surrogates) inside persisted patch frame extraction; validate RFC3339 timezone offset hours (`00..23`) and minutes (`00..59`) in `_RFC3339_RE`.
2. `lib/claude_run.MANIFEST.sha256` - update tracked SHA-256 for `lib/claude_run.py`.
3. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for bundled `lib/claude_run.py` and `lib/claude_run.MANIFEST.sha256` in `flow-doctor` and `flow-repair`.
4. `tests/test_claude_run.py` - address Pass 3 findings 6 and 7 (use actual `ALL_LAYERS` and verify unmodified GOOD baseline before tampering in `test_control_runner_good_pins_source_root_command_and_network`; explicitly `chmod(0o755)` and assert initial mode on `empty_dir` so test passes under `umask 077`) plus Pass 4 regression tests for findings 1, 2, 3, 4, 5, and 8.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including ignored unreadable dirs, initialized submodules, and empty non-ignored dirs under umask 077) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (persisted code-review transcripts with 130-level depth / unpaired surrogates) and one that has not (`/claude:ask`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local git repos and submodules only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - umask 077 empty-dir chmod and unreadable ignored dir pruning |
| Home and temporary paths | will test - isolated HOME/XDG and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: AGY command skills (`claude-ask`, `claude-code_review`), `scripts/flow-helpers-install.sh`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.

<!-- flow-run n=5 id=007bc29ad1c343d7a904cbf120cfe948 -->
## Run 5

- Run-id:            007bc29ad1c343d7a904cbf120cfe948
- Run-start:         1041488618ae35447598e31699b67960a3e83d03
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061 pass-5

### Section B evidence
Inspected both remaining Host Codex Pass 4 findings against `1041488618ae35447598e31699b67960a3e83d03` in `lib/claude_run.py` (`_non_ignored_worktree_dirs` lines 620-626) and `tests/test_claude_run.py` (`test_persisted_transcript_rejects_130_level_nesting_and_unpaired_surrogate` lines 1357-1375) alongside `lib/counter_model/adapter.py` (`_exceeds_json_depth` lines 62-77). Zero paid Claude calls will be made.

### Section C - the approved plan
1. `lib/claude_run.py` - restrict `.git` pruning in `_non_ignored_worktree_dirs` strictly to tracked gitlinks (`rel in submodules`) and verified nested Git repository boundaries (an actual `.git/` directory containing regular file `HEAD`, or a regular `.git` file beginning with `gitdir:` pointing to an existing directory containing regular file `HEAD`), never pruning directories solely because they contain an arbitrary `.git` fixture file or symlink.
2. `lib/claude_run.MANIFEST.sha256` - update tracked SHA-256 for `lib/claude_run.py`.
3. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for bundled `lib/claude_run.py` and `lib/claude_run.MANIFEST.sha256` in `flow-doctor` and `flow-repair`.
4. `tests/test_claude_run.py` - add a regression test proving a tracked `pkg/.git` fixture file with arbitrary text does NOT hide a `pkg/empty` directory mode change (0755 -> 0700 under `umask 077` safety), and replace the non-discriminating 130-level transcript depth test with a complete valid transcript carrying the exact canonical `<cpp-review-patch>` frame and `REVIEW_FINDINGS_ANSWER` that is accepted at exact nesting depth 128 and refused at depth 129.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including tracked `pkg/.git` arbitrary fixture file, verified nested git repos, initialized submodules, and empty non-ignored dirs under umask 077) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (persisted code-review transcripts at exact 128-level accepted vs 129-level refused depth boundary and unpaired surrogates) and one that has not (`/claude:ask`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local git repos and submodules only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - umask 077 empty-dir chmod with tracked `pkg/.git` fixture file and unreadable ignored dir pruning |
| Home and temporary paths | will test - isolated HOME/XDG and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: AGY command skills (`claude-ask`, `claude-code_review`), `scripts/flow-helpers-install.sh`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.

<!-- flow-run n=6 id=57dfe65ea8754d238c1791bcbceb3e7c -->
## Run 6

- Run-id:            57dfe65ea8754d238c1791bcbceb3e7c
- Run-start:         368f500673b2c5f990ba7cb2fef2c8e69e828f75
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2061 pass-6

### Section B evidence
Inspected both remaining Host Codex Pass 5 findings against `368f500673b2c5f990ba7cb2fef2c8e69e828f75` in `lib/claude_run.py` (`_is_nested_git_repo` lines 599-649) and `tests/test_claude_run.py`. Zero paid Claude calls will be made.

### Section C - the approved plan
1. `lib/claude_run.py` - harden `_is_nested_git_repo`: keep explicit `.git` symlink rejection (never follow symlinks), verify readability of `.git`, `.git/HEAD`, and pointer targets / target `HEAD` first so `PermissionError`/`EACCES` fails closed (`Refused`), require exact `"gitdir: "` prefix without trailing whitespace stripping, and verify genuine Git repository boundaries authoritatively via `git rev-parse --resolve-git-dir` (failing closed if git reports permission errors).
2. `lib/claude_run.MANIFEST.sha256` - update tracked SHA-256 for `lib/claude_run.py`.
3. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for bundled `lib/claude_run.py` and `lib/claude_run.MANIFEST.sha256` in `flow-doctor` and `flow-repair`.
4. `tests/test_claude_run.py` - add red-on-`368f5006` regression tests verifying missing space in `gitdir:...`, trailing whitespace in `gitdir: <path> `, and dummy `.git/HEAD`-only dirs are NOT pruned (subdirectory mode change still detected), and inaccessible `.git/HEAD`, inaccessible pointer target dir, and inaccessible pointer target `HEAD` fail closed with `Refused` (and exit 3 before launch).

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (invalid `gitdir:...`/trailing-space/dummy-HEAD non-pruning, verified nested git repos, and unreadable boundary fail-closed) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY command skill packaging (`tests/test_antigravity_command_skills.py`); claude install not covered until live host install |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - standalone runner and packaging |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (persisted code-review transcripts) and one that has not (`/claude:ask`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local git repos and submodules only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - umask 077 empty-dir chmod and mode-0000 `.git/HEAD` / pointer target fail-closed refusal |
| Home and temporary paths | will test - isolated HOME/XDG and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | not applicable - uses fake claude injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: AGY command skills (`claude-ask`, `claude-code_review`), `scripts/flow-helpers-install.sh`, `scripts/claude-run.py`, `scripts/counter-model-receipt.py`, and `controls/claude-run` consume `lib/claude_run.py`.
