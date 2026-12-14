# Flow run record - issue #2055

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=ee1ac668245b4441b8c13e84b66f11e9 -->
## Run 1

- Run-id:            ee1ac668245b4441b8c13e84b66f11e9
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #2055
- Base SHA: 2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2055
- Recorded at: 2026-12-14T02:44:00+00:00

### Section B evidence
Inspected `lib/agy_run.py` (`scratch_parent()` lines 453-471, `check_output()` lines 609-633, `parse_stream()` lines 343-416, `run()` lines 474-502, `_egress_note()` lines 556-559, `_judge()` lines 562-588), `controls/agy-run/`, and `tests/test_agy_run.py` at `2509507392cab32c720ee938dd0d77bc5d5c0240`. `scratch_parent()` only checks `root` (top level) rather than `--absolute-git-dir` and `--git-common-dir`, so `TMPDIR`/`TEMP`/`TMP` pointing into a linked worktree's git metadata is probed and written. `parse_stream()` tests `event.get("event") not in STREAM_EVENTS`, `step_type in TEXT_STEP_TYPES`, and `state in TERMINAL_STATES` without checking `isinstance(..., str)`, raising unhandled `TypeError` on `{"event": []}` and dropping the egress notice. `_egress_note()` checks `"EGRESS" not in already`, allowing unrelated child stderr containing `EGRESS` to suppress the web-search disclosure.

### Section C - the approved plan
1. `lib/agy_run.py` - extract shared `_protected_dirs(root)` and `_inside_any()` for `check_output()` and `scratch_parent()` applied before probing any temp candidate; type-check event kinds, step types, tool names, and states in `parse_stream()` before membership tests; replace substring `"EGRESS" not in already` suppression with a structured `egress_disclosed` / `egress_observed` boolean contract.
2. `controls/agy-run/fake-agy.py.tmpl` - support optional `stderr` output in raw scenarios so child-stderr egress-suppression cases can be tested deterministically.
3. `controls/agy-run/run-case.py` - support linked-worktree `TMPDIR` targeting `@git-dir` / `@common-dir` with zero-write witness checks and multi-substring refusal verification.
4. `controls/agy-run/control.json` - register the four new negative-control cases (`bad-malformed-after-search`, `bad-stderr-egress-suppression`, `bad-tmpdir-linked-git-dir`, `bad-tmpdir-common-git-dir`) and update declared scope.
5. `controls/agy-run/cases/malformed-after-search/case.fixture` - negative-control case for malformed `{"event": []}` after completed `search_web`.
6. `controls/agy-run/cases/stderr-egress-suppression/case.fixture` - negative-control case for child error stderr containing `EGRESS` after completed `search_web`.
7. `controls/agy-run/cases/tmpdir-linked-git-dir/case.fixture` - negative-control case for `TMPDIR` inside a linked worktree's git directory.
8. `controls/agy-run/cases/tmpdir-common-git-dir/case.fixture` - negative-control case for `TMPDIR` inside a linked worktree's common git directory.
9. `tests/test_agy_run.py` - add real-git and unit regression tests for linked-worktree git-dir/common-dir `TMPDIR`/`TEMP`/`TMP` (including symlink aliases and pre-probe refusal), malformed unhashable stream records (`{"event": []}`, `{"step_type": {}}`, `{"state": []}`), and child stderr containing `EGRESS`.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree fixtures (git dir and common git dir) and standalone temp repos |
| Harness | not applicable - library, negative controls, and unit tests only |
| Driver | not applicable - no delegated driver changes |
| Coordination | not applicable - standalone CPP library with no cross-repo coordination |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no project receipt changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME, GIT_CONFIG_NOSYSTEM=1, and TMPDIR/TEMP/TMP inside linked git metadata |
| Tool discovery | not applicable - uses fake agy injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/agy:ask`, `/agy:code_review`, `scripts/agy-run.py`, and `controls/agy-run` consume `lib/agy_run.py`.
