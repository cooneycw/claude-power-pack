<!-- flow-run n=1 id=56ba7dae9f034e19a028e8ba237f7715 -->
## Run 1 - issue #2048 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2048
- Read at:      2026-12-12T17:00:08Z
- updatedAt:    2026-12-12T07:01:23Z   (context only - moves on comments and labels)
- Body digest:  5d3c1f2a4883342ad75eefaa914bdb1b7002029139a811ea1b3348db131e9484   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2274 of 2274 (cap 16384)

### Body as read
## Problem

A finish gate (`make verify` under `flow-finish-gate.sh`) leaves its pytest basetemp behind after it exits. On the measured host each one was 10-12 GB (`/tmp/pytest-of-<user>/pytest-N`, 4 xdist workers). The full-suite lease admits up to three holders, so three concurrent gates plus their retries left about 60 GB of basetemps in about 90 minutes.

On 2026-12-12 at ~01:05Z the host's root filesystem reached 100% (203 MB free). That filesystem also holds a production database. ENOSPC then:
- voided every gate running at the time (late failures in unrelated modules);
- truncated one line of a session transcript that was later needed as counter-model receipt evidence, which blocked a PR until a manual ruling.

Nothing in the gate removes the basetemp on exit, checks free space before starting, or prints the basetemp path. A log with no failures never names it, so attributing a leftover basetemp to its gate needed /proc fd inspection.

## Why it matters

Live data-loss exposure: a shared host's root filesystem can be filled by ordinary concurrent gates, endangering co-located services, and corrupting in-flight evidence files.

## Proposed fix (to be ruled at Step 3)

1. The gate deletes its own basetemp on exit, whatever the verdict (with `chmod -R u+w` first: some test trees are write-protected). Keep it only on an explicit opt-in for debugging.
2. The gate refuses to start under a free-space floor on the basetemp filesystem (configurable; it refuses rather than warns).
3. The gate prints its basetemp path at start and in its verdict lines.
4. A negative control for each: a gate whose basetemp survives exit fails the control; a gate started under the floor refuses; the printed path matches the directory actually used.

## Evidence

- Six leftover basetemps (11.2, ~11, ~10, 12, 12.2 and 7.7 GB), each attributed to a gate by process fd/cwd inspection and its creation time.
- Mitigation in place meanwhile (operator rule, not code): at most two heavy host runs at once, none started under 30 GB free, and each run's owner deletes its basetemp.

Related: #2030 (retention cleanup timeout), #1964 (lease released on cancellation while detached verify work survives).
Found during the 2026-12-12 cicd wave; reported by the #2041 session.


<!-- end of body -->
