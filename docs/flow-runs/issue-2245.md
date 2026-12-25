# Flow run record - issue #2245

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=2e8509b3f8da4a019668e5d97087d75f -->
## Run 1

- Run-id:            2e8509b3f8da4a019668e5d97087d75f
- Run-start:         67684b33ff1ff52c16a0104768d91b4bd1b20e40
- Issue:             #2245
- Base SHA:          67684b33ff1ff52c16a0104768d91b4bd1b20e40
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (GATE: GO-WITH-CONDITIONS #2245, outbox-worker-04.md rev 85)
- Recorded at:       2026-12-24T23:19:00Z

### Section B evidence
- Base `67684b33` (`#2208` merged): live RED reproductions confirmed on unmodified `main` for all three helpers (`scripts/flow-ci-status.sh:251-266`, `scripts/flow-pr-watch.sh:214-229`, `scripts/gh-pr-merge.sh:1359-1374`) from a scratch consumer git repo containing `lib/__init__.py`, `lib/cicd/__init__.py`, and decoy `lib/cicd/flow.py`.
- Commits touching the three scripts since issue filing: none. Merged PRs since filing: none. Duplicate/superseding issues: none. Host sibling worktrees touching the three scripts: none.
- Repo-wide grep confirmed zero legitimate callers or tests set `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, or `PYTHONHOME` for these three helpers.

### Section C - the approved plan
1. `scripts/flow-ci-status.sh` - isolate both `lib.cicd.flow` Python hops (`python3 -I -` and `os.execv(..., "-I", "-c", ...)`), guard empty/relative `CLAUDE_PLUGIN_ROOT`, and resolve `.venv` prefix comparison.
2. `scripts/flow-pr-watch.sh` - isolate both `lib.cicd.flow` Python hops (`python3 -I -` and `os.execv(..., "-I", "-c", ...)`), guard empty/relative `CLAUDE_PLUGIN_ROOT`, and resolve `.venv` prefix comparison.
3. `scripts/gh-pr-merge.sh` - isolate both `lib.cicd.flow.host_preflight_main` Python hops (`python3 -I -` and `os.execv(..., "-I", "-c", ...)`), guard empty/relative `CLAUDE_PLUGIN_ROOT`, and resolve `.venv` prefix comparison.
4. `tests/test_flow_scripts_import_isolation.py` - RED-first consumer `lib/` shadowing reproductions for all three helpers (both hops, empty/relative `CLAUDE_PLUGIN_ROOT`, `.pth`, `sitecustomize.py`, hostile `PYTHON*` env vars), positive real-CPP-entry tests including end-to-end stubbed `gh-pr-merge.sh` with `GH_PR_MERGE_HOST_PREFLIGHT` unset, no-`-P` interpreter compatibility test, Codex mirror check, and repo-wide `scripts/` Python-`lib.` isolation scan (accepting `-I`, `-P` + pinned `PYTHONPATH`, or `cd "$root"`, failing if any `KNOWN_OUT_OF_LANE_EXEMPTIONS` entry is already fixed, with explicit coverage bounds).
5. `docs/scripts/flow-ci-status.md` - document the `-I` isolated dispatch contract for `lib.cicd.flow.status_entry`.
6. `docs/scripts/flow-pr-watch.md` - document the `-I` isolated dispatch contract for `lib.cicd.flow.watch_entry`.
7. `docs/scripts/gh-pr-merge.md` - document the `-I` isolated dispatch contract for `lib.cicd.flow.host_preflight_main`.
8. `controls/antigravity-skill-build/codex-baseline.json` - branch-local for review; cleanly re-derived in a fresh `umask 022` clone at queue turn only.

Scope: 8 tracked files (~25 lines across the 3 shell helpers, ~400 lines in `tests/test_flow_scripts_import_isolation.py`, brief doc notes, re-derived baseline). No version bump, no CHANGELOG release header.
Risks: Existing test stubs for `python3` could assume `argv[1] == "-"`; verified by running all existing helper suites unchanged. `scripts/gh-pr-merge.sh` is the wave merge path; verified end-to-end with stubbed `gh` and `GH_PR_MERGE_HOST_PREFLIGHT` unset plus `shellcheck` on `proxVMpretest50`.

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test - main checkout and linked worktree (plus standalone clone and disposable consumer git repos) |
| Harness | will test - claude install and codex install (`make codex-skills-check`, `controls/antigravity-skill-build`) |
| Driver | not applicable - no driver semantics changed |
| Coordination | will test - without kyle and with kyle (existing `tests/test_gh_pr_merge_coordination.py` unchanged) |
| CI provider | will test - Woodpecker, GitHub Actions, and none recorded (stubbed provider tests plus Woodpecker PR pipeline) |
| Project state | will test - a repository that has adopted a feature's file or record (`.claude/cicd.yml`) and one that has not (disposable consumer repos with decoy `lib/`) |
| Toolchain version | will test - the host or container's installed versions (host Python 3.11 + stub `python3` refusing `-P`) and ci's pinned uv and python (Woodpecker PR pipeline) |
| Clone shape | will test - a full clone with all refs, depth-1, and depth-1 with filter=tree:0 (`ci-shape` lanes) |
| Run location | will test - invoked from the cpp root and from another directory (consumer repo CWD) |
| Gate target | will test - cpp itself and a consumer with its own interpreter and path (consumer repo with hostile `lib/`, `.pth`, `sitecustomize.py`, and `PYTHON*` env vars) |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | will test - non-root local (`make ci-shape-check`) and real uid 0 pinned image (demonstrated by the PR pipeline, recorded in the PR body per rev 53) |
| Source permissions | will test - ordinary umask, umask 000, and umask 0002 (fresh `umask 022` baseline derivation, ambient `umask 0002` tests, CI `umask 000`) |
| Home and temporary paths | will test - ordinary HOME, private HOME, direct TMPDIR, and symlink TMPDIR (`tmp_path` consumer dirs and isolated `PYTHONUSERBASE`) |
| Tool discovery | will test - host PATH and minimal runtime PATH with staged Git and Make (`PATH` with stub `gh` and stub no-`-P` `python3`) |
| CI environment | will test - CI unset and CI=true |

### Readers
- Reader: `scripts/flow-ci-status.sh`, `scripts/flow-pr-watch.sh`, `scripts/gh-pr-merge.sh` (and generated mirrors under `codex/skills/{flow-auto,flow-merge,flow-wave}/scripts/`)
- Reader: `lib/cicd/flow.py` (`status_entry`, `watch_entry`, `host_preflight_main`)
- Reader: `tests/test_flow_ci_status.py`, `tests/test_flow_pr_watch.py`, `tests/test_gh_pr_merge.py`, `tests/test_gh_pr_merge_coordination.py`, `tests/test_flow_recorded_providers.py`, `tests/test_merge_tail_refusals.py`, `tests/test_flow_scripts_import_isolation.py`
- Reader: `scripts/codex-skill-sync.py`, `scripts/flow-helpers-install.sh`, `controls/antigravity-skill-build`, `controls/gh-pr-merge-coordination`
