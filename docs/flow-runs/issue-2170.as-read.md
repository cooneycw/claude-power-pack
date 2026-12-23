<!-- flow-run n=1 id=8845ad95f8d84fb8bcaab7db4ea41213 -->
## Run 1 - issue #2170 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2170
- Read at:      2026-12-22T11:36:23Z
- updatedAt:    2026-12-21T01:50:03Z   (context only - moves on comments and labels)
- Body digest:  422306046649e43da36fdfa581648bf35db9cdf066df1519888dec439add3469   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3260 of 3260 (cap 16384)

### Body as read
Tier: 1
Origin: #2138 (triaged from retired PR B branch `issue-2138-b-receipt-merge-base` at `1d43f682` against `main` at `22d1a143`)

## Problem

While retiring the over-scoped PR B branch of `#2138` (`issue-2138-b-receipt-merge-base`, `1d43f682`) under owner approval of Astra's Option 3 narrowing ruling, triage against `main` (`22d1a143`) confirmed live defects in the `counter-model-receipt` / `flow-finish-gate` verification subsystem:

1. **Legacy schema-1 partial receipt bypass (confirmed live on `main` at `22d1a143`):** A schema-1 `diff-only` receipt carrying only `reviewed_artifact.tree_observation`, a reachable `head`, and an explicit `required_review_skip_reason` returns `[]` from `required_review_problems()` on `main` even when `tree_observation` contains a nonexistent observed head, fabricated tree OID, nonexistent `default_ref`, and all-zero `merge_base`. Live partial-review evidence can therefore satisfy enrolment without complete schema-5 artifact identities or live verification.
2. **Receipt-directory ancestor & traversal hardening (from retired PR B `1d43f682`, not yet on `main`):**
   - `scripts/flow-finish-gate.sh` (`cm_enrolment_evaluate`) and `scripts/counter-model-receipt.py` (`evaluate_enrolment`, `cmd_validate`, `cmd_write`, `cmd_render`, `cmd_audit_flow`, `_materialize_online_diff_objects`) do not uniformly guard every path component (`docs`, `docs/measurements`, `docs/measurements/counter-model`) against symlinks, non-directory entries, or unsearchable directories (`unknown` vs false `not-enrolled`), nor pin the receipt directory via `O_PATH`/`O_DIRECTORY`/`O_NOFOLLOW` dirfd for reads and archival identity checks.
   - Receipt JSON readers do not share centralized decoding bounds for deeply nested or oversized-int JSON inputs (`RecursionError` / `ValueError`), and timestamp validation does not strictly reject impossible calendar dates (e.g., `2026-02-30T25:61:61Z`).

## Outcome

- Live non-archival partial (`diff-only`) receipts carrying `tree_observation` cannot bypass live verification by downgrading `schema` to `1`; historical archival records on the default branch keep validating cleanly.
- Receipt directory traversal, archival identity checks, enrolment checks, JSON decoding, and timestamp parsing fail closed with controlled diagnostics across `counter-model-receipt.py` and `flow-finish-gate.sh`.
- If offline proof of diverged `captured-patch` observed heads is separately required later, prefer Option 1a from Astra's review (verifiable published ancestor + exact canonical patch; history-rewriting rebases require fresh review rather than embedding raw commits).

## Acceptance

- Regression test confirms a schema-1 `diff-only` receipt with fabricated `tree_observation` fails `required_review_problems()`, `validate --required`, and `enrolment` while genuine archival default-branch records continue to pass.
- Negative controls cover symlinked/non-dir/unsearchable `docs`, `docs/measurements`, and `docs/measurements/counter-model` in both `counter-model-receipt.py` and `flow-finish-gate.sh --enrolment-only`.
- Note: sequence after `#2166` (false read-denial downgrade in `_read_denial_count`) so Codex reviews of `scripts/counter-model-receipt.py` keep `CODEX_REVIEW_SCOPE: full`.

<!-- end of body -->
