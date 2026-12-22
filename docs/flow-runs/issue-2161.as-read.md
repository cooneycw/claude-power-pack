<!-- flow-run n=1 id=836beede79bc44ffb275a4b883b9b4da -->
## Run 1 - issue #2161 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2161
- Read at:      2026-12-21T22:41:36Z
- updatedAt:    2026-12-19T19:19:43Z   (context only - moves on comments and labels)
- Body digest:  719711ddf7941af30f4e855a31e70b18290e45db32b4b857d16812d1b08a0d1c   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2090 of 2090 (cap 16384)

### Body as read
Tier: 1
Origin: #2147

## What broke (and desired outcome)

PR #2147 (#2137) updated `scripts/counter-model-receipt.py` (`_live_delta_scope_problems`) so offline `enrolment` evaluation of `scope=full` receipts resolves `merge-base(<default_ref>, target_head)` against `refs/remotes/origin/<default>`. To support detached single-ref Woodpecker PR checkouts (`depth: 0` on `refs/pull/<N>/head`, where `refs/remotes/origin/main` is not fetched by default), #2147 added `counter-model-receipt.py prepare-default-ref --fetch --branch "$CI_COMMIT_SOURCE_BRANCH"` to CPP's own `.woodpecker.yml:362-370`, but generated consumer Woodpecker pipelines in `lib/cicd/enrolment.py:102-143` only run `git fetch --quiet --unshallow origin` when `--is-shallow-repository` is `true` and never populate `refs/remotes/origin/<default>`.

When a Woodpecker consumer repository re-pins `.claude/cpp-install.json` to `eb3809ea` or newer and regenerates its pipeline, same-repository PRs with valid `scope=full` receipts will fail or return `UNKNOWN` in `counter-model-enrolment` unless `refs/remotes/origin/<default>` is fetched before `flow-finish-gate.sh --enrolment-only`.

**Outcome:** Generated Woodpecker `counter-model-enrolment` jobs in `lib/cicd/enrolment.py` populate the consumer repository's advertised `origin` default-branch reference (via `prepare-default-ref --fetch` from the verified `$cpp_tmp` checkout, falling back gracefully when the pinned historical CPP revision predates `prepare-default-ref`) before invoking `flow-finish-gate.sh --enrolment-only`.

## Constraints

- **Historical pin compatibility:** Consumer repositories pinned to a CPP SHA prior to `eb3809ea` do not have the `prepare-default-ref` subcommand in `$cpp_tmp/scripts/counter-model-receipt.py`; `lib/cicd/enrolment.py` must remain compatible with both pre-#2147 and post-#2147 pins.
- **ADR 0008 negative control:** Include a detached single-ref Woodpecker consumer fixture without `refs/remotes/origin/main` pre-populated that fails on current `lib/cicd/enrolment.py` when pinned to `eb3809ea`+ and passes with the fix.

<!-- end of body -->
