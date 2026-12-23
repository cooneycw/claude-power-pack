<!-- flow-run n=1 id=06a4779c9c5f4a558930b98c24e3596a -->
## Run 1 - issue #2194 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2194
- Read at:      2026-12-23T00:55:01Z
- updatedAt:    2026-12-22T16:31:06Z   (context only - moves on comments and labels)
- Body digest:  97193719ca5b76b053a9a34457a4787640a1d696bb3a45329a53ea633c6280f3   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1705 of 1705 (cap 16384)

### Body as read
## Problem

`scripts/codex-review-run.sh` validates the caller-supplied `CODEX_HOME` (presence, accessible directory, readable nonempty `auth.json`, lines 323-333) inside `review_run()`. But `codex_review_main` calls `review_ci_shape` first (line 946), and on CPP that is the mandatory `make ci-shape-check CI_SHAPE_TIER=local`, a full pytest suite in a temp checkout (~592 s measured on this host, 2026-12-22).

So a review started without `CODEX_HOME`, or with an unusable one, spends a full qualification suite and only then reports:

```
CODEX_REVIEW: unavailable (CODEX_HOME is required for the dedicated Codex login)
```

There is no receipt reuse, so the retry pays the suite again.

## Observed

claude-complete wave, worker-03, #2170 review of head 52c4a2ed: `CI_SHAPE_REVIEW: GOOD` after 592 s, then the message above. The corrected retry repeated the ~10 min qualification. On a host where the test slot is exclusive, that also blocks every other worker's suite for that time.

## Fix

Move the three `CODEX_HOME` checks (lines 323-333) into `review_preflight`, or into a dedicated check that runs before `review_ci_shape`, so a missing or unusable login fails in seconds with the same `CODEX_REVIEW: unavailable (...)` wording and exit status. `--qualify-only` needs no login and must stay unaffected.

## Acceptance

- A regression test with `CODEX_HOME` unset, pointing at a nonexistent directory, and with an empty `auth.json`: each returns the existing unavailable marker and exit code, and a stubbed `review_ci_shape` is never invoked.
- `--qualify-only` with no `CODEX_HOME` still qualifies.
- Codex skill mirrors regenerated, and codex-baseline re-attributed if the script is bundled.


<!-- end of body -->
