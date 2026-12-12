# Host-update test cost (issue #2039)

**Measured 2026-12-12** at base `ad49ab09` and candidate `60f0ccd9`, on one
Linux host shared with other workloads. This records where the four slowest
test modules spend their time, what the change does about it, and what it does
not fix.

## Where the time went (base)

A first profile (`-n 4 -p no:randomly --durations=0`, umask 022) of
`test_host_update_adapters.py`, `test_host_update_command.py`,
`test_install_drift.py` and `test_antigravity_codex_parity.py` showed that
**fixture setup was about 17% of host-update time**. The test bodies
dominated. The issue's premise, repeated source-tree setup, was only part of
the cost.

Inside a test body, the cost is `cpp-host-update.py refresh`. A host-update
test runs it two or three times. A single refresh, profiled on the real
outer-to-pinned-inner path (a `sitecustomize` hook that starts cProfile only
in the process carrying `--pinned`, no code edits):

| inner refresh component | time |
|---|---|
| `store.publish`, through `scope.write` (419 writes) | 52.5 s of 55.5 s |
| of which `os.fsync` (999 calls) | 33.4 s |
| of which `os.rename` (499 calls) | 9.4 s |
| Codex build (`codex-skill-sync.py --write`) | 1.5 s |
| all subprocesses together | 2.4 s |

The fsyncs are production durability working as designed
(`lib/host_update/scope.py`: file and parent directory per write and rename).
Their cost depends on how busy the disk is: the same refresh took about 6 s
on a quiet disk and 55 s while other test suites were writing to it.

The fix keeps production code unchanged and moves only the tests' SCRATCH
install target. The same `refresh` with HOME on tmpfs, against HOME on the
loaded disk, gave identical actions and identical installed bytes (about 9 MB
per HOME):

| selection | HOME on disk | HOME on tmpfs |
|---|---|---|
| `--select codex` | 63.4 s | 10.3 s |
| `--select codex --select claude-topics` | 68.8 s | 8.3 s |

Measurement traps found on the way, recorded so nobody repeats them:

- **`strace -f`.** It inflated `git status` about 10x (0.24 s to 2.57 s),
  so its timings for syscall-heavy steps are wrong. `strace --seccomp-bpf`
  added almost nothing (0.32 s).
- **A periodic `du` sampler undercounts the peak.** The first base run's
  retained basetemp (6.2 GB) exceeded its sampled peak (4.19 GB). Report
  retained size as a lower bound.
- **Invoking the pinned inner entry directly does not take the real path.**
  It returned `PARTIAL` in 0.18 s.

## What changed

- **`install_home` fixture** (`tests/conftest.py`, logic in
  `tests/install_home.py`).
  - A host-update test's private HOME goes on `/dev/shm` only when that path
    exists, is mounted as tmpfs, and has at least 2 GiB free. Otherwise it
    uses the on-disk `tmp_path`, and the fixture prints which and why.
  - Everything the fixture created on tmpfs is removed at teardown, and the
    removal is asserted.
  - 27 HOME sites in `test_host_update_{adapters,command,integration}.py` use
    it. Two sites deliberately stay on disk: a symlink-escape refusal test
    whose HOME must sit beside an `outside` directory, and an adapter-only
    line.
  - Source clones, templates and the pytest basetemp stay on disk.
- **`gc.auto=0`** on the session `source_template` and on each per-test
  clone. The #1958 regression test still forces a repack through
  `GIT_CONFIG_*`, which outranks repo-local config, and passes. The saving
  was NOT measurable within run-to-run noise (below). It is kept because it
  is harmless: a disposable test repository with GC off only keeps loose
  objects until its temp directory is deleted. It follows the
  `lib/disposable_git.py` convention, and the one test about GC forces GC
  explicitly.
- **`readonly_source`.** The session template itself, for the ten managed-fences
  refusal cases, which never mutate their source and refuse before any file
  mode matters. `test_real_adapters_and_claude_checker` was first shared too,
  then returned to its private clone after review. `run_host` reads that
  source's modes directly, and a clone's modes follow the process umask where
  the template's are fixed at 0644/0755, so sharing could change the
  adapter's verdict under umask 000.
  - After each consumer, `tests/shared_tree_integrity.py` checks every
    path's membership, type, mode, symlink target and content against the
    session baseline, and fails that consumer by path on drift.
  - `chmod` is not relied on, because CI runs as uid 0.
- **Parity.** One shared read-only canonical copy (verified the same way)
  for the two-generator test only. The mutating copies and the held-old seam
  (`test_bundled_input_variation_rejects_held_old_input`) keep calling
  `canonical_source` themselves, because sharing them would blind that red
  case.

Out of scope by the approver's ruling:

- Batching the production fsyncs. That is a durability-design change and
  needs its own issue with a crash-consistency argument.
- `pinned_source`'s index refresh. It went to the Nit Store, with its own
  measurement.

## Matched before/after

Both runs on the same host, back to back, under umask 022, each with an owned
`--basetemp`, a 1 s sampler and a 30 GiB free-disk abort. Load was NOT
matched (the base runs started busier), so the ratios below are not clean.
The roughly 1.5-2x load gap cannot by itself produce the 5-10x call-time drop.

**The four modules at `-n 4`** (173 nodes on both sides, identical node
IDs):

| | load at start | result | pytest time | basetemp peak | tmpfs peak |
|---|---|---|---|---|---|
| base | 24.8 | 3 failed (each a 120 s timeout), 170 passed | 423.3 s | at least 4.19 GB | 0 |
| candidate | 11.7 | 173 passed | 166.5 s | 3.71 GB | 27.2 MB, 0 left |

| module | setup s, base -> candidate | call s, base -> candidate |
|---|---|---|
| host_update_command | 137.2 -> 144.8 | 880.3 -> 270.7 |
| host_update_adapters | 70.9 -> 78.8 | 301.3 -> 50.1 |
| antigravity_codex_parity | 0.0 -> 2.6 (shared copy built in setup) | 72.9 -> 59.7 |
| install_drift | 18.4 -> 12.3 | 8.9 -> 8.3 |

**The six slowest tests, call time in seconds:**

| test | serial base -> candidate | `-n 4` base -> candidate |
|---|---|---|
| `maintained_codex_refresh_without_codex_cli_or_yaml[False]` | 115.9 -> 10.8 | 116.7 -> 16.8 |
| `maintained_codex_refresh_without_codex_cli_or_yaml[True]` | 103.0 -> 14.2 | 118.0 -> 18.5 |
| `real_historical_installer_population[real-v13-install]` | 78.1 -> 24.7 | 85.5 -> 32.0 |
| `real_historical_installer_population[real-pre-e32-install]` | 62.7 -> 22.0 | 102.3 -> 32.6 |
| `plain_runtime_production_without_yaml[mixed-unavailable]` | 62.0 -> 9.5 | 91.4 -> 12.3 |
| `qualified_adoption_retains_backup_and_other_adapters_progress` | 54.9 -> 10.8 | 102.7 -> 10.3 |

Serial base: 2 failed (timeouts), 4 passed, 514.4 s, load 15.5. Serial
candidate: 6 passed, 133.6 s, load 10.8, tmpfs peak 17.3 MB, 0 left.

## Not measured (unverified)

- **The eight-worker (CI budget) comparison.** Only `-n 4` and serial were
  run on this host. CI keeps the disk path by design (its `/dev/shm` is under
  the floor), so CI timing is expected unchanged, unmeasured. The fallback
  lane still runs the integrity scans and the changed Git setup.
- **Per-worker counts.** Clone and copy counts, files and bytes copied, and
  teardown totals were not recorded. The session-scoped shared trees are
  per WORKER, so when the two parity nodes that share the canonical copy land
  on different workers, each worker still builds one copy and runs its own
  integrity scan. That saving is at most one copy per worker.
- **The aggregate timings** mix different starting loads and different
  timeout outcomes. The single-refresh disk-versus-tmpfs comparison above is
  the cleaner evidence for the mechanism.

## What this does not fix

The 120 s kills seen this week are contention. This change removes the
disk-fsync share of these tests, the largest measured part. Anything else
that slows under host load still can, and other modules' timeouts are
untouched. CI's 64 MB `/dev/shm` is under the 2 GiB floor, so CI keeps the
`tmp_path` route by design. Its timing is expected unchanged, unmeasured.

## Instruments and their red cases

`tests/test_install_home_and_shared_source.py`:

- **The guard.** On synthetic mount tables, both verdicts:
  - the accepting branch;
  - every refusal: missing root, not a mount point, a mount that is not
    tmpfs, a read-only tmpfs, tmpfs under the floor (CI's case), an
    unreadable mount table, and a free-space query that fails after the
    mount check.

  The accepting lane on a REAL mount has no committed check. An earlier
  real-host witness test was REMOVED after review: it wrote to a predictable
  `/dev/shm` path and amounted to a second mount oracle. The evidence for
  that lane is the one-off measurement above: a tmpfs peak of 27.2 MB with 0
  entries left.
- **The fixture.** Teardown removes a tree a test left at mode 0555. The
  leftover assertion fires when removal is disabled. The fallback yields
  `tmp_path / "home"`.
- **Integrity.** One planted mutation per dimension (add, remove, type, mode,
  symlink target, content), each named by path. An untouched tree reads
  clean, and a private writable derivative leaves the shared tree intact.
- **`readonly_source` itself.** It fails a consumer that writes to the
  shared tree, and passes one that only reads.

Existing red cases in the touched modules (34 tests that assert a planted
defect is refused or detected) pass on the candidate, which is their red
firing. No test that asserts fsync, durability or crash behaviour uses
`install_home`: the 13 such files are unchanged.

## The install-fidelity control (issue #2052, option 2)

`controls/antigravity-skill-install-fidelity/run-case.py` runs
`scripts/cpp-host-update.py` outside pytest, so #2039's fixture never reached
it. Every one of its nine cases installs into a scratch HOME before running
the gate. Its good-refresh case timed out at 120 s on a busy CI disk.

The control now takes HOME from the same guard through a shared helper,
`scratch_home` in `tests/install_home.py`, at its own floor of 32 MiB.

- **Floor.** Peak control HOME measured 9.33 MB (sampled every 0.5 s, so a
  lower bound), which lets CI's 64 MB `/dev/shm` qualify with margin. Below
  the floor, on a read-only mount, or when no holder can be created, it uses
  disk.
- **No route print.** The case prints nothing about which route it took:
  its stdout and stderr feed the harness's verdict.
- **Unchanged.** The source tree stays on disk, and production code is
  untouched.

**Verdicts are unchanged.** `check-negative-controls.py --control
controls/antigravity-skill-install-fidelity --strict` on base `b3a4c184` and
on the candidate both returned `PASS`, exit 0. All 13 detail lines were
identical, exit codes included: 9 case verdicts and 4 anchor-blindness lines.

**Wall time on this host,** umask 022:

| run | load at start | base | candidate |
|---|---|---|---|
| whole control, scoped strict | 9.4 / 8.7 | 115.1 s | 96.1 s |
| good-refresh, round 1 | 8.4 / 8.9 | 15.3 s | 10.1 s |
| good-refresh, round 2 | 9.5 / 9.3 | 15.7 s | 9.6 s |
| good-refresh, earlier (disk on base, tmpfs-only-HOME prototype) | 15.9-13.9 | 55.4 s, 41.9 s | 15.3 s, 17.4 s |

The saving is fsync latency, so it grows with disk contention: about 1.6x on
a moderately loaded disk, and about 3x when the disk was busier. CI's effect
is an observation from the PR pipeline's negative-controls step, not a
measurement. Whether CI's tmpfs actually qualified there is not recorded,
because the case prints nothing.

**When HOME fills, the case fails loudly.** A committed case plants ENOSPC on
the control HOME's `fsync`, on both the tmpfs and disk routes, for a GOOD and
a BAD case. Each fails with a traceback and the harness observes
UNSIGNALLED: never a changed GOOD or BAD verdict.
