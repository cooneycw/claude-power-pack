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

<!-- flow-run n=2 id=27552ee2623043da880c26b2b13e7090 -->
## Run 2

- Run-id:            27552ee2623043da880c26b2b13e7090
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue:             #2052
- Base SHA:          da6a0ccb
- Necessity verdict: Partially addressed
- Approval:          granted
- Approver:          cicd orchestrator, GO-WITH-CONDITIONS #2052, outbox-worker-02-codex.md revision 2, 2026-12-12T18:35:27-05:00
- Recorded at:       2026-12-12T23:40:39.460455+00:00

### Section B evidence
 - Partially addressed overall. Option 4 is still needed.
#2054 (b3a4c184, issue #2039) moved pytest scratch installs to tmpfs, and #2059 (f34a7b02, #2052 option 2) did the same for the control. The owner verified the Woodpecker /dev/shm increase and moved the affected VM off the shared drive. #2050 (a8434a69, #1939) changed deferred-surface fences. Post-filing commits since 2026-12-12T06:00:43Z and this host's sibling worktrees show no production change to the fsync path. No duplicate or superseding issue for production batching was found.
Current baseline on da6a0ccb: 1,084 fsync calls to a private ext4 install HOME in a syscall-traced run, and 11.691 s wall time in a separate untraced run. Both used the public refresh CLI, selected Codex and Claude topics, returned 0, and used fresh HOME directories under /tmp with umask 022. This is a cold-install sample. After approval, measure matched pre/post cold installs and populated revision-to-revision refreshes on disk (wall clock untraced, syscall counts separately), report the exact counts, timings and load, and verify identical expected installed bytes and modes. Optional link-count evidence uses a populated Claude link fixture. Candidate results are pending implementation.



### Section C - the approved plan

1. `lib/host_update/scope.py` - keep the per-staged-file fsync after writes and mode changes, collect dirty directory parents including those affected by mkdir, and flush unique in-scope directories with existing descriptor-relative checks. Keep synchronous behavior as the default for unrelated callers.
2. `lib/host_update/store.py` - make the journal file and its directory chain durable before live renames. Flush staged directory metadata before publishing, then flush both sides of live renames and any newly created ancestor entries before removing pending.json. Keep the ledger file and its directory durable and the final work-directory fsync after unlink. Preserve ordering under first install, revision refresh, metadata-only, partial conflict, adoption, and failure. Preserve independent installed-byte verification and retained backups.
3. `lib/host_update/links.py` - flush each changed link directory once per batch under the existing lock, including after partial successful mutations that precede an error. Preserve no-follow and exclusive-create checks. A failed barrier must not report a successful refresh.
4. `tests/test_host_update_transactions.py` - record actual file/directory fsyncs and rename/unlink order on a real fixture. The durability checker must pass on the ordinary sequence and reject a committed mutation that really unlinks the journal before the publication barrier, with the bad precondition asserted. Check failure keeps the journal and re-verify reports unknown. Run the new batching regression red on the pre-fix tree and green on the candidate.
5. `tests/test_host_update_adapter_transactions.py` - retain the production-adapter ledger interruption probe if the Scope call seam changes.
6. `tests/test_host_update_adapters.py` - keep the pinned CLI fixture testing the candidate Scope alongside the candidate store and retain the record-interruption probe if needed.
7. `tests/test_host_update_links.py` - count per-directory flushes and verify partial failure/retry and fsync failure behavior.
8. `docs/HOST_MANAGED_ARTIFACTS.md` - document the ordering and recovery contract.
Scope approximately 8 files and 200-300 lines, besides the flow-generated run record. Risks: missing durability for a newly created parent, clearing the recovery marker early, or dropping the persistence of earlier successful link mutations when a later one fails. The plan deliberately keeps per-file data syncs. Use real file operations plus ordered checks and failure injection. Ordered checks cover the durability contract, with physical power-loss testing outside this plan.

Lanes: Checkout - linked worktree plus ordinary isolated source checkout. Harness - shared updater exercised through Claude topics/links, Codex and existing Antigravity adapter checks. Driver - current flow:auto run, delegated drivers out of scope. Coordination - focused tests without Kyle, Kyle applies only to the merge window. CI provider - targeted local and CPP Woodpecker at finish, other providers out of scope. Project state - first install and previously managed updates, including adoption and record-only. Toolchain version - installed Python and Woodpecker's pinned runtime. Clone shape - full and existing shallow source checks where applicable; filtered history out of scope. Run location - public CLI from checkout plus existing non-checkout invocation. Gate target - CPP only. Wave role state - fresh assignment; registry behavior out of scope. CI shape identity - local non-root, root shape only with orchestrator GO. Source permissions - umask 022 plus existing mode-fidelity checks. Home and temporary paths - private disk HOME and existing symlinked TMPDIR fixture. Tool discovery and CI environment - existing host PATH and Woodpecker CI; minimal-tool shape only with orchestrator GO.
Readers: verify and refresh reread the actual journal and ledger. CLI callers consume the actual result in the pinned CLI integration tests. Operators read any retained recovery path. No output format change proposed.



### Lanes for this change

| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree and isolated source checkout |
| Harness | will test - Claude install and Codex install, plus Antigravity adapters |
| Driver | will test - current flow:auto run; delegated drivers not covered |
| Coordination | will test - focused tests without Kyle; merge through Kyle window |
| CI provider | will test - local and Woodpecker; other providers not covered |
| Project state | will test - a repository that has adopted a feature's file or record / one that has not, including adoption and record-only |
| Toolchain version | will test - CI's pinned uv and Python / the host or container's installed versions |
| Clone shape | will test - a full clone with all refs / depth-1; depth-1 with filter=tree:0 not covered |
| Run location | will test - invoked from the CPP root / from another directory |
| Gate target | will test - CPP itself; a consumer with its own interpreter and PATH not applicable |
| Wave role state | not applicable - registry behavior outside this change |
| CI shape identity | will test - non-root local; root shape conditional on orchestrator GO |
| Source permissions | will test - umask 022 and existing mode checks |
| Home and temporary paths | will test - private disk HOME and existing symlink TMPDIR fixture |
| Tool discovery | will test - host PATH; minimal-tool shape conditional on orchestrator GO |
| CI environment | will test - local and Woodpecker CI |

Approval conditions
- Commit the early journal-unlink negative control and assert its precondition.
- Run the batching regression red on da6a0ccb and green on the candidate.
- Inject directory fsync failure, retain the journal and prove re-verify reports unknown.
- Add a negative control for a missing new-ancestor durability barrier.
- Measure three runs each for disk cold install and populated revision refresh, traced counts and untraced timings, medians and host load, plus byte/mode identity.
- Document the ordering contract and the physical power-loss testing limit.
- Heavy finish gates and Claude review require orchestrator GO. Report scope growth past approximately 400 lines.
