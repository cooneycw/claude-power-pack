# Flow run record - issue #2072

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=3c39623acefe48eb8355c6780189fdc2 -->
## Run 1

- Run-id:            3c39623acefe48eb8355c6780189fdc2
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue:             #2072
- Base SHA:          da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (cooneycw), "approved" in the /flow:auto session
- Recorded at:       2026-12-13T00:00:00Z

### Section B evidence
commits since 2026-12-12T21:47Z touching scripts/flow-wave-mailbox.sh, scripts/flow-wave-registry.sh, .claude/commands/flow/register.md, .claude/commands/flow/wave.md: none.
merged PRs since filing: #2044 #2046 #2047 #2049 #2050 #2053 #2054 #2058 #2059 #2069 #2070 (none wave delivery).
duplicate/superseding: #1560 (closed predecessor), #2057 (agy sibling, open), #871 (evergreen), kyle#2098 (open, container), kyle#1904 (closed, container).

### Section C - the approved plan
Phase 1: live measurement (codex-cli 0.177.4, gpt-6.3-astra medium, throwaway tmux + scratch wave): A+ idle session with its own background watch receives mail; A- no watch; B+ `codex queue --thread` from a Claude shell to an idle TUI (--resume only if plain fails); B- queue to a different thread.

Phase 2 (content depends on Phase 1):
1. `docs/measurements/flow-wave/issue-2072-codex-wake.md` - raw arm results, latencies, pins, negative controls.
2. `scripts/flow-wave-registry.sh` - capture CODEX_THREAD_ID at register; roster shows a Codex role's wake route (codex-queue | passive); passive Codex role counts as not reachable.
3. `scripts/flow-wave-mailbox.sh` - send to a Codex-thread role runs `codex queue`, reports notify=queued (never delivered), failure is an error; or watch counting / polling contract per Phase 1.
4. `.claude/commands/flow/register.md` - rewrite native Codex procedure around the measured route.
5. `.claude/commands/flow/wave.md` - same for setup and hazards; never present Codex worker reachable on mailbox alone.
6. `tests/test_flow_wave_registry.py` - roster wake-route column tests, red case passive Codex role reads unreachable.
7. `tests/test_flow_wave_mailbox.py` - notify-on-send with stub codex; red case failed queue never reported as sent.
8. `docs/scripts/flow-wave-mailbox.md` - document the behaviour.

Scope: 8 files, ~300-500 lines, Medium.
Risks: (a) --resume may create a second writer on the thread (not adopted without owner ruling); (b) codex queue may not cross container boundaries - host workers only; (c) Phase 1 outcome may switch Phase 2 to the polling-contract variant (same files).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | not applicable - wave registry/mailbox live outside any checkout |
| Harness | will test - Claude install and Codex install: Codex role (CODEX_THREAD_ID present) and Claude role (absent) both covered in registry/mailbox tests; live Codex measured in Phase 1 |
| Driver | not applicable - delivery route, not the implementing driver |
| Coordination | not covered - Kyle containers keep their substrate route (kyle#2098); host-only |
| CI provider | not applicable |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not: a wave whose roles carry no codex thread renders exactly as before |
| Toolchain version | not covered - measured on codex-cli 0.177.4 only; tests stub the codex binary |
| Clone shape | not applicable |
| Run location | not applicable |
| Gate target | not applicable |
| Wave role state | will test - a fresh role and a released role returning to work: re-register keeps/clears the captured codex thread with the session |
