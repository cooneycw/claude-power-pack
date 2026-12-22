# Flow run record - issue #2123

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=e58b81be8a724aad9b69e51a944bcf41 -->
## Run 1

- Run-id:            e58b81be8a724aad9b69e51a944bcf41
- Run-start:         06f41b24767ee86219bf26574845a508d12340eb
### Section B evidence
Inspected since issue creation (5 days ago):
- Commits touching `tests/test_host_update_adapters.py` and `tests/test_host_update_command.py`: `test_host_update_adapters.py` (`#2173` pycache recovery) and `test_host_update_links.py` (`#2113` projection allowlist); none addressed inherited `GIT_*` or `SECOND_OPINION_URL` isolation (#2123).
- Related PRs/issues: #2112 deleted its importing test by orchestrator ruling and opened #2123 to fix the shared host_update fixtures; #2123 is open with zero linked PRs at `origin/main` `06f41b24767ee86219bf26574845a508d12340eb`.
- Host sibling lanes: `#2161` (`agy-worker-02`: `lib/cicd/enrolment.py`, `controls/pinned-enrolment-default-ref/*`, `controls/census.md`, `docs/agents/generated-ci-enrolment.md`, `tests/test_template_enrolment.py`, `controls/antigravity-skill-build/codex-baseline.json`) and `#2122` (`agy-worker-03`: `tests/test_copilot.py`, `docs/flow-runs/issue-2122.*`) - 100% disjoint from all proposed `#2123` files.
- Verified `scripts/codex-skill-sync.py --list-mirrors` on every proposed file: ALL are `NOT BUNDLED` (zero `codex-baseline.json` overlap).
- Direct audit at `06f41b24`:
  - `tests/test_host_update_adapters.py:22-26`: `git(root, *args)` runs `subprocess.run(["git", "-C", str(root), *args], ...)` with inherited `os.environ` (no `env=isolated_git_environment()`), exposing `source_template`, `source`, `request`, and all 7 importing suites (`adapter_transactions`, `ci_shape`, `command`, `integration`, `links`, `permissions`, `source_gc`).
  - `tests/test_host_update_adapters.py:118-121,142,252`: `cli()`, `skills-check.py`, and `CLI refresh` inherit `GIT_*` and `SECOND_OPINION_URL` (L252 also inherits `CPP_DEFER_SURFACES`).
  - `tests/test_host_update_command.py:229,296-305,594,618,637,648,652,740,868`: `run_maintained()` and sibling bash/python/git calls build `dict(os.environ, ...)` or inherit `os.environ` directly, leaking `GIT_*` and `SECOND_OPINION_URL`.
  - `tests/test_host_update_cli.py:21,72`, `tests/test_host_update_permissions.py:39`, `tests/test_host_update_transactions.py:80,198`, `tests/test_host_update_links.py:496,517,534,584,716,728`, `tests/test_host_update_ci_shape.py:125,247`: inherit `GIT_*` and/or `SECOND_OPINION_URL` (and `CPP_DEFER_SURFACES`).
  - `lib/antigravity_mcp.py:388` and `lib/qwen_mcp.py:511` read `os.environ.get("SECOND_OPINION_URL")` in-process during `run_host()` tests unless stripped by `tests/conftest.py`.
  - `tests/test_host_update_source_gc.py:18-22` currently relies on `source_template` inheriting `GIT_CONFIG_COUNT`/`GIT_TRACE2_EVENT`; once `git()` uses `isolated_git_environment()`, that test must adopt the `PATH` `git` wrapper pattern already used in `tests/test_host_update_control_gc.py:44-52`.
- Necessity verdict: Still needed.

### Section C - the approved plan
1. `tests/test_host_update_adapters.py` - Add `isolated_host_update_env(base=None, *, defer_surfaces=None, **updates)` building on `lib.disposable_git.isolated_git_environment(base)` (stripping all `GIT_*` routing/config vars and setting `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_SYSTEM=os.devnull`, `GIT_CONFIG_GLOBAL=os.devnull`) and removing `SECOND_OPINION_URL` and `CPP_DEFER_SURFACES` (re-adding `CPP_DEFER_SURFACES=defer_surfaces` only when explicitly requested). Update `git()` (L22) to pass `env=isolated_git_environment()`, and update `cli()` (L118), `skills-check.py` (L142), and `CLI refresh` (L252) to pass `env=isolated_host_update_env()`.
2. `tests/conftest.py` - Strip ambient `SECOND_OPINION_URL` in `isolate_flow_wave_session_env` and `isolate_flow_wave_lineage` (same autouse pattern as `CODEX_THREAD_ID`/`ANTIGRAVITY_CONVERSATION_ID`, keeping explicit per-test `monkeypatch.setenv`/`env=` overrides unaffected) so in-process `host_update` tests (`run_host`, `AntigravityAdapter`, `QwenAdapter`) are never altered by a caller's `SECOND_OPINION_URL=/sse`.
3. `tests/test_host_update_command.py` - Update `run_maintained()` (L298) and the remaining subprocess calls (L229, L594, L618, L652, L740, L868) to build their child environment via `isolated_host_update_env(...)`, and update L637 (`git cat-file`) and L648 (`git show`) to pass `env=isolated_git_environment()`.
4. `tests/test_host_update_cli.py`, `tests/test_host_update_permissions.py`, `tests/test_host_update_transactions.py`, `tests/test_host_update_links.py`, `tests/test_host_update_ci_shape.py` - Route all fixture `git` and subprocess helper environments through `isolated_git_environment()` / `isolated_host_update_env()` so zero `host_update` test subprocesses inherit caller `GIT_*`, `SECOND_OPINION_URL`, or unintended `CPP_DEFER_SURFACES`.
5. `tests/test_host_update_source_gc.py` - Update `test_source_publication_joins_automatic_gc` to inject `GIT_TRACE2_EVENT` and `-c gc.auto=1` through a `PATH` `git` executable wrapper (matching `tests/test_host_update_control_gc.py:44-52`) so real automatic GC joining stays verified while `source_template` properly strips inherited `GIT_*`.
6. `tests/test_host_update_env_isolation.py` - Add dedicated decoy-repo and `SECOND_OPINION_URL` regression tests (verified RED on `06f41b24`, GREEN after fix):
   - Decoy Git repository with an initial commit and a staged change: test both (a) inherited `GIT_INDEX_FILE=<decoy>/.git/index` alone and (b) inherited `GIT_DIR=<decoy>/.git` + `GIT_WORK_TREE=<decoy>` (plus `GIT_COMMON_DIR`, `GIT_OBJECT_DIRECTORY`, `GIT_CONFIG_PARAMETERS`) across `source_template`, `source`, `git()`, `test_host_update_adapters.cli()`, `test_host_update_command.run_maintained()`, `test_host_update_cli.cli()`, and `git clone` paths, asserting decoy `.git/index` bytes, `HEAD`, `git diff --cached`, and `git status --porcelain` are byte-for-byte unchanged.
   - `SECOND_OPINION_URL=http://localhost:8080/sse` in caller environment (tested via `monkeypatch.setenv` against `cli()` and `run_maintained()`, and via a real nested `pytest` subprocess with `SECOND_OPINION_URL=http://localhost:8080/sse` executing in-process and subprocess `antigravity`/`qwen` refresh tests) verifying zero verdict change (`exit_code == 0`, `current`).
7. `docs/flow-runs/issue-2123.md`, `docs/flow-runs/issue-2123.as-read.md`, `docs/flow-runs/issue-2123.lanes-demonstrated.md` - Plan record, as-read snapshot, and demonstrated lanes evidence (ASCII `-` only).

Scope: 10 test/conftest files (all `NOT BUNDLED`) + 3 flow-run record files (13 files total; plus future timestamped counter-model receipt `docs/measurements/counter-model/<ts>-issue-2123.json` after Step 5). Zero product code edits and zero `codex-baseline.json` overlap.

Risks:
- Removing `SECOND_OPINION_URL` in `tests/conftest.py` autouse fixtures could affect any existing test that implicitly relied on a caller's ambient `SECOND_OPINION_URL`; audited all `SECOND_OPINION_URL` test occurrences via `git grep`: zero tests expect an ambient caller value (all tests testing overrides pass explicit `env=` or `monkeypatch.setenv`).
- `tests/test_host_update_source_gc.py` uses `GIT_CONFIG_COUNT` / `GIT_TRACE2_EVENT`; switching it to the `PATH` `git` wrapper preserves its exact GC-join test while allowing `source_template` to isolate `GIT_*`.

### Lanes for this change
LANE_FILE_AGE: fresh - last reviewed 32 days ago (threshold 60)

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (`claude-power-pack-issue-2123-...` running all 14 `tests/test_host_update_*.py` suites, `tests/test_antigravity_mcp.py`, `tests/test_qwen_mcp.py`, `tests/test_mcp_json_override.py`, and solo `flow-finish-gate.sh`); main checkout not run directly |
| Harness | not applicable | test-only fixture isolation (`NOT BUNDLED` in `codex/skills/` or `antigravity/skills/`); no harness adapter product code changed |
| Driver | not applicable | no `/flow:auto`, `/codex:auto`, `/qwen:auto`, or `/gemma:auto` driver-parity command verbs changed |
| Coordination | not applicable | host_update test fixture env isolation has no Kyle coordination involvement |
| CI provider | not applicable | no Woodpecker or GitHub Actions CI-provider helper output changes |
| Project state | not applicable | no repository adoption file or record schema changed |
| Toolchain version | will test | host git, bash, uv, and Python 3.11 via targeted sequential pytest, `ruff`, `mypy`, and solo `flow-finish-gate.sh`; CI's pinned uv and Python exercised on Woodpecker PR CI |
| Clone shape | not applicable | decoy-repo fixture isolation creates owned full/shallow clones in `tmp_path` independent of outer clone depth |
| Run location | will test | invoked from the cpp root (pytest in worktree) and from another directory (`run_maintained` runs with `cwd=home.parent`, `cli` with `cwd=tmp_path`, nested pytest with hostile `GIT_DIR`/`GIT_INDEX_FILE` pointing at decoy repo in `tmp_path`) |
| Gate target | not applicable | test fixture environment isolation only; no gate target contract changed |
| Wave role state | not applicable | host_update test fixtures do not read or write wave registry or mailbox state |
| CI shape identity | not covered | local `ci-shape-check` tier `local` runs as non-root local; real uid 0 pinned image is exercised on Woodpecker's uid 0 CI image |
| Source permissions | not applicable | fixture env isolation does not alter file permission handling (`umask 0022` used for local checks) |
| Home and temporary paths | will test | decoy repository, disposable fixture sources, and isolated `$HOME` directories under pytest `tmp_path` |
| Tool discovery | will test | host `git`, `bash`, `python3` on PATH plus custom `PATH` `git` wrapper in `tests/test_host_update_source_gc.py`; minimal runtime PATH covered via `ci-shape-check` |
| CI environment | will test | CI unset (local pytest) and `CI=true` (local `CI=true` targeted run + Woodpecker PR CI) |
| Reader: `tests/test_host_update_{adapter_transactions,ci_shape,command,integration,links,permissions,source_gc}.py` (import `git`, `source_template`, `source`, `cli`, `request` from `tests/test_host_update_adapters.py`; found via `git grep test_host_update_adapters tests/`) | tested against real output | all 14 `tests/test_host_update_*.py` suites execute sequentially against the updated helpers, both cleanly and under hostile `GIT_*` + `SECOND_OPINION_URL=http://localhost:8080/sse` |
| Reader: `lib/disposable_git.py` (`isolated_git_environment()` consumed by `tests/test_host_update_*.py`; found via `git grep isolated_git_environment`) | tested against real output | exercised through real `git` subprocesses against a staged decoy repository in `tests/test_host_update_env_isolation.py` |
| Reader: `tests/test_antigravity_mcp.py`, `tests/test_qwen_mcp.py`, `tests/test_mcp_json_override.py`, `tests/test_mcp_drift.py` (test `SECOND_OPINION_URL` alongside `tests/conftest.py`; found via `git grep SECOND_OPINION_URL tests/`) | tested against real output | all 4 suites run against the updated `tests/conftest.py` to confirm explicit `SECOND_OPINION_URL` tests stay 100% green |
