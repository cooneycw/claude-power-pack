<!-- flow-run n=1 id=3c39623acefe48eb8355c6780189fdc2 -->
## Run 1 - issue #2072 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2072
- Read at:      2026-12-13T10:31:35Z
- updatedAt:    2026-12-12T23:41:19Z   (context only - moves on comments and labels)
- Body digest:  9509aef023187920d14ffe5382bd70577d905d18519c98f04d151c89805622e5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3127 of 3127 (cap 16384)

### Body as read
## Problem

A native Codex session can register as a `/flow:wave` worker on the host, but nothing tells it when new mail arrives. In practice it reads its mailbox only when it happens to look. Assignments, gate rulings and merge authorizations can sit unread for hours.

Observed in a live wave (2026-12-12): four native Codex workers were registered on one host.
- Three acknowledged their assignments within minutes, while they were actively checking.
- After that, none of them sent a Step-3 plan for 2+ hours.
- One never read its assignment at all.
- The registry showed every Codex role as `watch=never armed`.
- The only way they were reached was a human nudging each session.

There are two separate gaps:

1. **No orchestrator-to-Codex notify route.** For a native Codex worker, the wave guidance (after #1560) says: persist in the durable mailbox, then "notify the registry-held thread with an available native tool". A Claude orchestrator has no such tool. `SendMessage` reaches Claude session sockets, not a Codex thread id. So for a Claude orchestrator, the durable mailbox is the only lane, and it is passive.
2. **Idle self-wake is unmeasured for a host Codex session.** A Claude worker wakes because a session-owned background `flow-wave-mailbox.sh watch` exits and the harness re-invokes it (#868, #1228). Whether the Codex CLI re-invokes an idle session when a background process it started ends has never been measured on the host. #1560 records only that shell watcher state is not native delivery evidence.

## Scope

- Measure gap 2 live on the pinned Codex version.
  - Positive arm: an idle Codex session with its own armed watch receives mail and takes a turn without human input.
  - Negative arm: the same setup with no watch must NOT take a turn.
  - Record the measured wake latency or the failure.
- If self-wake works: the Codex wave brief and the generated Codex skills arm the watch on register and re-arm it after every wake, the same contract as Claude. The roster's `watch=` column counts a qualifying Codex holder.
- If it does not: give the orchestrator a real notify route (whatever native Codex mechanism exists), or document a bounded polling contract. That contract would say how often the worker must check, plus a roster flag that names a missed check and a stated deadline before the orchestrator escalates to a human.
- Either way, `/flow:wave` must not present a Codex worker as reachable when only the passive mailbox exists. A send's `success`/`sent` is not delivery.

## Related

- Kyle cooneycw/kyle#2098 (native Codex sessions in Kyle containers stop hearing mail after a lost idle report) and cooneycw/kyle#1904 (closed: Codex self-wake via the container substrate). These are the container-substrate version of this gap. The owner's ordering is Kyle first; this issue is the host/CPP side and should share their design rather than diverge.
- #2057: the same delivery-route question for Antigravity sessions as wave workers.
- #1560 (closed): the documentation split between Claude shell watch state and native transport.
- #871: the evergreen messaging-assumptions check.


<!-- end of body -->
