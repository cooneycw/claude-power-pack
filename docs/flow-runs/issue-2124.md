# Flow run record - issue #2124

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=7cfda2c08731473c8fdfa2511aa0f1f4 -->
## Run 1

- Run-id:            7cfda2c08731473c8fdfa2511aa0f1f4
- Run-start:         4bd8aafa99731bbee6b7411480e3abbca315bbdb
# ELI5 Gate: Issue #2124

### Section A

When a user runs `/cpp:init` on a project with Antigravity selected and the `agy` CLI (Antigravity's command-line tool) is not installed on that machine, `/cpp:init` runs a probe, confirms `agy` is absent, installs no Antigravity files, and writes a validated install receipt (`.claude/cpp-install.json`) recording that supported absence. Today, `/cpp:status` Step 8b ignores that probe-confirmed absence: its inline check sees `"antigravity"` in the receipt's selected list and forces `AGY_SELECTED=yes`, which makes the skills checker (`scripts/install-drift.sh` -> `scripts/antigravity-skill-sync.py`) and the global-rules checker (`scripts/antigravity-global-rules.py`) emit false "drift (absent)" warnings for an install that deliberately installed nothing.

At the same time, a project receipt only describes one project's install, while Antigravity's files live in the shared user `HOME` (`~/.gemini/config/`). Another project on the same machine may have installed CPP-managed Antigravity skills, legacy `SKILL.md` files (installed before the ownership ledger existed), an MCP ownership ledger, or a CPP-managed `GEMINI.md` global-rules file, or a path there may be unreadable or a FIFO (named pipe that would block a naive shell reader forever). This change replaces Step 8b's naive inline check with a strictly read-only, import-isolated (`python3 -I -B`) Python selection resolver that consults the authoritative receipt validator (`scripts/cpp-install-receipt.py`) by absolute `CPP_DIR` path and the real `O_NOFOLLOW | O_NONBLOCK` ownership readers in `lib/host_update/antigravity.py`, `lib/antigravity_mcp.py`, and `lib/antigravity_global_rules.py`: it suppresses false drift (`no`) ONLY when the receipt confirms `agy` is absent with nothing managed AND the shared `HOME` is cleanly verified to hold no CPP ownership; keeps live checking (`auto`) whenever any CPP ownership evidence exists; and propagates `unknown` end-to-end (never collapsing into `absent`, `not-applicable`, or `auto` anywhere downstream, and never blocking on a FIFO) whenever any examined path is unreadable, non-regular, symlinked, or corrupt.

### Section B

- **Verdict:** Still needed
- **Evidence (since `2026-12-16T15:25:47Z`):**
  - **Commits touching `.claude/commands/cpp/status.md` or `lib/host_update/`:** `1666d694` (#2052), `083b2212` (#2188), `c76d91ec` (#2175), `52253f21` (#2113), `f1276670` (#2173), `ac3d8685` (#2111 / PR #2134). Commit `ac3d8685` explicitly kept `/cpp:status` Step 8b byte-identical to `main` and narrowed the receipt-driven AGY drift selection to `#2124`. On `4bd8aafa`, `.claude/commands/cpp/status.md:604-615` still sets `AGY_SELECTED=yes` whenever `_cap_sel antigravity` matches.
  - **Merged PRs since `2026-12-16`:** `#2225`, `#2224`, `#2222`, `#2221`, `#2219`, `#2218`, `#2217`, `#2216`, `#2215`, `#2214`, `#2210`, `#2207`, `#2203`, `#2201`, `#2199`, `#2193`, `#2187`, `#2186`, `#2185`, `#2184`, `#2183`, `#2182`, `#2181`, `#2180`, `#2179`, `#2178`, `#2177`, `#2174`, `#2172`, `#2171`, `#2169`, `#2168`, `#2164`, `#2162`, `#2152`, `#2147`, `#2143`, `#2142`, `#2141`, `#2135`, `#2134`. None address `#2124`.
  - **Related/duplicate/superseding issues considered:** `#2111` (closed via PR `#2134`, explicitly deferred shared-HOME drift selection to `#2124`), `#2120` (open, `/cpp:init` post-#2111 hardening), `#2116` (open, Codex/Qwen/Gemma absent branches), `#1876` (Antigravity epic), `#2110` (selective harness tests). None duplicate or supersede `#2124`.
  - **Sibling worktrees on this host touching `.claude/commands/cpp/status.md`, `scripts/cpp-install-receipt.py`, `scripts/install-drift.sh`, `scripts/antigravity-skill-sync.py`, `scripts/antigravity-global-rules.py`, `lib/antigravity_global_rules.py`, `lib/host_update/`:** none (verified via `git worktree list --porcelain` + `git log HEAD --not --remotes`).
- **Reasoning:** The false-drift bug on receipt-confirmed absent `agy` is live on `main` (`4bd8aafa`) at `.claude/commands/cpp/status.md:604-615`, and none of the post-filing commits, PRs, or sibling worktrees address it.

### Section C

1. `lib/host_update/antigravity.py` - Add strictly read-only `HomeOwnership` and `inspect_home_ownership(home: Path)` reusing the existing `O_NOFOLLOW | O_NONBLOCK` readers (writes nothing, creates no directory, opens no ledger for write): skills ledger and legacy `SKILL.md` markers (topic and command skills) via `AntigravityAdapter` (`anchor()`, `Scope`, `read_ledger`, `legacy`), MCP ownership ledger via `lib.antigravity_mcp._open_config_dir` and `_read_ownership`, and CPP-managed `GEMINI.md` (plus unreadable/FIFO `GEMINI.local.md`) via `lib.antigravity_global_rules._check_home_not_symlink`, `_open_dir_nofollow`, `_read_regular_at`, and `MARKER`. Fails closed to `"unknown"` on symlink, FIFO, non-regular file, `EACCES`, corrupt JSON, conflicting marker, or missing PyYAML when `SKILL.md` exists.
2. `scripts/antigravity-skill-sync.py` - Add `--drift-selection` (`--project-dir`, `--home`, optional `--json`) loading `scripts/cpp-install-receipt.py`'s `validate()` and `absent_capabilities()` strictly by absolute path (`Path(__file__).resolve().parent / "cpp-install-receipt.py"`, never `sys.path` or `cwd`) and `lib.host_update.antigravity.inspect_home_ownership(home)`. Extend `--selected` in `--host-check` to accept `unknown` (returning `State.UNKNOWN`, exit 4, never collapsing into `not-applicable` or `absent`).
3. `scripts/install-drift.sh` - Extend `--agy-selected` validation and `antigravity-skill-sync.py` invocation (`python3 -I -B`) to accept and preserve `unknown` end-to-end without collapsing into `not-applicable`, `absent`, or `auto`.
4. `lib/antigravity_global_rules.py` - Extend `check()` and `write()` `selected` handling so `"unknown"` (or any unrecognized value) fails closed to `EXIT_UNKNOWN` (`unknown`, exit 4) with zero writes, never collapsing into `absent`, `not-applicable`, or `auto`.
5. `scripts/antigravity-global-rules.py` - Extend `--selected` CLI choices to `("auto", "yes", "no", "unknown")`.
6. `.claude/commands/cpp/status.md` - Update Step 8b to call `python3 -I -B "$CPP_DIR/scripts/antigravity-skill-sync.py" --drift-selection --project-dir "$PWD" --home "${CPP_INSTALL_DRIFT_HOME:-$HOME}"` (preserving `CPP_INSTALL_DRIFT_AGY_SELECTED` env override and `_cap_sel` fallback when `antigravity-skill-sync.py` is absent, passing `--agy-selected "$AGY_SELECTED"` when env unset and `AGY_SELECTED != auto`, running `antigravity-global-rules.py` under `python3 -I -B --home "${CPP_INSTALL_DRIFT_HOME:-$HOME}" --selected "${CPP_INSTALL_DRIFT_AGY_SELECTED:-$AGY_SELECTED}"`, and emitting `[!] Antigravity ownership: UNKNOWN (...)` on `unknown`). Keep within `make command-docs-budget-check`.
7. `tests/test_cpp_status_agy_absent_drift.py` - End-to-end and per-reader test suite using throwaway `tmp_path` `HOME` (with byte-identical before/after `HOME` snapshot assertions on every test) covering RED-FIRST absent-agy (empty and leftover config dir), two-project damaged/stale managed `GEMINI.md`, skills ledger drift, legacy topic & command `SKILL.md` markers, MCP ledger, skills-only absent-CLI receipt, FIFO wall-clock bound, symlink/corrupt/EACCES `UNKNOWN` cases, named downstream-reader tests for `install-drift.sh`, `antigravity-global-rules.py`, and `antigravity-skill-sync.py`, consumer-`cwd` + poisoned-`PYTHONPATH` import isolation, `CPP_INSTALL_DRIFT_AGY_SELECTED` override, and `_cap_sel` fallback.
8. `docs/flow-runs/issue-2124.md` - Approved plan record with RED-FIRST evidence on `4bd8aafa`.
9. `docs/flow-runs/issue-2124.as-read.md` - Issue `#2124` as-read digest.
10. `docs/flow-runs/issue-2124.lanes-demonstrated.md` - Verification and reader ledger.
11. `docs/measurements/counter-model` - Binding `--required` counter-model review receipt (committed after Codex + native Claude second review).

- **Orchestrator Gate Conditions (`rev=71`, `GATE: GO-WITH-CONDITIONS #2124`):**
  - `/cpp:status` stays strictly read-only; every new test asserts byte-identical before/after throwaway `HOME` snapshot (`inspect_home_ownership` writes nothing, creates no directory, opens no ledger for write).
  - Three-valued verdict end-to-end: `unknown` never collapses into `absent`, `not-applicable`, or `auto` anywhere downstream (`install-drift.sh`, `antigravity-global-rules.py`, `antigravity-skill-sync.py`); one named test per downstream reader.
  - `importlib` loads `scripts/cpp-install-receipt.py` by absolute `CPP_DIR` path (never `sys.path`/`cwd`); `--drift-selection` runs under `python3 -I -B`; consumer-`cwd` shadowing test included.
  - FIFO/symlink/EACCES/corrupt cases verified; FIFO reads bounded by `O_NONBLOCK` with wall-clock assertion.
  - `CPP_INSTALL_DRIFT_AGY_SELECTED` override and `_cap_sel` fallback each verified by a dedicated test.
  - Security-class reviews: binding `--required` Codex review + native Claude second review.
- **RED-FIRST verification on untouched `4bd8aafa`:**
  - Command: `uv run --extra dev pytest -v -o addopts= tests/test_cpp_status_agy_absent_drift.py`
  - Result: exit `1` (`23 failed, 4 passed`); specifically all 3 cases of `test_step_8b_absent_agy_empty_and_leftover_config_no_drift` (`empty`, `empty-config-dir`, `leftover-non-cpp-files`) failed RED with `DRIFT (absent):` and `[!] Antigravity global rules: absent (exit 3)` on untouched `main` (`4bd8aafa`).
- **Mirrors and `codex-baseline.json` (`python3 scripts/codex-skill-sync.py --list-mirrors`):**
  - `lib/host_update/antigravity.py`, `scripts/antigravity-skill-sync.py`, `scripts/install-drift.sh`, `lib/antigravity_global_rules.py`, `scripts/antigravity-global-rules.py`, `.claude/commands/cpp/status.md`: ALL `NOT BUNDLED`. `codex-baseline.json` is NOT involved.
- **Scope estimate:** 7 code/test files (~220 lines prod + ~500 lines tests) + flow-run docs and receipt.
- **Plan challenge (issue #859):** No material concern found.
- **Risks:**
  - Root uid 0 in Woodpecker `ci-shape` containers bypasses `chmod 000`; `chmod 000` tests are guarded with `os.geteuid() != 0`, while FIFO, symlink, and corrupt JSON cases run unconditionally under every uid.
  - Never run any status/refresh test against real `$HOME`; every test isolates `HOME` and `CPP_INSTALL_DRIFT_HOME` to `tmp_path`.

### Lanes for this change

`LANE_FILE_AGE: fresh - last reviewed 39 days ago (threshold 60)`

| Lane | Choice | Values / Rationale |
|---|---|---|
| Checkout | will test | linked worktree (this flow run) and disposable regular checkouts in `tests/test_cpp_status_agy_absent_drift.py` |
| Harness | not applicable | None of the modified sources are bundled into Codex or AGY skill packages (`NOT BUNDLED`) |
| Driver | not applicable | No runner/driver code (`lib/*_run.py`) touched |
| Coordination | not applicable | No Kyle or wave coordination code touched |
| CI provider | will test | Woodpecker PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) runs on push |
| Project state | will test | a repository that has adopted a feature's file or record (partial, validated absent-agy unmanaged/skills-only, and present-agy `.claude/cpp-install.json`) and one that has not (no receipt) |
| Toolchain version | not applicable | Standard Python 3.11 + bash invocation |
| Clone shape | will test | full clone locally + `depth-1` and `depth-1` with `filter=tree:0` via local `make ci-shape-check` and Woodpecker `ci-shape` |
| Run location | will test | invoked from the CPP root and from another directory (project `cwd` outside `CPP_DIR` in Step 8b tests) |
| Gate target | not applicable | No change to `lib/cicd/` |
| Wave role state | not applicable | No change to `flow-wave-registry.sh` |
| CI shape identity | not covered | Local non-root `make ci-shape-check` leaves root `UNKNOWN`; real uid 0 runs on Woodpecker `ci-shape` |
| Source permissions | will test | `umask 022` locally; `umask 000` on Woodpecker `ci-shape` |
| Home and temporary paths | will test | Throwaway `tmp_path` `HOME` and `CPP_INSTALL_DRIFT_HOME` (empty, leftover config dir, shared-HOME ownership, FIFO/symlink/`chmod 000`) |
| Tool discovery | not applicable | No `PATH` staging or vendor CLI discovery changes |
| CI environment | will test | `CI` unset locally; `CI=true` on Woodpecker PR pipeline |
| Reader: `status.md` Step 8b -> `antigravity-skill-sync.py` -> `install-drift.sh` and `antigravity-global-rules.py` | will test | Real Step 8b bash block + dedicated downstream reader tests + negative controls (`antigravity-install-drift`, `antigravity-global-rules`, `antigravity-skill-build`, `antigravity-command-skill-build`, `cpp-install-receipt`) |
