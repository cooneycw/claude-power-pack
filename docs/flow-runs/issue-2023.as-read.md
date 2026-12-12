<!-- flow-run n=1 id=daec686be3ea413f8ea6f133cb97eb90 -->
## Run 1 - issue #2023 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2023
- Read at:      2026-12-12T02:28:57Z
- updatedAt:    2026-12-12T02:18:38Z   (context only - moves on comments and labels)
- Body digest:  a7965c968faf99ab3812224e614d8649a9157eaa5feba2beac5a34c8ce7a5543   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2601 of 2601 (cap 16384)

### Body as read
Parent request: https://github.com/cooneycw/kyle/issues/2991 (slice 1).

Add a read-only Antigravity second-opinion code review command alongside CPP's Codex review. Enable selection of Codex, Antigravity or both at the cross-model review stage. The command consumes the branch diff and linked issue, runs the pinned, unmodified Antigravity CLI in supported headless mode (`agy -p`) from the session workspace, and returns structured findings. Availability depends on the Antigravity capability and official login, independently of whether Claude Code is backed by Anthropic or local Qwen.

## Acceptance

- Enforce read-only execution at the invocation boundary. A committed planted write control must fail to alter files or Git state. Prevent pushes and restrict credentials and integrations to the review's needs.
- Preserve exact reviewed-artifact binding in the existing review or counter-model receipt path. Record Antigravity as the producer and derive the model from runtime evidence. Coordinate with #1886 and #1929 for shared evidence and adapter work. Missing or ambiguous provenance must fail closed.
- Prove the pinned invoker reports a planted defect in a review diff. Commit credential-isolation controls for an injected Anthropic credential and extracted Google token. The official Antigravity login belongs only to the Antigravity process. Use neither credential extraction nor pooled entitlements.
- Verify the command in an Anthropic-backed Claude Code session and a Qwen-backed Claude Code worker whose next action uses the review result.

Kyle owns session-container CLI availability and the capability contract. This issue covers the CPP review command and its receipts. General task delegation and native Antigravity sessions are deferred.


## Scope addition (owner, 2026-12-12): `/agy:ask` as well

Owner: "agy:ask should be part of 2023 (we DO have codex:ask, and copilot:ask, right??)". This issue therefore delivers the Antigravity PAIR, matching the other providers:
- `/agy:code_review`: the read-only review described above;
- `/agy:ask`: a read-only question to the pinned Antigravity CLI (headless `agy -p`), the counterpart of `/codex:ask` (on main) and `/copilot:ask` (CPP PR #2038, draft).

`/agy:ask` takes the same read-only boundary, credential isolation and fail-closed provenance rules as the review command. Follow the command/runner shape `/copilot:ask` + `/copilot:code_review` settle in PR #2038 once it is fixed, so the three provider pairs stay consistent.
The 2026-12-06 hold (native Kyle AGY harness first, kyle#2991) is unchanged by this scope edit.


<!-- end of body -->
