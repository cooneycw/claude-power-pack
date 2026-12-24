<!-- flow-run n=1 id=d9001784e36143a09224fcfb0e1b5dc7 -->
## Run 1 - issue #2163 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2163
- Read at:      2026-12-24T02:02:12Z
- updatedAt:    2026-12-20T13:29:15Z   (context only - moves on comments and labels)
- Body digest:  bc5e2233b80a7c0bf982df784f8e02d6e2cfe4b4320d56a047b35e32027be2a5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1279 of 1279 (cap 16384)

### Body as read
Found during independent review of #2145. Reproduced locally on 4846480a with a disposable repository and linked worktree.

In `scripts/flow-wave-registry.sh:1709-1747`, `collect_unregistered_claims` matches any live registered PID before considering the worktree lock's session. Multiple AGY conversations can share a long-lived server. A registered sibling can therefore hide a live lock from the orchestrator, who risks assigning an occupied lane. Registration already distinguishes AGY identities in its ownership check.

1. Register worker-a with a real absolute --repo, session agy:sibling-one and live server PID P.
2. Lock an issue-42 linked worktree of that repo with a flow-claim for session agy:sibling-two on the local host, using a different live PID. The registry list prints a live unregistered claim for issue 42.
3. Recreate the same lock with PID P. The unregistered row disappears even though the sessions differ. Both runs report FLOW_WAVE_CLAIM_SCAN_SKIPPED=0.

Require session equality for shared-server identities. Cover sibling and exact-match AGY sessions, check the equivalent Codex case, and preserve dedicated-process behavior. Exercise both the human and JSON rosters. The shared registry fix is outside the scope of the #2145 AGY packaging change.


<!-- end of body -->
