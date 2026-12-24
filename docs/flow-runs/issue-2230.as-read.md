<!-- flow-run n=1 id=631babe4605841069a8d8b79890f9906 -->
## Run 1 - issue #2230 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2230
- Read at:      2026-12-24T16:14:05Z
- updatedAt:    2026-12-24T12:17:34Z   (context only - moves on comments and labels)
- Body digest:  bbcc2729b853bd10990377b12ae082395d594fc0821914e719986b99ad825225   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1799 of 1799 (cap 16384)

### Body as read
## Problem

#2220 makes `agy-run` warn, not refuse, on an unmeasured agy version, and records `agy_version` plus `agy_version_measured` in the run **packet**. The counter-model **receipt** for an agy review does not carry them: agy evidence is built from agy's own transcript (`lib/counter_model/agy.py`), which records no CLI version, and the receipt writer has no packet input. Only the delegated qwen-code and opencode evidence carries `harness_version`, derived from the harness's own stream or database.

So #2220's stated audit path ("a receipt consumer that requires a measured version can still check the recorded version itself") does not exist for agy reviews. After a run, nothing durable in the repository says which agy version produced a committed review receipt, or whether it was measured.

## Fix

- Give the receipt writer a bound input for the reviewer CLI version and measured flag (from the validated agy-run packet), and record both in agy review receipts.
- Bind them in the validator (`_validate_role_adapter_evidence` and the agy adapter), so a receipt cannot claim a version the packet did not carry.
- Decide the Claude side as well: whether native Claude review receipts should carry the CLI version in a validated field rather than only in prose.

This touches the frozen receipt surface (schema and validator), which is why it was kept out of #2220.

## Acceptance

- An agy review run against a stub reporting `9.9.9` produces a receipt that records `9.9.9` and `measured: false`; `counter-model-receipt.py validate` accepts it and rejects a receipt whose version disagrees with its packet.
- Existing receipts stay valid (the field is optional for receipts written before this change).

Blocked by #2220. Found by the #2220 review, claude-complete wave, 2026-12-24.


<!-- end of body -->
