<!-- flow-run n=1 id=07d6a171ad094b30b973656286e13eb6 -->
## Run 1 - issue #2137 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2137
- Read at:      2026-12-17T16:50:07Z
- updatedAt:    2026-12-17T11:09:40Z   (context only - moves on comments and labels)
- Body digest:  7b5649553831f024df82304dac9d94f43650b411c6fefedad5fcc4eb7e1089b5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2010 of 2010 (cap 16384)

### Body as read
Tier: 2

## Outcome

A counter-model receipt bound to a delta review base (a `codex-review-run.sh --since <sha>` pass) can never be written or validated as a FULL-scope receipt, so a delta pass cannot be passed off as the merge-binding review.

## Background

#2136 adds `--since <sha>` to `scripts/codex-review-run.sh` for a delta-scoped Pass 2, and treats this gap with a script-only measure (option A). Under `--since`, the script relays `CODEX_REVIEW_SCOPE: unverified` and a `CODEX_REVIEW_DELTA: <sha>` marker, and the canonical rules say a delta receipt is never merge evidence.

The receipt writer still accepts a hand-typed `--scope full` with a delta base:
- `validate()` (`scripts/counter-model-receipt.py`, the `reviewed_artifact` block around lines 3073-3086) requires only a 40-hex `base_sha` and a `method` that agrees with `scope`;
- nothing compares the review base with the merge-base of the reviewed head and the default branch.

The pr-steward and master approved option A for #2136, with this writer-side change (option B) filed separately.

## Constraints

- Historical receipts keep validating, so the new field applies only to receipts written after this change ships.
- Receipt formats that Kyle or other readers consume stay stable unless coordinated (CPP interface rule).

## Acceptance

- `counter-model-receipt.py write` records whether the reviewed base is a delta: the base is not the merge-base of the reviewed head and the default branch.
- `validate --required` refuses a receipt that claims `scope: full` with a delta base, with a message naming the delta.
- Negative control, committed:
  - a delta-base receipt written with `--scope full` is refused;
  - the same review re-bound to the default-branch base is accepted.

## Proposed approach (revisable)

Add a `review_delta` boolean in `reviewed_artifact`, computed in `_git_artifact` from `git merge-base <default-branch> <target>`. Check it in the `--required` path next to the existing scope-limits check.

Refs #2136.


<!-- end of body -->
