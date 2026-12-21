<!-- flow-run n=1 id=2d4ade02b1614835983d958996654289 -->
## Run 1 - issue #2071 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2071
- Read at:      2026-12-12T23:34:07Z
- updatedAt:    2026-12-12T21:29:21Z   (context only - moves on comments and labels)
- Body digest:  e34a36cb7a7d877c551a31d3904a27f591bc4c9f068ab70d2760235fb27b6aa1   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1552 of 1552 (cap 16384)

### Body as read
At `da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6`, `lib/agy_run.py:186-192` filters the child environment to PATH/HOME/LANG/TERM and XDG_ names. It drops `AGY_CLI_DISABLE_AUTO_UPDATE=true` even when the caller supplied it. `_launch_and_judge` passes that filtered environment to both version probing and the AGY model turn.

This conflicts with the Kyle #2656 owner-study requirement that every AGY invocation disable auto-update. A host auto-updater change during a pinned study can invalidate the binary/version evidence and burn the owner sitting. The same caller path in Kyle's `suite_grants.cpp_turn` also needs the flag added.

Verified from exact GitHub API source bytes, without running real AGY: importing the adapter and calling `child_env` with synthetic values preserves HOME and drops an unknown-key canary, while the required auto-update flag is absent. This is NOT-NO-CONFLICT for the study; no host booking or live-failure claim is made.

Proposed CPP fix: set `AGY_CLI_DISABLE_AUTO_UPDATE=true` unconditionally in the generated child environment, rather than merely allowing caller values. Commit missing/false/true caller cases and an owned fake executable that checks the actual version/model child environment. Preserve the existing environment allowlist and unattested provenance.

Found while updating Kyle PR #2819's reviewed CPP adapter pin from #2058 to #2069/#2070. The orchestrator is coordinating the CPP fix and the matching Kyle caller change; final item-(i) pin/NO-CONFLICT review must use the merged fix's exact API bytes.


<!-- end of body -->
