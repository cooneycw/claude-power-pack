# Flow run record - issue #2021

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=cd58b94f39084744b88f68e917aba23c -->
## Run 1

- Run-id:            cd58b94f39084744b88f68e917aba23c
- Run-start:         7cf22cfb3565b7d5a20aac8ece3203ad83674d01
- Issue:             #2021
- Base SHA:          7cf22cfb3565b7d5a20aac8ece3203ad83674d01
- Necessity verdict: Partially addressed
- Approval:          granted
- Approver:          cooneycw (owner, in-session "approved")
- Recorded at:       2026-12-12T00:22:23Z

### Section B evidence
PR #2022 merged 2026-12-04T10:08Z delivered the coordinator, committed cases and skip-begin control; cooneycw/kyle#2919 closed 2026-12-04T08:03Z. Commits since filing on the touched paths: dbf590f8 (#2029), f09de235 (#2031) - neither adds the coordinator to the installer. Duplicates/superseding: none (#1708, #1713, #1758, #810 unrelated). Remaining: owner comment 2026-12-11 - /flow:repair omits gh-pr-merge-coordination.py.

### Section C - the approved plan
1. `scripts/flow-helpers-install.sh` - add gh-pr-merge-coordination.py to HELPERS beside gh-pr-merge.sh, with a comment.
2. `tests/test_flow_helpers_install.py` - sibling-reference test over installed .sh helpers (self-located dir variables), synthetic mutation case, and an end-to-end installed gh-pr-merge.sh run with admission on that must not report coordinator runtime unavailable.

Scope: Tier 1, 2 files, ~60 lines. Risk: scanner false positives/negatives on dir-variable idioms; allowlist-length tests must stay derived.

### Lanes for this change

| Lane | Answer |
|---|---|
| Checkout | will test: main checkout (installer run from a copy-mode source into a temporary home); not linked worktree - the installer target is the same either way |
| Harness | not applicable - Claude install path only; Codex bundles already carry the coordinator (verified by a scratch build) |
| Driver | not applicable - installer allowlist, driver-independent |
| Coordination | will test: with kyle (installed gh-pr-merge.sh, admission forced on, stub kyle-lock); without kyle stays covered by existing tests |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | not covered - CI's pinned image only |
| Clone shape | not applicable |
| Run location | not applicable |
| Gate target | not applicable |
| Wave role state | not applicable |
