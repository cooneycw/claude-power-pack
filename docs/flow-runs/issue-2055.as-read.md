<!-- flow-run n=1 id=ee1ac668245b4441b8c13e84b66f11e9 -->
## Run 1 - issue #2055 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2055
- Read at:      2026-12-14T02:43:09Z
- updatedAt:    2026-12-13T17:18:04Z   (context only - moves on comments and labels)
- Body digest:  e6220ecb8ec7041acce59476242feab5102ca8017d5e114fae77a8e6d3f55b29   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1843 of 1843 (cap 16384)

### Body as read
Two findings from the Codex (gpt-6.2-sol) pass-3 review of #2023 (reviewed head a5278a36). The cicd wave orchestrator routed them here rather than into #2023: both rework code that review passes 1 and 2 already reshaped, so they get their own reviewed change.

## F3 (medium) - scratch placement can land inside linked-worktree git metadata

`lib/agy_run.py` `scratch_parent()` refuses a temporary directory inside the worktree's top level only. With `TMPDIR` (or `TEMP`/`TMP`) pointing into a linked worktree's git directory or the common git directory, the temp probe, the snapshot and the settings file are all written inside git metadata. The output guard (`check_output()`) already computes the protected set (top level, `--absolute-git-dir`, `--git-common-dir`).

- [ ] Share one protected-directory calculation between `check_output()` and `scratch_parent()`, applied before any candidate is probed.
- [ ] Red cases through a linked worktree: `TMPDIR` in its git dir, and in the common git dir; each refused with no write there.

## F4 (medium) - a malformed record can drop the web-search disclosure

1. A valid `search_web` DONE step followed by a record such as `{"event": []}` raises `TypeError` in `parse_stream()` (an unhashable value in a set membership test). The refusal handler catches only `Refused`/`OSError`, so the CLI exits with a traceback and the egress notice is lost.
2. `_egress_note()` suppresses the notice whenever the refusal text already contains `EGRESS`, so an unrelated diagnostic (for example agy stderr) containing that word hides it.

- [ ] Type-check event kinds, step types and states before membership tests.
- [ ] Carry observed egress as a structured fact, not a substring test.
- [ ] Red cases: a malformed record after a completed search; a child error whose stderr contains `EGRESS`.

Refs #2023


<!-- end of body -->
