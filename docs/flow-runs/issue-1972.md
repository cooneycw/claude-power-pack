# Flow run record - issue #1972

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=b9cda53acd964613b829a31e5a8e7329 -->
## Run 1

- Run-id:            b9cda53acd964613b829a31e5a8e7329
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue:             #1972
- Base SHA:          da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (cooneycw), in-session reply "approved" to the Step 3 report
- Recorded at:       2026-12-13T00:02:39Z

### Section B evidence
Commits since 2026-11-28T00:57:43Z on worker/differential/CI paths: a4ac1e18, 001e4388, 2e61774d, f1639dbe, dbc197f4 (#1990), 68326f49 (#1989), dbcc728a (#1980), 05e82b39 (#1979); suite-cost commits b3a4c184 (#2054), f34a7b02 (#2059). Merged PRs: #2054, #2059, #1989, #1990, #1980, #1979 - none sets or measures --dist. Duplicate/superseding: none; related #1923, #1959, #2048 (scratch root reused, da6a0ccb). Prerequisites: #1970 closed; #1877 open, unrelated (fleet ordering, not a code dependency).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test: linked worktree (the benchmark and tests run from the issue worktree) |
| Harness | not applicable: no command or skill surface changes |
| Driver | not applicable |
| Coordination | will test: with kyle (each benchmark arm holds a real full-suite lease); not covered: without kyle (the runner refuses to start without kyle-lock) |
| CI provider | not applicable: the benchmark runs on the host, CI unchanged |
| Project state | not applicable |
| Toolchain version | not covered: CI's pinned image (the measurement is local; the 8-worker pair is labelled not-CI-shape) |
| Clone shape | not applicable |
| Run location | will test: invoked from the CPP root (the runner refuses another directory) |
| Gate target | not applicable: CPP's own suite only |
| Wave role state | not applicable |

### Section C - the approved plan
1. `scripts/pytest-parallel-differential.py` - named WORKER-CRASH refusal for xdist "worker 'gwN' crashed" entries, refused even when the reference also failed that node.
2. `tests/test_parallel_differential.py` - regression tests: one node omitted, one outcome changed (incl. skip->pass), killed worker, empty success refused; matched pair accepted.
3. `controls/pytest-parallel-differential/cases/bad-killed-worker/serial.xml` - control case reference side (tally identical, tally-only anchor blind).
4. `controls/pytest-parallel-differential/cases/bad-killed-worker/parallel.xml` - control case crashed-worker side.
5. `scripts/xdist-worker-profile.py` - controller-side pytest plugin (-p) writing per-phase worker/node/start/stop JSONL, plus analyze: per-worker busy/idle/finish and the tail.
6. `tests/test_xdist_worker_profile.py` - unbalanced pytester -n 2 run must show idle > 0 (negative control for zero-idle blindness); analyzer unit tests.
7. `scripts/xdist-dist-benchmark.sh` - ABBA load/worksteal runner at fixed -n, kyle-lock full-suite lease per arm, load admission (1-min load <= nproc/2), gate-tmp scratch root per arm, JUnit + profile + wall per arm, differential of each arm vs arm 1.
8. `docs/measurements/xdist-worksteal-1972.md` - measured results (4-worker ABBA; optional 8-worker pair if host quiet, labelled not-CI-shape), per-arm accounting verdicts, recommendation.
9. `docs/scripts/pytest-parallel-differential.md` - document the WORKER-CRASH refusal.
10. `docs/scripts.md` - index the two new scripts.
11. `docs/scripts/xdist-worker-profile.md` - reference page for the profiler.
12. `docs/scripts/xdist-dist-benchmark.md` - reference page for the runner.

Scope: ~12 files, ~350-450 lines code+tests plus measurement doc; ~1.5-2.5 h of one full-suite lease slot. Out of scope: switching --dist in Makefile/CI (follow-up issue if worksteal wins beyond the A/A noise); loadfile/loadscope.
Risks: host load cannot truly be held fixed (ABBA, admission threshold, recorded load, A/A noise floor); disk 91% full (serial arms, gate-tmp floor and removal); a zero-idle profiler may be blind (item 6 control); new scripts may trip census/registration checks.
