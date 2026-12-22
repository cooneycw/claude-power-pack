# Flow run record - issue #2113

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=61f6f9382aa6438ba4e09977281a3bf4 -->
## Run 1

- Run-id:            61f6f9382aa6438ba4e09977281a3bf4
- Run-start:         f12766704f31e1406dfc68d2a1338951ac95f78d
- Issue:             #2113
- Base SHA:          f12766704f31e1406dfc68d2a1338951ac95f78d
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave claude-finish, outbox-agy-worker-03.md rev 15, GATE: GO-WITH-CONDITIONS #2113)
- Recorded at:       2026-12-21T20:05:10Z

### Section B evidence
- Commits since 2026-12-15T23:03:50Z: none touching `lib/host_update/links.py`, `scripts/flow-helpers-install.sh`, `scripts/install-drift.sh`, or `tests/test_host_update_links.py`.
- Merged PRs inspected: #2179 (#2173), #2178 (#2165), #2174 (#2167), #2172 (#2166), #2171 (#1877), #2169, #2168, #2164, #2162, #2152, #2147, #2143, #2142, #2141, #2121, #2119 (#2108), #2118 (#2105) - none address `ClaudeLinks` admitting `counter-model-codex-projection.json`.
- Duplicate/superseding issues: none (inspected #2113, #2097, #1889, #2154, #2155, #2173, #1619, #1934).
- Sibling worktrees: none (checked all worktrees from `git worktree list --porcelain` for unpushed commits touching those 4 paths; all readable, 0 matches).

### Section C - the approved plan
1. `lib/host_update/links.py` - Define `SCRIPT_DATA_FILES = frozenset({"counter-model-codex-projection.json"})` beside `KINDS`. In `ClaudeLinks.manifest()`, admit `scripts/<name>` when `name in SCRIPT_DATA_FILES` strictly at Git mode `100644` (raising `AdapterError("managed script companion data file must have mode 100644", exit_code=4)` if marked `100755` in Git; existing line 160 verifies exact Git blob SHA-1, `stat.S_ISREG`, and non-executable on-disk mode `not (info.st_mode & 0o111)`), while keeping all other `scripts/*` restricted to `100755` so arbitrary `100644` files under `scripts/` are never blanket-linked. In `ClaudeLinks.retired()`, admit mode `100644` blobs only when `kind.name == "scripts"` and `name in SCRIPT_DATA_FILES`.
2. `tests/test_host_update_links.py` - Add regression and ADR 0008 negative-control tests (verified red-on-old-code / green-on-new-code): (a) end-to-end test running real `scripts/flow-helpers-install.sh`, `scripts/cpp-host-update.py` (`refresh` and `verify` on `claude-links`), `scripts/flow-helpers-install.sh --check`, `scripts/install-drift.sh --json`, and installed `~/.claude/scripts/counter-model-receipt.py` confirming exit `0`, zero conflicts, zero missing/unlinked/orphaned helpers, and working sealed projection load; (b) `/cpp:init`-like seed without `counter-model-codex-projection.json` refreshed by `cpp-host-update.py` creating the missing symlink cleanly so both `flow-helpers-install.sh --check` and `install-drift.sh --json` exit `0`; (c) ADR 0008 negative control proving an unlisted `100644` `scripts/*` symlink (`cpp-host-update.py` and `fixture-plain.py`) still reports `State.UNMANAGED` (`exit 1`, `orphan ownership unproven; preserve and review`) and is preserved untouched; (d) marking `scripts/counter-model-codex-projection.json` executable (on-disk `chmod +x` or tracked `100755`) is refused with `exit_code == 4` (`State.UNKNOWN`); (e) retiring allowlisted `counter-model-codex-projection.json` prunes its dangling symlink via `retired()` while retiring an unlisted `100644` file leaves its dangling symlink preserved as `State.UNMANAGED`; (f) parity check pinning that `SCRIPT_DATA_FILES` equals the non-`100755` entries of `scripts/flow-helpers-install.sh`'s `HELPERS` array.

Scope: 2 files, ~120 lines (Tier 1)
Risks:
- Adding a future `100644` companion data file to `flow-helpers-install.sh`'s `HELPERS` array without updating `SCRIPT_DATA_FILES` would recreate drift; mitigated by the parity assertion in `tests/test_host_update_links.py`.
- Existing assertions in `tests/test_host_update_command.py::assert_shared_executable_population` and `controls/claude-host-links/run-case.py` remain unaffected.

### Lanes for this change

Readers searched via `grep -rn "ClaudeLinks\|from \.links import\|from lib\.host_update\.links import" lib/ scripts/ tests/ controls/` (confirmed finding `lib/host_update/host.py`, `tests/test_host_update_command.py`, `tests/test_host_update_links.py`) and `grep -rn "counter-model-codex-projection" lib/ scripts/ tests/ controls/ .claude/` (confirmed finding `scripts/flow-helpers-install.sh`, `scripts/counter-model-receipt.py`, `controls/antigravity-skill-build/codex-baseline.json`).

| Lane | Answer | Details |
|---|---|---|
| Checkout | not applicable | `ClaudeLinks` resolves the persistent source checkout from `self.source`/`request.revision.snapshot_root` via `git ls-tree`, independent of main checkout vs linked worktree. |
| Harness | will test | Claude install (`claude-links` symlink backend in `~/.claude/scripts/`) tested end-to-end via real `scripts/cpp-host-update.py`, `scripts/flow-helpers-install.sh`, and `scripts/install-drift.sh` in `tests/test_host_update_links.py`; Codex install is unaffected (already bundles `counter-model-codex-projection.json` via `codex-skill-sync.py`). |
| Driver | not applicable | Change is in `lib/host_update/links.py` (host link updater), not in `/flow:auto` or delegated driver command orchestration. |
| Coordination | not applicable | `ClaudeLinks` has no Kyle coordination branch. |
| CI provider | not applicable | `ClaudeLinks` has no CI-provider branch. |
| Project state | not applicable | Operates on CPP host `~/.claude/scripts/` installations, not per-repo adopted feature files. |
| Toolchain version | will test | the host or container's installed versions exercised by running host `python3`, `git`, and `bash` against `cpp-host-update.py`, `flow-helpers-install.sh`, `install-drift.sh`, and `counter-model-receipt.py` in `tests/test_host_update_links.py`; CI's pinned uv and Python runs in PR CI. |
| Clone shape | not applicable | `ClaudeLinks.manifest()` uses `git ls-tree -rz HEAD` and `retired()` already preserves unproven orphans on shallow clones (`test_shallow_missing_orphan_history_preserves_unknown_link`). |
| Run location | not applicable | `ClaudeLinks` resolves paths strictly from `home` and `source`, independent of caller cwd. |
| Gate target | not applicable | `ClaudeLinks` does not invoke target-repo CI/CD gate runners. |
| Wave role state | not applicable | `ClaudeLinks` does not read or mutate wave registry state. |
| CI shape identity | will test | non-root local exercised via focused pytest (`tests/test_host_update_links.py`, `tests/test_host_update_command.py`, `tests/test_install_drift.py`) and solo `flow-finish-gate.sh` (`make verify`); real uid 0 pinned image runs in PR CI. |
| Source permissions | not applicable | `ClaudeLinks.manifest()` enforces exact Git blob mode (`100644` for `SCRIPT_DATA_FILES`, `100755` for executables) against on-disk executable bits (`st_mode & 0o111`), independent of group/other umask bits. |
| Home and temporary paths | will test | private HOME and direct TMPDIR exercised via `tmp_path` in `tests/test_host_update_links.py`; ordinary HOME and symlink TMPDIR are not separately exercised by the new tests (existing `test_pinned_snapshot_under_symlinked_tmpdir` covers symlink TMPDIR). |
| Tool discovery | not applicable | `ClaudeLinks` invokes `git` via `_source_git` and Python stdlib OS calls, independent of minimal-PATH stagers. |
| CI environment | not applicable | `ClaudeLinks` has no `CI` environment branch. |
| Reader: `lib/host_update/host.py` and `scripts/cpp-host-update.py` (`run_host`, CLI) | tested against real output | `tests/test_host_update_links.py` runs real `scripts/cpp-host-update.py refresh --select claude-links` and `verify` and asserts JSON state and exit codes. |
| Reader: `scripts/flow-helpers-install.sh --check` and `scripts/install-drift.sh --json` | tested against real output | `tests/test_host_update_links.py` runs both real scripts against the refreshed `HOME` and asserts `OK counter-model-codex-projection.json`, zero `MISSING`/`UNLINKED`/`ORPHANED`, and exit `0`. |
| Reader: `scripts/counter-model-receipt.py` | tested against real output | `tests/test_host_update_links.py` invokes `~/.claude/scripts/counter-model-receipt.py` through the installed symlink to confirm sealed projection loading works. |
| Reader: `tests/test_host_update_command.py::assert_shared_executable_population` and `controls/claude-host-links/run-case.py` | reader unchanged | Neither exercises `counter-model-codex-projection.json`; unlisted `100644` files (`manifest-not-executable.sh`, `cpp-host-update.py`) remain excluded from `manifest["scripts"]`. |
