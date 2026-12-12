<!-- flow-run n=1 id=f984ce0c16364d509ceff65a81119020 -->
## Run 1 - issue #2039 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2039
- Read at:      2026-12-12T03:57:10Z
- updatedAt:    2026-12-12T03:29:20Z   (context only - moves on comments and labels)
- Body digest:  85921ffbc591eaf4e30c4fec6ec275009070c74c6f110babc2d1e68f2bcbe934   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5538 of 5538 (cap 16384)

### Body as read
Tier: 2

## Outcome

Reduce repeated source-tree and bundle preparation and peak temporary-directory growth in the named host-update, install-drift, and generator-parity tests at a fixed execution budget, while preserving each test's observable behavior and failure discrimination.

## Baseline context (at `a4ac1e18`, `v15.1.0`)

- Historical CI duration logs recorded in `#1972` identify host-update cases as **21 of the 25 slowest tests** (`10–27 s` each), and `#2030` measured **~23.4 GB** of retained `TMPDIR` data from a single clean `make -j1 verify`. In `tests/test_host_update_adapters.py` (`:29–74`, also imported by `tests/test_host_update_command.py`), `source_template` prepares one session-scoped repository, and the function-scoped `source` fixture creates a full `git clone -q --no-hardlinks` copy per test even when the test treats `source` as read-only.
- Separately, `tests/test_install_drift.py` (`:171`) duplicates Pi source-tree copies across drift-reader cases, and `canonical_source(destination)` in `tests/test_antigravity_codex_parity.py` (`:39`) copies `4,923` tracked working-tree paths and normalizes file modes per call (note: `#1967` already resolved the `CI=true` rich-assertion diff bottleneck there, so remaining copy savings at `a4ac1e18` require fresh measurement).
- By contrast, `tests/conftest.py` (`:180`, `_build_codex_skills`) already builds the common 80-skill `codex/skills/` tree once in the `pytest` controller; rebuilding it per worker would multiply setup rather than reduce it.

## Constraints

- Reuse only inputs or outputs outside the behavior under test. Preserve source semantics for each case — including tracked working-tree bytes versus pinned Git revisions, exact file population, file modes, and symlink handling — and keep independent generator invocations and parsers, determinism double-builds, clean output destinations, real CLI/writer/reader calls (such as `install-drift.sh` invoking the real Pi CLI), historical pins, and private `HOME`/install/lock state wherever the case exercises them. Rationale: replaying cached output or collapsing two independent builds would compare an artifact against itself or hide source drift.
- Any writable derivative must have independent backing for bytes, permissions, and mutable Git state (no hardlinks or writable symlink aliases into a shared tree). Verify shared-tree integrity against an independent baseline covering path membership, file type, mode, symlink target, and regular-file content, and fail the `pytest` run on drift. Do not rely on `chmod` write-bit stripping alone, and preserve `tests/conftest.py`'s existing host-install guard and controller/nested-`pytest` safeguards. Rationale: byte-only digests miss mode/symlink tampering, `chmod` does not block writes in the `uid=0` root `ci-shape` image lane, and stripping source write bits can alter output modes when a generator preserves source permissions.
- Where a disposable Git repository is materialized, preserve `lib/disposable_git.py`'s isolated command environment (`gc.auto=0`, `gc.autoDetach=false`, local identity, hooks/signing disabled; Refs `#2007`/`#2008`) and forced-GC witnesses, and preserve `#2003`'s same-checkout `uv` lock boundary (do not introduce concurrent uncoordinated `uv` runs against a shared project or `.venv`). Rationale: disposable repositories in `ci-shape`-enrolled modules run across `depth-1` and `tree:0`-filtered clones, `umask 000`/`022`, symlinked `TMPDIR`, `uid=0`, and minimal `PATH`.

## Acceptance

- Name each migrated test consumer and the duplicated setup it previously performed.
- Commit a negative case that successfully writes to an owned shared tree (exercising the `uid=0`/root-writable path and each claimed integrity dimension: path membership, type, mode, symlink target, and content), asserts the mutation landed, and proves the fixture's integrity check fails `pytest` with a path-specific diagnostic, while the unmodified shared tree passes and a private writable derivative leaves it intact.
- Compare baseline and candidate node IDs, terminal outcomes, and named skip reasons within each applicable lane (accounting explicitly for added integrity nodes). Pass `make verify`, CI-strict `scripts/check-negative-controls.py --strict` across all `162` registered controls, and `make mutation-probe` separately; obtain local and pinned-image (`uid=0`) `ci-shape` receipts for any affected `ci-shape`-enrolled tests and run affected historical-installer cases in a full-history lane (reporting any unavailable lane as unverified).
- Record matched before/after build/clone counts, copied files and bytes, peak temporary storage, and wall time (including fixture construction, integrity checking, and cleanup) at fixed worker budget, scheduler (`load`, isolated from `#1972`), checkout shape, UID, and toolchain for both default local (`4`) and CI (`8`) worker budgets.

## Proposed approach

Profile setup/call/teardown and temporary-byte creation across `test_host_update_adapters.py`, `test_host_update_command.py`, `test_install_drift.py`, and `test_antigravity_codex_parity.py` first. Pilot a read-only shared `source_template` reader path for host-update tests that never mutate `source` (keeping private clones or lightweight overlay derivatives for tests that commit, re-tag, or mutate repository state), share immutable canonical input snapshots for read-only Pi drift / AGY parity inputs where source semantics match, and clean large per-test derivative trees deterministically on teardown.


<!-- end of body -->
