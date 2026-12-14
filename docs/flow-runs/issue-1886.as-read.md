<!-- flow-run n=1 id=95b62bb472c14bc5beca71351369a5b7 -->
## Run 1 - issue #1886 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1886
- Read at:      2026-12-14T03:34:50Z
- updatedAt:    2026-12-13T17:18:20Z   (context only - moves on comments and labels)
- Body digest:  00e1329c66aa0371d086246085e7d1711604d0ea4e2df38860785f53fa814449   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3650 of 3650 (cap 16384)

### Body as read
Tier: 2

Parked: scaffold pending the ADR 0014 / plan merge; scope may change

Parent: #1876, Wave 2.3. Originally discovered while preparing ADR PR #1875.

Current disposition: the ADR is being adopted in a fresh Codex-authored PR,
with original AGY/Gemini provenance preserved and a fresh Claude review. This
resolves the ADR bootstrap; it does not supply historical AGY runtime evidence.
Origin: never worked - AGY is not among the writer's supported runtime adapters.

## Outcome

Record a real AGY/Gemini implementation reviewed by a different model using CPP's runtime-derived schema-5 counter-model receipt, preserving artifact binding and fail-closed identity checks. Reuse this issue as the epic's Wave 2.3 child rather than filing a duplicate.

## Observed blocker

PR #1875 head 226c0e1a177fd16cb1e0d4bbe5bec9aa7bfc1d99 has a completed textual design review: https://github.com/cooneycw/claude-power-pack/pull/1875#issuecomment-7078761228 . The author is reported as AGY/Gemini and the reviewer as native Codex. The CI 3980 failure was relayed as counter-model-enrolment missing a reachable receipt. That CI diagnosis is helper-reported; this issue's adapter inspection is independent.

At that head, scripts/counter-model-receipt.py:1603 maps session_id to Claude and thread/rollout to Codex. Its exec-stream discriminator at line 3028 recognizes exactly Codex thread.started, Qwen system/init with qwen_code_version, and OpenCode sessionID events. No selector, decoder or runtime evidence schema exists for AGY. The writer's `write --help` confirms those available sources. docs/agents/counter-model-evidence.md lists the same supported runtime families. This is an unsupported runtime, not a claim that a real AGY export was tested and failed: no AGY evidence export has been inspected yet.

Typed Gemini labels or startup provenance cannot substitute for runtime identity. None of codex-absent, reviewer-unavailable or tier-1-docs-only truthfully describes this completed review. Updating the PR branch alone does not supply the missing receipt.

## Acceptance

- Measure AGY's actual runtime metadata/export contract in an isolated fixture session; identify whether permitted non-transcript metadata can establish complete model and turn provenance. If transcript access is required, obtain the applicable authorization before collecting it.
- Select AGY independently for either role; derive complete implementing model identities and an unambiguous reviewer identity from supported runtime evidence, never caller labels.
- Preserve reviewed-artifact binding to the exact head/patch. An AGY implementer plus an independent Codex reviewer yields a valid ran receipt that real enrolment consumes successfully.
- Self-review/overlap, missing or ambiguous identity, unreadable turns and wrong artifact binding refuse. Retain fixture-only good, bad and unexaminable inputs; demonstrate regression cases red before the fix.
- Existing runtime adapters and historical receipt validation retain their contracts. Update adapter documentation. Full AGY flow parity remains unclaimed until this evidence exists.

## Constraints and dependency

Owner has unparked work slowly: one AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner acceptance and merge of ADR0014 precedes code merges. Kyle stays pinned to CPP v13.0.0. No false skip, hand-written receipt, or disguised runtime is acceptable.

Wave 1.1's metadata probe informs the adapter. Dependency: #1887. The new Codex adoption PR with a fresh different-model receipt replaces the old AGY-authored ADR PR; it does not waive AGY runtime support for receipt-backed flow parity.


<!-- end of body -->

<!-- flow-run n=2 id=cec986cea27c436590e72004a4b0223f -->
## Run 2 - issue #1886 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1886
- Read at:      2026-12-14T03:34:50Z
- updatedAt:    2026-12-13T17:18:20Z   (context only - moves on comments and labels)
- Body digest:  00e1329c66aa0371d086246085e7d1711604d0ea4e2df38860785f53fa814449   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3650 of 3650 (cap 16384)

### Body as read
Tier: 2

Parked: scaffold pending the ADR 0014 / plan merge; scope may change

Parent: #1876, Wave 2.3. Originally discovered while preparing ADR PR #1875.

Current disposition: the ADR is being adopted in a fresh Codex-authored PR,
with original AGY/Gemini provenance preserved and a fresh Claude review. This
resolves the ADR bootstrap; it does not supply historical AGY runtime evidence.
Origin: never worked - AGY is not among the writer's supported runtime adapters.

## Outcome

Record a real AGY/Gemini implementation reviewed by a different model using CPP's runtime-derived schema-5 counter-model receipt, preserving artifact binding and fail-closed identity checks. Reuse this issue as the epic's Wave 2.3 child rather than filing a duplicate.

## Observed blocker

PR #1875 head 226c0e1a177fd16cb1e0d4bbe5bec9aa7bfc1d99 has a completed textual design review: https://github.com/cooneycw/claude-power-pack/pull/1875#issuecomment-7078761228 . The author is reported as AGY/Gemini and the reviewer as native Codex. The CI 3980 failure was relayed as counter-model-enrolment missing a reachable receipt. That CI diagnosis is helper-reported; this issue's adapter inspection is independent.

At that head, scripts/counter-model-receipt.py:1603 maps session_id to Claude and thread/rollout to Codex. Its exec-stream discriminator at line 3028 recognizes exactly Codex thread.started, Qwen system/init with qwen_code_version, and OpenCode sessionID events. No selector, decoder or runtime evidence schema exists for AGY. The writer's `write --help` confirms those available sources. docs/agents/counter-model-evidence.md lists the same supported runtime families. This is an unsupported runtime, not a claim that a real AGY export was tested and failed: no AGY evidence export has been inspected yet.

Typed Gemini labels or startup provenance cannot substitute for runtime identity. None of codex-absent, reviewer-unavailable or tier-1-docs-only truthfully describes this completed review. Updating the PR branch alone does not supply the missing receipt.

## Acceptance

- Measure AGY's actual runtime metadata/export contract in an isolated fixture session; identify whether permitted non-transcript metadata can establish complete model and turn provenance. If transcript access is required, obtain the applicable authorization before collecting it.
- Select AGY independently for either role; derive complete implementing model identities and an unambiguous reviewer identity from supported runtime evidence, never caller labels.
- Preserve reviewed-artifact binding to the exact head/patch. An AGY implementer plus an independent Codex reviewer yields a valid ran receipt that real enrolment consumes successfully.
- Self-review/overlap, missing or ambiguous identity, unreadable turns and wrong artifact binding refuse. Retain fixture-only good, bad and unexaminable inputs; demonstrate regression cases red before the fix.
- Existing runtime adapters and historical receipt validation retain their contracts. Update adapter documentation. Full AGY flow parity remains unclaimed until this evidence exists.

## Constraints and dependency

Owner has unparked work slowly: one AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner acceptance and merge of ADR0014 precedes code merges. Kyle stays pinned to CPP v13.0.0. No false skip, hand-written receipt, or disguised runtime is acceptable.

Wave 1.1's metadata probe informs the adapter. Dependency: #1887. The new Codex adoption PR with a fresh different-model receipt replaces the old AGY-authored ADR PR; it does not waive AGY runtime support for receipt-backed flow parity.


<!-- end of body -->
