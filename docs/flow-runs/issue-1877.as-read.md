<!-- flow-run n=1 id=c799cb6e95da4838876b844475ee8755 -->
## Run 1 - issue #1877 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1877
- Read at:      2026-12-20T16:50:54Z
- updatedAt:    2026-12-20T16:48:30Z   (context only - moves on comments and labels)
- Body digest:  d88d1c09a83c4db3b4a29612596fa637963f51f575f42a16cea0dae6c3629e4b   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2876 of 2876 (cap 16384)

### Body as read
Tier: 2

## Outcome

Every merged fix PR records where its bug came from and why review missed it, so the review-yield report (#1865, PR #1872) can measure the escape rate instead of reading UNKNOWN.

**Owner ruling, 2026-11-21: "yes to record where bugs came from."** Relayed by the fleet master to the cpp-s27 orchestrator.

## Why: the rule exists and is not followed

`docs/agents/closing-report-contract.md` ("A report that closes a defect says where it came from", from #1697/#1738) already defines the two lines and their closed answer lists:

```
Origin: <one answer from the first list>
Missed because: <one answer from the second list>
```

It says "silence is the one answer not allowed". Nothing captures or checks the lines, though, and the first live run of `scripts/review-yield-report.py` (2026-11-11 to 2026-11-20) found the provenance incomplete on every fix PR it read:

| Repo | Fix PRs | Provenance rows incomplete |
|---|---|---|
| kyle | 24 | 24 |
| skillc | 19 | 19 |
| claude-power-pack | 46 | 48 |

So the escape-rate half of #1865's report is UNKNOWN by construction. That is the honest reading of an unrecorded population, not a measured zero.

## Scope to decide (owner decisions marked)

1. **Capture point.** Where the two lines are written for fix-type work: the flow plan record (`flow-plan-record.py` finish), the PR body template that `/flow:auto` Step 5 composes, or both. Keep the answer lists in the contract as their only home (the existing `tests/test_defect_origin.py` equality test); never restate them.
2. **Which PRs.** Fix-type only (`fix(...)` titles, or a closed issue labelled as a defect). State the rule, and how a misclassified PR is handled.
3. **Gate behaviour (OWNER DECISION).** A warning first (report only), or required (the finish gate refuses a fix PR without both lines). If required, it needs the issue contract's "Supported scope and proportional prevention" case, and a committed negative control under ADR 0008.
4. **Cross-repo.** kyle and skillc consume CPP's flow procedure. If the capture point changes the PR template or flow output they read, that is an interface change, needing coordination issues in cooneycw/kyle and cooneycw/skillc before it merges.

## Acceptance

- The capture point records both lines from the contract's closed lists, for fix-type work.
- A committed negative control: a fixture fix PR without the lines is reported (or refused, if required), and one with them is counted. `scripts/review-yield-report.py` reads the result with no change to its UNKNOWN semantics.
- After the change, the report's next monthly run shows the provenance rows filling in for new fix PRs. Older PRs stay incomplete; this is not a backfill.

## Not in scope

- Backfilling historical PRs.
- Changing the answer lists themselves.
- The #1811 release cutoff, unless the owner says otherwise.

Refs #1865


<!-- end of body -->
