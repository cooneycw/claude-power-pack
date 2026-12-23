# Flow run record - issue #2052

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=857b746226764fd78d69ee62d7c5248d -->
## Run 1

- Run-id:            857b746226764fd78d69ee62d7c5248d
- Run-start:         b3a4c184eba5d5f140783a13616c1008744bf5f2
- Issue:             #2052
- Base SHA:          b3a4c184
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cicd wave orchestrator (kyle-cli-helper_v3, owner-delegated, authority-model orchestrator-only), GATE #2052 option 2 APPROVED as plan (C), mailbox rev 16, 2026-12-12
- Recorded at:       2026-12-12T10:03:38Z

### Section B evidence
Scoped to option 2 of the issue by the master's K1329 step 4. The control controls/antigravity-skill-install-fidelity is untouched since filing (2026-12-12T06:00:43Z); #2039 (PR #2054, b3a4c184) changed only the pytest fixture, which this control never uses. Measured on this host: the control's peak HOME is 9.33 MB (a sampled lower bound); good-refresh took 55.4 s and 41.9 s with HOME on disk and 15.3 s and 17.4 s in a throwaway prototype with only HOME on /dev/shm, both exit 0.

### Section C - the approved plan
1. `tests/install_home.py` - a shared `scratch_home(base, floor, prefix)` helper: the #2039 guard (`tmpfs_root`, read-only refusal unchanged) at a caller-chosen floor, holder creation with the OSError fallback, removal, and the leftover assertion.
2. `tests/conftest.py` - the `install_home` fixture delegates to `scratch_home` at its unchanged 2 GiB floor; behaviour and existing tests unchanged.
3. `controls/antigravity-skill-install-fidelity/run-case.py` - HOME from `scratch_home` at a 32 MiB floor; the source stays on disk; nothing is printed about the route, since the case's streams feed the verdict.
4. `tests/test_install_home_and_shared_source.py` - committed cases: `scratch_home` tmpfs route at a custom floor, fallback below the floor, holder-creation failure, cleanup, and a simulated ENOSPC on the control's HOME that must make the case fail loudly (an unresolved verdict), never a changed GOOD or BAD.
5. `docs/measurements/host-update-test-cost-2039.md` - a #2052 section: good-refresh and the scoped control run, before and after, and the CI step-duration observation.

Scope: 5 files, none new.
Risks: CI's 64 MB /dev/shm is shared within a step container (the 32 MiB floor falls back to disk); a filling tmpfs mid-case (covered by the loud-failure case); verdict drift (scoped strict comparison of verdicts and anchor lines, base against candidate).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (targeted runs, scoped strict comparison, finish gate) |
| Harness | not applicable - no command or skill mirror is touched |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no coordination path is read |
| CI provider | will test - Woodpecker PR pipeline; the negative-controls step duration against recent main is recorded as an observation |
| Project state | not applicable - no adopted file or record is read |
| Toolchain version | not covered - host uv/Python locally, CI's pinned image only through the pipeline |
| Clone shape | not applicable - the control archives HEAD into its own owned history |
| Run location | not applicable - run-case resolves ROOT from its own path |
| Gate target | not applicable - CPP itself only |
| Wave role state | not applicable - no wave registry is read |
| CI shape identity | not covered - no ci-shape receipt is planned |
| Source permissions | will test - umask 022 runs |
| Home and temporary paths | will test - the tmpfs route and the fallback each have a committed case; the control runs on both on this host and in CI |
| Tool discovery | not applicable - no new external tool |
| CI environment | will test - CI=true only through the pipeline |
| Reader: check-negative-controls.py (the control's case verdicts and anchor lines) | will test - scoped strict comparison base against candidate, on the real control, not a stand-in |

<!-- flow-run n=2 id=a910a89485db4a4ebb9ecd27f7e3ca53 -->
## Run 2

- Run-id:            a910a89485db4a4ebb9ecd27f7e3ca53
- Run-start:         545c074c83adfdd417b835bc8f5c5b2eebaba5f8
- Issue:             #2052
- Base SHA:          545c074c
- Necessity verdict: Partially addressed
- Approval:          granted
- Approver:          claude-complete wave orchestrator (authority-model orchestrator-only), GATE: GO-WITH-CONDITIONS #2052, mailbox rev 44, 2026-12-23
- Recorded at:       2026-12-23T11:01:30Z

### Section B evidence
Inspected post-filing history since 2026-12-12T06:00:43Z: commits b3a4c184 (PR #2054), f34a7b02 (PR #2059), da6a0ccb (PR #2070), 2b35acb8 (PR #2076), 722a77cd (PR #2099), a49b8515 (PR #2104), 5d2182fc (PR #2119), eb3809ea (PR #2147), f1276670 (PR #2179), 52253f21 (PR #2182), ffef4a6f (PR #2186), c76d91ec (PR #2177), f507fa78 (PR #2201); merged PRs #2054, #2059, #2093, #2119, #2178, #2179, #2182, #2186 (72 total since filing); related issues #2039, #2108, #2165, #1981, #1996, #2173 (closed) and #2043, #1972, #2155 (open); sibling worktrees on this host (only #2188 unpushed commit 680bd059 touching lib/host_update/probe_native.py, disjoint). Options 1 (4.0 GiB /dev/shm on both CPP-pool CI agents), 2 (PR #2059 f34a7b02), and 5 (CI VM moved off shared NVMe) already shipped; Option 4 (production fsync batching) and migrating post-#2059 disk-bound HOMEs in tests/test_host_update_env_isolation.py remain. Verified lib/host_update/*.py and scripts/cpp-host-update.py are NOT BUNDLED (zero Codex mirrors, zero codex-baseline.json references).

### Section C - the approved plan
1. `lib/host_update/scope.py` - add advisory-only Linux _kick_writeback(fd) via explicit ctypes sync_file_range(c_int, c_int64, c_int64, c_uint) -> c_int (swallowing load/call failures), confined Scope.stage_write() strictly inside policy.work_root using O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW + fchmod + advisory kick, Scope.sync_tree(root) walking via O_NOFOLLOW/dir_fd to os.fsync every staged file and staged directory once, and Scope.deferred_dir_sync() preserving the 2-arg Scope.rename(self, source, target) signature while flushing deduplicated rename parent directories once at exit.
2. `lib/host_update/store.py` - in publish(), stage package members via scope.stage_write() followed by scope.sync_tree(transaction / "staged") before package renames, and wrap the package rename loop in scope.deferred_dir_sync(); keep scope.write(pending), scope.write(ledger_path), and scope.unlink(pending) unchanged.
3. `lib/host_update/links.py` - flush each modified kind directory once via os.fsync(fd) after its symlink/unlink loop (and in finally on error) instead of once per link entry, still before manifest recheck and inspect_links().
4. `tests/test_host_update_env_isolation.py` - allocate scratch HOMEs (home_cli, home_maint, home_sse_cli) via tests/install_home.py::scratch_home while keeping the nested permissions test on its own uid=65534-traversable directory.
5. `tests/test_host_update_transactions.py` - add red-first durability ordering test (every staged file and staged dir fsync'd before first rename; rename parents fsync'd before ledger write and pending.json unlink; reordering mutation fails red), mid-publish fsync fault-injection test (leaves pending.json, writes no ledger, live tree untouched, subsequent refresh refuses while pending remains and recovers after clearing pending.json), parametrized kick on/off correctness tests, and confinement negative tests (stage_write outside work_root, O_EXCL collision, O_NOFOLLOW symlink, sync_tree symlink refusal).
6. `tests/test_host_update_links.py` - add unit and negative test verifying ClaudeLinks flushes each modified kind directory once per refresh and fails loudly when os.fsync raises.
7. `docs/measurements/host-update-test-cost-2039.md` - append a #2052 Option 4 section with matched slotted before/after timings on disk and tmpfs for real refreshes, the antigravity install-fidelity control, and test_host_update_env_isolation.

Scope: 7 implementation/test/measurement files (+ flow-run record and counter-model receipt), ~280 lines.
Risks: sync_file_range platform portability (advisory-only with explicit ctypes argtypes/restype and unconditional os.fsync fallback); durability-barrier ordering regression (pinned by red-first ordering and mutation tests); existing Scope monkeypatch and ENOSPC test compatibility (2-arg Scope.rename, Scope.write for pending/ledger, and unconditional os.fsync preserved).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (targeted tests, controls, and slotted flow-finish-gate) |
| Harness | not applicable - no command or Codex skill mirror is touched (verified NOT BUNDLED for all lib/host_update/*.py) |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no wave/Kyle coordination path is read |
| CI provider | will test - Woodpecker PR pipeline (validate, ci-shape, runner-replay, negative-controls) |
| Project state | not applicable - no adopted repo file or record format changes |
| Toolchain version | not covered - host Python 3.11/.venv locally; CI pinned image via Woodpecker pipeline |
| Clone shape | will test - a full clone with all refs and depth-1 (in test_host_update_env_isolation.py and test_host_update_cli.py); not depth-1 with filter=tree:0 locally (covered by Woodpecker ci-shape) |
| Run location | not applicable - Scope operates on explicit policy paths independent of caller cwd |
| Gate target | not applicable - CPP host-update itself only |
| Wave role state | not applicable - no wave registry path is read |
| CI shape identity | not covered locally (non-root host); Woodpecker ci-shape step covers uid 0 pinned image |
| Source permissions | will test - ordinary umask (umask 022 locally); not umask 000 locally (covered by Woodpecker ci-shape) |
| Home and temporary paths | will test - private HOME (both disk fallback and /dev/shm tmpfs paths in test_install_home_and_shared_source.py, test_host_update_env_isolation.py, and antigravity-skill-install-fidelity control); not ordinary HOME or symlink TMPDIR locally (symlink TMPDIR covered by Woodpecker ci-shape) |
| Tool discovery | not applicable - no new external binary |
| CI environment | will test - CI unset locally and CI=true via Woodpecker pipeline |
| Reader: scripts/cpp-host-update.py and lib/host_update/driver.py (JSON report, exit codes, installed tree fidelity) | will test - host-update pytest suites across adapters, command, integration, transactions, links, permissions, and env isolation |
| Reader: scripts/check-negative-controls.py (controls/antigravity-skill-install-fidelity, controls/qwen-skill-install-fidelity, controls/claude-host-links, controls/cpp-update-host-refresh, controls/host-update-core) | will test - strict verification of all 5 host-update negative controls plus ENOSPC test in test_install_home_and_shared_source.py |
