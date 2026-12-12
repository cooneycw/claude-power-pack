<!-- flow-run n=1 id=096e78de31d04fc6b6bad1e936898a62 -->
## Run 1 - issue #2068 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2068
- Read at:      2026-12-12T17:26:54Z
- updatedAt:    2026-12-12T16:34:56Z   (context only - moves on comments and labels)
- Body digest:  b88e2ac7e874ec80ecc98cddb200280fa076824c61ca1759bbb9bbd6dd9d71df   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1633 of 1633 (cap 16384)

### Body as read
## Problem

`/agy:ask` and `/agy:code_review` (#2023, merged as 841b6388 via PR #2058) pin Antigravity to **1.5.29** (`lib/agy_run.py:44`, `AGY_PINNED_VERSION = "1.5.29"`), and `check_version` refuses any other version. That's deliberate: the read-only proofs, stream parser and sandbox findings were measured against 1.5.29.

The operator host now runs **agy 1.5.30** (`~/.local/bin/agy --version`, read 2026-12-12 right after the merge). So `/agy:ask` **fails closed** on that host: safe, but unusable.

## Scope

1. **Re-measure on 1.5.30**, under the same live-call cap discipline as #2023 (ask the owner for the cap): the stream shape the parser binds to (init first, result last, terminal tool states, the egress note); the read-only and sandbox behaviour the snapshot guard relies on; the denied-write control.
2. If 1.5.30 is equivalent: move the pin (or allow an explicit, measured set {1.5.29, 1.5.30}) with the evidence committed. If it differs: fix the parser/guards first, each with a red case.
3. **Decide the pin policy** for a CLI that self-updates: an exact pin plus a fast re-measure path (this issue's shape), or a measured allowlist. Never "any version". Record the ruling.
4. A negative control: an unmeasured version (e.g. 1.5.31) is still refused by name.

## Also noted

The host's CPP install predates #2058 (`~/.claude/commands/agy`, `~/.claude/scripts/agy-run.py` absent; host checkout on v15.1.0 / 8182d563), so the commands need a `/cpp:update` before they appear at all. That's the operator's update step, not part of this issue.

Related: #2023, PR #2058, #2060 (login refusal by name), #2055, #2064.


<!-- end of body -->
