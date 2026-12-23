<!-- flow-run n=1 id=9776c550e2674dca9a7876f17b1b0f5e -->
## Run 1 - issue #2197 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2197
- Read at:      2026-12-23T05:39:28Z
- updatedAt:    2026-12-22T21:45:55Z   (context only - moves on comments and labels)
- Body digest:  0782e5467d26860b6df8f29d5652e65c6644a494010005ffb5232f16fe9bb161   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1567 of 1567 (cap 16384)

### Body as read
## Finding (from a review, not yet reproduced)

The Antigravity second review of #2170 (claude-complete wave, 2026-12-22, head 0618c713, advisory and unattested provenance) reported **[HIGH]**: live receipts with **full** scope never verify `tree_observation.default_ref` or `tree_observation.merge_base`. #2170 adds those observation checks for **partial** scopes only. Full scope keeps main's existing delta-scope checks (`scripts/counter-model-receipt.py`, the #2137 verifier around lines 2758-2902 on c76d91ec, covers `reviewed_artifact`).

worker-03 confirmed the gap by reading the code, but has not reproduced it with a crafted receipt.

## Why it matters

A full-scope receipt could record a `tree_observation` that names a default branch or merge-base other than the one the review actually ran against, and still validate as live.

## Work

1. **Reproduce first:** a red-first test with a full-scope receipt whose `tree_observation.default_ref` or `merge_base` disagrees with the authoritative default branch and merge-base. Show it validates on main. If it does not reproduce, close this issue with that evidence.
2. Extend the live verification to full scope, reusing #2170's partial-scope observation checks.
3. Re-run the receipt census over every committed receipt, and list any receipt whose verdict changes (expected: none, or each one explained).

Security-class: needs the counter-model second reviewer (agy) as well as Codex.

Found during #2170. Lane: `scripts/counter-model-receipt.py` plus its tests and controls. Sequence after #2170 merges.


<!-- end of body -->
