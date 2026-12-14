<!-- flow-run n=1 id=3247f71cb0124c1eaf583ace0fb39fd4 -->
## Run 1 - issue #1929 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1929
- Read at:      2026-12-14T02:11:36Z
- updatedAt:    2026-12-13T17:18:20Z   (context only - moves on comments and labels)
- Body digest:  abb2f2fd741f20edda34be3488463310c373d9c9aaa05373de46de82142363e7   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1538 of 1538 (cap 16384)

### Body as read
## Purpose

This is the named prerequisite for #1886 (the AGY runtime evidence adapter), and later for #1903 (pi). ADR 0014's generic-first order requires a shared runtime-evidence adapter interface for counter-model receipts before any harness-specific adapter is added.

## Scope: MINIMAL, split on touch

- Extract **only the adapter interface** into a new `lib/counter_model/` package: the contract a harness adapter implements to answer runtime identity, role, artifact location and refusal questions for a receipt.
- Move the existing Claude and Codex readers behind that interface **without changing their behaviour**. Their receipts must be byte-identical before and after on committed fixtures.
- This is **not** a general split of `scripts/counter-model-receipt.py`. That file stays deferred as the highest-risk file (CPP advice R4), and only the interface seam moves.

## Acceptance

- Existing receipts validate identically. A committed before/after comparison over existing fixtures gives identical receipt JSON.
- A committed negative control: an adapter that answers a field it cannot actually observe (for example a fabricated identity) is refused, and a blind anchor that would accept it is shown to miss.
- An adapter that is absent or unavailable reports UNKNOWN, never success.
- #1886 can then be built against this interface alone.

## Scheduling

#1886 is due ready before #1893 and #1894, so this comes first among them.

Owner-shared plan adjustment (2026-11-27), relayed by the fleet master. Refs #1876, #1886.


<!-- end of body -->
