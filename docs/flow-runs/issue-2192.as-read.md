<!-- flow-run n=1 id=3f143dbd37bd4e2d918471be6202dc0b -->
## Run 1 - issue #2192 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2192
- Read at:      2026-12-22T14:53:13Z
- updatedAt:    2026-12-22T12:39:32Z   (context only - moves on comments and labels)
- Body digest:  4550255cf22d4f94694ab5b07fb4ac6411dac0d8765958e152d7271133424c15   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1828 of 1828 (cap 16384)

### Body as read
## Problem

The finish gate's scratch-space admission check (`scripts/gate-tmp.sh` `floor`) charges every live gate root `GATE_TMP_DEFAULT_GIB=20` unless the root records its own budget. On 2026-12-22, a CPP `--pre-review` gate in wave `claude-complete` (worker-01, #2175 branch, head before 0e059cc2) used **34.1 GiB** in its gate root `/tmp/cgucD`. That is 1.7x the default the floor charges. Its cleanup alone took about 3 minutes. The suite was 17,422 passed, 1 failed, 38 skipped, at `-n 3`, with 40m08s of pytest wall time.

Consequence: the floor exists to stop concurrent gates exhausting `/tmp`, but it budgets 20 GiB per gate while CPP's own gate needs about 34 GiB. Two concurrent gates on a host with 50 GiB free are admitted (40 GiB charged) and need about 68 GiB. They fail with ENOSPC mid-suite, which reads as unrelated test failures in whatever changed last. The admission answer "ok" is wrong precisely in the case it exists for.

## Questions to settle (unverified, not measured beyond the one run above)

- Is 34 GiB representative, or did one test family dominate? Attribute scratch bytes per test module (a `du` of each `popen-gw*/<test>` dir before cleanup) before choosing a number.
- Should the default budget be derived from a measured run (and re-measured when the suite grows: it is now 17,422 tests, versus the 4,342 the Makefile's #1086 timing comment cites), or should the gate record its actual high-water mark and warn when a run exceeds its declared budget?

## Acceptance

- The default budget charged for a CPP gate is at least its measured peak, or the floor uses each root's observed usage.
- A gate that exceeds its declared budget says so, by name, in its output.
- The per-module attribution is recorded so a test that writes gigabytes of scratch can be fixed rather than budgeted for.


<!-- end of body -->
