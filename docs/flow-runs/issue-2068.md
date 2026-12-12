# Flow run record - issue #2068

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=096e78de31d04fc6b6bad1e936898a62 -->
## Run 1

- Run-id:            096e78de31d04fc6b6bad1e936898a62
- Run-start:         19c49aeb114f5d5653e619cf898f5992b862a4a1
- Issue:             #2068
- Base SHA:          f34a7b02
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cicd wave orchestrator (kyle-cli-helper_v3, owner-delegated, authority-model orchestrator-only), GATE GO-WITH-CONDITIONS #2068, mailbox rev 17, 2026-12-12; owner raised the live-call cap to 10
- Recorded at:       2026-12-12T18:30:47Z (LATE: recorded after the implementation commit 19c49aeb, not before the first edit; the approval itself preceded the edits)

### Section B evidence
The host's agy reports 1.5.30 (`~/.local/bin/agy --version`); lib/agy_run.py pins 1.5.29, so /agy:ask and /agy:code_review fail closed. No commit since the issue was filed touches lib/agy_run.py or controls/agy-run. L1 (stream shape) and L2 (deny rules alone) on 1.5.30 matched 1.5.29 before any code, which was the approver's condition for the code plan.

### Section C - the approved plan
1. `lib/agy_run.py` - AGY_PINNED_VERSION 1.5.29 -> 1.5.30 (exact pin), comments recording the re-measure.
2. `tests/test_agy_run.py` - red cases: 1.5.29 refused, 1.5.31 refused by name, 1.5.30 accepted; each red against the 1.5.29 pin.
3. `controls/agy-run/fake-agy.py.tmpl` - default version 1.5.30.
4. `controls/agy-run/cases/version-mismatch/case.fixture` - the mismatch case moves to 1.5.31.
5. `controls/agy-run/control.json` - limits prose.
6. `controls/agy-run/run-case.py` - docstring prose.
7. `.claude/commands/agy/ask.md` - the pinned version named.
8. `.claude/commands/agy/code_review.md` - the pinned version named.
9. `docs/commands-reference.md` - the pinned version named.
10. `docs/scripts/agy-run.md` - the exact-pin policy and the L1-L5 re-measure recipe.
11. `docs/measurements/agy-run/2026-12-12-live-1.5.30.md` - every live call logged.

Scope: Tier 1 in intent (a pin move with evidence), 11 files.
Risks: a re-measure that misses a behavioural change (mitigated: identical tool population and stream shape, deny rules re-run live, the end-to-end ask and code-review re-run live); the snapshot guard is not exercised live because agy declines writes up front (stated).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree, targeted tests, scoped strict control, finish gate |
| Harness | will test - claude install: the command documents change and are read from .claude/commands; codex install: the mirrors regenerate (codex-skill-resync current); not tested: an actual install on another host |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no coordination path is read |
| CI provider | will test - Woodpecker PR pipeline |
| Project state | not applicable - no adopted file or record is read |
| Toolchain version | will test - the host or container's installed versions: agy 1.5.30 on this host, live; ci's pinned uv and python only through the PR pipeline |
| Clone shape | not applicable - live calls ran on owned throwaway repositories |
| Run location | not applicable - the runner resolves its own paths |
| Gate target | not applicable - CPP itself only |
| Wave role state | not applicable - no wave registry is read |
| CI shape identity | not covered - no ci-shape receipt is planned |
| Source permissions | will test - umask 022 runs |
| Home and temporary paths | not applicable - the runner's scratch handling is unchanged |
| Tool discovery | will test - agy resolved on PATH for the live calls |
| CI environment | will test - CI=true only through the pipeline |
| Reader: controls/agy-run case verdicts | will test - scoped strict run, base against candidate |
