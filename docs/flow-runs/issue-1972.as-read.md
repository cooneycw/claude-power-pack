<!-- flow-run n=1 id=b9cda53acd964613b829a31e5a8e7329 -->
## Run 1 - issue #1972 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1972
- Read at:      2026-12-12T23:59:17Z
- updatedAt:    2026-11-28T00:57:43Z   (context only - moves on comments and labels)
- Body digest:  0e82a97d0e7e10d7ca21ecf374e59f4ff9b3126344262c8ffe3011d0f765ccc0   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2806 of 2806 (cap 16384)

### Body as read
## Outcome

Measure whether switching pytest-xdist to `--dist worksteal` shortens CPP's test runs at the **same** worker budget (4 workers locally, 8 in CI), with every test still accounted for.

## Measured baseline (main `1e92c8c4`, read from existing logs; no new run)

- `make verify` runs `pytest -n` with the worker count from `pytest-workers.sh`: 4 by default, and `PYTEST_WORKERS=8` in CI `validate`. Neither sets `--dist`, so xdist's default `load` mode applies.
- The last three green CI runs, each collecting 14,214 items:

| Pipeline | Commit | Pipeline wall | `validate` wall | pytest (8 workers) |
|---|---|---:|---:|---:|
| 4083 | main `1e92c8c4` | 996 s | 852 s | 727 s |
| 4081 | PR | 1465 s | 1331 s | 1189 s |
| 4080 | main `5ca52214` | 1194 s | 1042 s | 896 s |

- The final 3% of the CI pytest progress took 386, 597 and 536 s. That is a long tail, and a reason to profile worker queues and idle time. It does **not** yet prove poor scheduling.
- 21 of the 25 slowest tests are host-update cases, at 10–27 s each.
- These runs differ in commit, event and load, so they are not an A/B comparison.

**Expected gain (a model, not a measurement):** 0–100 s off a pipeline, if worksteal removes roughly a quarter of the tail. It could be zero.

## Measurement plan

1. Profile per-worker idle and queue time from an existing or scheduled run.
2. Compare `load` against `worksteal` with everything else held fixed: commit, UID, tools, clone shape, host load and worker count.
3. Do not switch to `loadfile`/`loadscope` without evidence. Those modes can reduce fixture duplication, but they can also strand one large file on a single worker.

## Negative control (required)

A parallel run can silently examine fewer tests and still look green. Every arm must pass an exact **node and outcome accounting** check against a reference collection. A passed-count floor is not enough: the skip count already differs between green runs (123 against 126). The control must refuse each of these cases:
- one known node omitted;
- one node's outcome changed;
- a killed worker;
- an empty success.

## Hazards

- These are deliberate and must be preserved:
  - the cross-process flock in `tests/test_negative_controls.py`;
  - controller-only generated-skill builds;
  - supervise-daemon ownership and reaping;
  - private mutable fixtures.
- Unix socket paths are limited to 108 characters, and xdist worker suffixes use up headroom.
- Keep the umask, symlinked-TMPDIR and permission lanes, and keep skip reasons explicit.
- A different PATH or UID changes which tests execute even when the collected count matches.

## Constraints

- Benchmark arms count toward the fleet's limit of 3 concurrent full suites and follow the host-load admission rule.
- Queued behind #1970 and #1877.

Refs #1970


<!-- end of body -->
