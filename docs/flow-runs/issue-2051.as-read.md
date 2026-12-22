<!-- flow-run n=1 id=140b5ce9f265437a8ba13eaf5cc3afd9 -->
## Run 1 - issue #2051 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2051
- Read at:      2026-12-22T11:36:45Z
- updatedAt:    2026-12-13T11:24:13Z   (context only - moves on comments and labels)
- Body digest:  48d5b01500ce436098018b70f5f37131c00f70804fd8fbda9c2ad344114def0f   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2143 of 2143 (cap 16384)

### Body as read
## Defect

Under coordination admission, the exit status of `gh-pr-merge.sh` disagrees with the `GH_PR_MERGE_EXIT=` line a caller reads. This is the case where cleanup fails after a successful merge.

`gh-pr-merge.sh` execs `scripts/gh-pr-merge-coordination.py run`, and the coordinator runs the shell merger as its child. The child prints `GH_PR_MERGE_EXIT=0` once the merge and its main CI are green. The coordinator then does its own cleanup (lease release through `kyle-lock`). If the authority does not confirm that release, the coordinator prints a wait warning and returns **75**.

So a caller that reads the `GH_PR_MERGE_EXIT=` marker, as the #1031 contract tells it to, sees success. A caller that reads the process exit code sees 75. And a caller that tails stderr sees only the warning, with no exit line after it.

## Live occurrence

2026-12-12: a coordinated merge of CPP PR #2049 (squash `83b010c5`) completed. The coordinator then exited 75 with `wait (authority or merge outcome unconfirmed)`, although the merge had landed.

## Why it matters

`GH_PR_MERGE_EXIT=` is documented as the last stderr line and the status callers tail for (#1031). `/flow:auto` and `/flow:merge` act on the helper's result: a 75 means wait, never cleanup. A disagreement between the marker and the exit code means one of two things:
- a caller reading the marker treats an unconfirmed release as clean success; or
- a caller reading the code holds a merged PR as unmerged.

## Suggested fix

Have the outer coordinator emit `GH_PR_MERGE_EXIT=` once, after cleanup has determined the final status, and suppress the supervised child's emitter. Add an installed-path test: release fails after a successful merge, and the assertion is a single final `GH_PR_MERGE_EXIT=75`.

This issue also owns correcting `docs/scripts/gh-pr-merge-coordination.md`'s "Installation and the exit-line contract" paragraph (added in #2021). It states the "last stderr line" property without this exception.

## Provenance

Found by the counter-model (Codex) review of #2021, pass 3, finding 1. The behaviour predates #2021; it comes from the coordinator added in #2022.


<!-- end of body -->
