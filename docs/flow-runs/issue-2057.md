# Flow run record - issue #2057

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=b711778f0df3451a8c01d11c29ac6d9f -->
## Run 1

- Run-id:            b711778f0df3451a8c01d11c29ac6d9f
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue:             #2057
- Base SHA:          2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator-authorized wave implementation (Pass 1)
- Recorded at:       2026-12-14T05:15:00Z

### Section B evidence
- `scripts/flow-driver-capability.sh` declares only `flow:auto`, `codex:auto`, `qwen:auto`, `gemma:auto` (no `agy` entry).
- `scripts/flow-wave-registry.sh` and `scripts/flow-wave-mailbox.sh` support Claude UDS sockets and Codex `CODEX_THREAD_ID`/`codex queue` (#2072), with no `ANTIGRAVITY_CONVERSATION_ID` identity, `agy:<id>` self-derivation, or AGY wake/notify route.
- Live measurement on `agy 1.5.30` (2026-12-14) confirmed: `ANTIGRAVITY_CONVERSATION_ID` is exported, no external `agy queue`/`send` CLI or `ConversationService` send RPC exists, backgrounded `flow-wave-mailbox.sh watch --peek` wakes an idle AGY session on task completion (< 1 s after mail arrival), and `docker version` runs directly (`29.10.1`, exit 0).

### Section C - the approved plan
1. `docs/measurements/flow-wave/issue-2057-agy-wake.md` - version-stamped measurement of `agy 1.5.30` identity, wake/notify surfaces, capability probes, and negative controls.
2. `scripts/flow-driver-capability.sh` - add canonical `agy` driver (`scope=general`, `web=yes`, `container=yes`, `meta=yes`, aliases `agy`, `/agy`, `agy:auto`, `/agy:auto`, `antigravity`).
3. `scripts/flow-wave-registry.sh` - capture `ANTIGRAVITY_CONVERSATION_ID` (`FLOW_WAVE_AGY_CONVERSATION`), self-derive `agy:<id>` when no Claude socket matches, resolve long-lived `agy` ancestor PID and conversation session identity, accept/reconcile opaque `agy:<token>` addresses in `--socket` and `verify --from`, and render `wake=agy-watch` / `wake=PASSIVE(agy, ...)` (counted in `FLOW_WAVE_WATCH_UNARMED`) in `list` text and JSON.
4. `scripts/flow-wave-mailbox.sh` - detect registered AGY recipients on `send` (`FLOW_MAILBOX_NOTIFY=agy-passive` / `not-live` with `FLOW_MAILBOX_NOTIFY_THREAD=agy:<id>`), never claiming delivery; refuse `watch --consume` inside AGY (exit 11) while allowing `watch --peek` + explicit `ack`.
5. `.claude/commands/flow/register.md` - document the AGY delivery route, opaque `agy:<conversation-id>` token, `watch --peek` + explicit `ack`, AGY-peer `send_message`, and bounded human-relay fallback within the existing word budget.
6. `.claude/commands/flow/wave.md` - document AGY worker routing, `wake=agy-watch`/`wake=PASSIVE`, `FLOW_MAILBOX_NOTIFY=agy-passive`, and `flow-driver-capability.sh check agy` within the existing word budget.
7. `docs/scripts/flow-wave-mailbox.md` - document AGY notify state and AGY `watch --consume` refusal.
8. `docs/scripts/flow-wave-registry.md` - document `FLOW_WAVE_AGY_CONVERSATION`, `agy:<id>` self-derivation, and `wake=agy-watch`/`wake=PASSIVE`.
9. `docs/scripts/flow-driver-capability.md` - document the `agy` driver entry.
10. `tests/conftest.py` - unset `ANTIGRAVITY_CONVERSATION_ID` in `isolate_flow_wave_lineage` so host AGY sessions do not leak into unrelated wave tests.
11. `tests/test_driver_capability.py` - include `agy` in the declared driver list and assert `agy` capabilities and aliases.
12. `tests/test_agy_wave_worker.py` - end-to-end and unit tests covering `agy` capability checks, registration, `verify --from agy:<id>`, takeover clearing, roster wake-route rendering, `send` notify states, `watch --consume` refusal vs `watch --peek`, and negative control proving unread mail stays unconfirmed until explicit `ack`.
13. `controls/antigravity-skill-build/codex-baseline.json` - attribute the input delta for updated wave scripts and command docs via `attribute-input-delta.py`.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | not applicable - wave registry/mailbox live outside any checkout |
| Harness | will test - Claude install and Codex install alongside AGY (`ANTIGRAVITY_CONVERSATION_ID`) environments isolated and exercised in automated tests plus live `agy 1.5.30` measurement |
| Driver | will test - `/flow:auto` and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`) alongside `agy` in `flow-driver-capability.sh` |
| Coordination | not covered - host-local wave route; container substrate belongs to Kyle |
| CI provider | not applicable |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not: waves with AGY roles and waves with no AGY roles |
| Toolchain version | not covered - measured on `agy 1.5.30`; automated tests isolate harness env |
| Clone shape | not applicable |
| Run location | not applicable |
| Gate target | not applicable |
| Wave role state | will test - a fresh role and a released role returning to work: fresh, verified, armed, passive, released, stale, and re-registered AGY roles |
