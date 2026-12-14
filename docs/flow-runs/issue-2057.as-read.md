<!-- flow-run n=1 id=b711778f0df3451a8c01d11c29ac6d9f -->
## Run 1 - issue #2057 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2057
- Read at:      2026-12-14T05:13:32Z
- updatedAt:    2026-12-13T17:18:21Z   (context only - moves on comments and labels)
- Body digest:  16acf5381b601188afa3c3f3f713462917aa3842ed1d2fb60bd616452b1e27c9   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3177 of 3177 (cap 16384)

### Body as read
## Problem

An Antigravity (AGY) session cannot take part in a CPP flow wave or run the `/flow:auto` lifecycle. Even once its commands are packaged (#2056), the wave protocol assumes Claude Code delivery mechanics:

- **Wake**: a worker learns of mail through a session-owned background `flow-wave-mailbox.sh watch` whose exit re-invokes the Claude session (#868, #1228). AGY's equivalent, if any, is unmeasured.
- **Fast path**: orchestrator-to-worker `SendMessage` over Claude session sockets. AGY has no equivalent today.
- **Driver fence**: `flow-driver-capability.sh` knows `flow:auto`, `codex:auto`, `qwen:auto` and `gemma:auto`; it has no AGY entry, so routing can't see what an AGY worker can or cannot take (#783).
- **Gate/receipt plumbing**: counter-model receipts need the AGY runtime evidence adapter (#1886); completion receipts (#1658) need a writer AGY can run.

CPP already documents a **native route** for Codex workers (#1560): durable mailbox records, notify through an available native tool, require a matching acknowledgement, bounded wait, no indefinite polling. AGY needs the same, measured rather than assumed.

## Scope

1. **Measure AGY's session surfaces**: can an AGY session be woken by an external event (a hook, a CLI resume, a file watch), or does it only poll? Record version-stamped evidence, the way register.md stamps Claude harness behaviour.
2. **AGY delivery route** in `/flow:register` and `/flow:wave`: mailbox-first, with whatever wake or notify path step 1 proves; if none, the explicit bounded-poll or human-relay fallback, stated as such.
3. **`flow-driver-capability.sh`**: an `agy` driver entry with its real capability fence (implementation, research, web, container, meta), so `check` answers for it.
4. **Registration and verification**: `flow-wave-registry.sh` accepts an AGY-transport address token (opaque, as #675 requires), and `verify` reconciles it.
5. **Lifecycle**: `/flow:auto` runnable in AGY end-to-end on a throwaway issue: worktree, plan, the Step-3 stop, finish gate, PR. Steps that need a Claude-only tool get an AGY mapping or an explicit "not on AGY" refusal.
6. **Receipts**: completion receipts (#1658) and the counter-model receipt (via #1886) writable from AGY.

## Acceptance

- [ ] Version-stamped measurement of AGY wake/notify capability (positive or negative), committed.
- [ ] An AGY worker registers in a test wave, receives an assignment, acknowledges it, and the orchestrator's roster shows the verified address. A negative control: an assignment the worker never read is visible as unconfirmed, never as delivered.
- [ ] `flow-driver-capability.sh check agy --needs <x>` returns the measured fit or mismatch.
- [ ] One full `/flow:auto` run on AGY to a PR (draft is fine) on a disposable issue, with the Step-3 gate honoured.
- [ ] Docs (#1894) describe the AGY worker path and its limits.

## Dependencies

#2056 (commands as AGY skills), #1886 (AGY runtime evidence adapter), #1889 (updater). Epic: #1876. Pattern to follow: the Codex native route (#1560).

Found while orchestrating the 2026-12-12 cicd wave: the owner asked whether AGY sessions could use `/flow:register` as wave workers.


<!-- end of body -->
