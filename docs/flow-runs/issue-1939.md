# Flow run record - issue #1939

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=8cfd410a77b24104aa1150678f9f0a79 -->
## Run 1

- Run-id:            8cfd410a77b24104aa1150678f9f0a79
- Run-start:         a4ac1e187d69a6bb1cf66b6d838ee180bef4f1d2
- Issue:             #1939
- Base SHA:          a4ac1e187d69a6bb1cf66b6d838ee180bef4f1d2
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          the owner (cooneycw), in-session: "approved, file the coordination issues and proceed"
- Recorded at:       2026-12-11T12:35:38Z

### Section B evidence
Commits since 2026-11-27T15:55:13Z touching scripts/cpp-host-write.sh, lib/cicd/host.py, controls/cpp-host-atomic: none.
Merged PRs since filing inspected: #1922, #1979, #1989, #1994, #2004, #2007, #2008, #2009, #2010, #2029, #2037, #1962, #1980, #1982, #1985 - none touch the seam.
Duplicate/superseding issues: #1725 (closed, origin), #864 (closed, origin); none open. Host sibling worktrees: none with unpushed commits on these paths.
Coordination issues filed before merge: cooneycw/kyle#3042, cooneycw/skillc#826.

### Section C - the approved plan
1. `scripts/cpp-host-write.sh` - is_deferred covers descendants and realpath aliases of each defer entry (path-component compare); refusal names the covering entry; empty defer set unchanged.
2. `controls/cpp-host-atomic/run-case.py` - ancestor, alias and prefix-sibling scenarios in an owned temporary HOME.
3. `controls/cpp-host-atomic/control.json` - register bad-deferred-ancestor, bad-deferred-alias, good-sibling-prefix cases and an exact-spelling constructed anchor.
4. `tests/test_cicd_host.py` - write_host_record deferred for descendant and alias roots, written for prefix sibling.
5. `tests/test_cpp_host_write_defer_coverage.py` - seam-level coverage tests across subcommands.
6. `docs/scripts/cpp-host-write.md` - the coverage rule and its limits.

Scope: 6 files plus control case dirs, ~200 lines.
Risks: Kyle/skillc read exit 3 and pin the seam's digest (coordination issues filed); symlinked TMPDIR lane (resolved compare); substrate surfaces not listed in the defer set stay invisible by design.

### Lanes for this change

| Lane | Answer |
|---|---|
| Checkout | will test - main checkout and linked worktree record-root refusals stay as before (existing tests) |
| Harness | not applicable |
| Driver | not applicable |
| Coordination | will test - without Kyle; with Kyle not covered (coordination issues kyle#3042, skillc#826) |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | not applicable |
| Clone shape | not applicable |
| Run location | will test - from another directory (a relative target resolved against the caller cwd); invoked from the CPP root not separately tested |
| Gate target | not applicable |
| Wave role state | not applicable |
| CI shape identity | not applicable |
| Source permissions | not applicable |
| Home and temporary paths | will test - private temporary HOME; symlink TMPDIR handled by resolved compare |
| Tool discovery | not applicable |
| CI environment | not applicable |

Reader: /cpp:init and /cpp:update read exit 3 (meaning unchanged); lib/cicd/host.py maps 3 to 'deferred' (test feeds it the real seam); Kyle cpp_adapt pins the seam digest (coordination issue).
