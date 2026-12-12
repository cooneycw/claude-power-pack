# Flow run record - issue #2048

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=56ba7dae9f034e19a028e8ba237f7715 -->
## Run 1

- Run-id:            56ba7dae9f034e19a028e8ba237f7715
- Run-start:         841b63883aa0770598f1dd3a44fd768eb15841d8
- Issue:             #2048
- Base SHA:          841b63883aa0770598f1dd3a44fd768eb15841d8
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          wave orchestrator kyle-cli-helper_v3 (cicd wave, authority-model orchestrator-only), GATE: GO-WITH-CONDITIONS #2048, mailbox outbox-worker-2045 rev 16, 2026-12-12T17:02:50Z
- Recorded at:       2026-12-12T17:10:00Z

### Section B evidence
Commits since filing touching the gate/conftest/Makefile/pyproject: b3a4c184 (#2054, tmpfs scratch installs; no basetemp removal), 841b6388 (#2058, unrelated). Merged PRs since filing: #2044 #2046 #2047 #2049 #2050 #2053 #2054 #2058 - none addresses it. Related issues: #2030 (open, nested retention timeout, not claimed fixed), #1964 (open, adjacent; R3 links it), #1961 (closed). Sibling design: Kyle #2751. No duplicate.

### Section C - the approved plan
1. `scripts/gate-tmp.sh` - new sourced library: supervisor root cgt-XXXXXX (0700), O_NOFOLLOW ownership marker, inherited flock lifetime lock, child TMPDIR <root>/t, stale sweep of verified lock-free roots, bytes+inodes floor x live gates, lock-aware removal.
2. `scripts/flow-finish-gate.sh` - source it; gate mode only: sweep, create, floor, export TMPDIR; EXIT trap removes; FLOW_FINISH_GATE_TMP lines.
3. `scripts/flow-helpers-install.sh` - install gate-tmp.sh beside the gate.
4. `tests/test_gate_tmp.py` - new library tests and red cases.
5. `tests/test_flow_finish_gate.py` - gate-level ok/fail/SIGTERM/timeout-kill removal, KEEP_BASETEMP, floor refusal, TMPDIR reaches the runner.
6. `controls/gate-tmp/control.json` - new committed negative control with a blind anchor (with its cases, runner and anchor files in the same directory).
7. `controls/census.md` - census row.
8. `.claude/verify-coverage.json` - account for the new script.
9. `docs/scripts.md` - inventory line.
10. `docs/scripts/gate-tmp.md` - new reference, terms aligned with Kyle #2751, R3/R4 limitations.
11. `docs/scripts/flow-finish-gate.md` - tmp lifecycle, floor, env vars.
12. `docs/measurements/gate-tmp/2026-12-12.md` - before (recorded data + live leftovers) and after (sampled peak, bytes left), AF_UNIX path lengths.
13. `CHANGELOG.md` - Unreleased entry.
14. `controls/antigravity-skill-build/codex-baseline.json` - parity rows for the new bundled script, derived with attribute-input-delta.py.

Scope: about 14 files, 500-700 lines. Tier 2.
Risks: R1 AF_UNIX path length (+~11 bytes; shorten prefix if within 8 of 108); R2 tests that read TMPDIR; R3 SIGKILL with a surviving child retains the root until a later sweep (accepted limitation, #1964); R4 floor counts only this host's CPP gates (others seen only through free bytes, accepted); R5 SSD cost of measurement (no fresh before gate).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test: linked worktree (gate runs from the issue worktree) |
| Harness | will test: Claude install (installed helper copy); not covered: Codex-bundled copy beyond mirror parity |
| Driver | not applicable |
| Coordination | will test: without kyle (uncoordinated gate) and with kyle (continued gate under a fake kyle-lock in tests; the real lease in the AFTER gate) |
| CI provider | not applicable: Woodpecker runs --enrolment-only, which creates no tmp root (will test) |
| Project state | not applicable |
| Toolchain version | not covered: macOS (no flock(1); the lock uses python3 fcntl, untested there) |
| Clone shape | not applicable |
| Run location | will test: invoked from the cpp root and from another directory (gate tests run from fixture checkouts); TMPDIR unset and a caller TMPDIR as parent |
| Gate target | will test: cpp itself (AFTER gate) and a consumer with its own interpreter and path (fixture project with a fake runner/Makefile); will refuse: below the byte or inode floor |
| Wave role state | not applicable |
