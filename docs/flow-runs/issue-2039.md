# Flow run record - issue #2039

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=f984ce0c16364d509ceff65a81119020 -->
## Run 1

- Run-id:            f984ce0c16364d509ceff65a81119020
- Run-start:         ad49ab09eefe147d5c71a6e044f8b1894b25090e
- Issue:             #2039
- Base SHA:          ad49ab09
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          cicd wave orchestrator (kyle-cli-helper_v3, owner-delegated, authority-model orchestrator-only), GATE GO-WITH-CONDITIONS rev 13 and re-scope rev 14, 2026-12-12
- Recorded at:       2026-12-12T04:22:50Z

### Section B evidence
Commits on origin/main since 2026-12-11T12:01:14Z touching the four modules, tests/conftest.py or lib/disposable_git.py: none. Merged PRs since filing: #2044 (AGY probe gate), #2046 (qwen docs), unrelated. Related: #1972 (CI duration logs), #2030 (tmpdir retention), #1967 (parity diff, resolved), #2048 (basetemp disk fill). Reframing evidence, measured at ad49ab09: fixture setup is about 17% of host-update time; one host-update test took 19.2 s call alone against 104.7 s under -n 4 on a loaded host; inside a refresh about 1000 fsyncs (lib/host_update/scope.py:183-205) dominate, and the same refresh with HOME on tmpfs took 8-10 s against 63-69 s on the loaded disk, with identical actions and installed bytes.

### Section C - the approved plan
1. `tests/conftest.py` - a size-guarded `install_home` fixture: a private directory under /dev/shm only when it exists, is a tmpfs, and has at least 2 GiB free; otherwise the on-disk tmp_path; it prints which, removes everything it created on teardown and asserts nothing is left. Source clones, templates and the pytest basetemp stay on disk.
2. `tests/test_host_update_adapters.py` - per-test HOME from `install_home`; `gc.auto=0` before the template's initial commit; the never-mutating consumer `test_real_adapters_and_claude_checker` reads a shared read-only source with the integrity check.
3. `tests/test_host_update_command.py` - per-test HOME from `install_home`; the never-installing managed-fences cases read the shared read-only source with the integrity check.
4. `tests/test_host_update_integration.py` - per-test HOME from `install_home` where the host-update writes land.
5. `tests/test_antigravity_codex_parity.py` - a session-scoped read-only `canonical_source` snapshot for the read-only uses; copy-on-demand for the mutated old_source and the held-old seam, whose red case keeps failing.
6. `tests/shared_tree_integrity.py` - new: a baseline of path membership, file type, mode, symlink target and regular-file content, verified with a path-specific diagnostic.
7. `tests/test_install_home_and_shared_source.py` - new committed cases: the tmpfs path; the fallback (no tmpfs, not a tmpfs, too small) uses disk and still passes; teardown leaves nothing; a planted mutation of the shared tree in each integrity dimension fails the check by path; the unmodified tree passes; a private derivative leaves it intact.
8. `docs/measurements/host-update-test-cost-2039.md` - new: measured costs, before and after per-test call times for the slowest tests serial and -n 4, module totals, peak tmpfs bytes, and the plain statement that contention-driven timeouts are not fixed here.

Scope: 8 files (3 new). Out of scope by ruling: batching fsyncs in lib/host_update/scope.py (production durability; recorded for the owner); the pinned_source index refresh (Nit Store).
Risks: a tmpfs HOME hides a behaviour that depends on the filesystem (mitigated: tests asserting durability or fsync stay on disk unchanged; none in the touched modules); a shared tree mutated by a later test (mitigated: integrity check with its red case); /dev/shm is RAM shared with prod services (mitigated: 2 GiB floor, about 9 MB per HOME, cleanup asserted).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (targeted runs and the measurement matrix); main checkout not tested |
| Harness | not applicable - test-only change; no command or skill mirror is touched |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no coordination path is read |
| CI provider | will test - Woodpecker PR pipeline, where /dev/shm is small and the guard must route to disk |
| Project state | not applicable - no adopted file or record is read |
| Toolchain version | not covered - host uv/Python locally and CI's pinned image only through the PR pipeline |
| Clone shape | not covered - full-history lane for the historical-installer cases only if the orchestrator grants it |
| Run location | not applicable - tests resolve ROOT from their own file |
| Gate target | not applicable - CPP itself only |
| Wave role state | not applicable - no wave registry is read |
| CI shape identity | will test - ci-shape receipt for the enrolled host-update modules on the orchestrator's GO |
| Source permissions | will test - umask 022 runs; the integrity check covers mode |
| Home and temporary paths | will test - the tmpfs path and the disk fallback each have a committed case |
| Tool discovery | not applicable - no new external tool is discovered |
| CI environment | will test - CI=true only through the pipeline |
| Reader: make test / Woodpecker validate (pytest verdicts) | will test - the changed fixtures run against the real installer, not a stand-in |
