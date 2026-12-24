# Flow run record - issue #2163

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=d9001784e36143a09224fcfb0e1b5dc7 -->
## Run 1

- Run-id:            d9001784e36143a09224fcfb0e1b5dc7
- Run-start:         9cc99f555bf1274ffcb50e6d72afc636051e3db7
# Plan for Issue #2163 (approved via orchestrator outbox rev 26, GATE: GO-WITH-CONDITIONS #2163)

## Summary
Fix `collect_unregistered_claims` in `scripts/flow-wave-registry.sh` so live unregistered worktree claims from shared-server sibling sessions (AGY conversations and Codex threads sharing one host PID) are never hidden by bare PID matching, registered Codex threads account for their own claims via `codex_thread`, and the absent-session sentinel `"-"` never matches as a session ID.

## RED Evidence on 9cc99f55 (disposable /tmp registry and repo, before edits)
- Step 1: Registered AGY `worker-a` (`session=agy:sibling-one`, `agy_conversation=sibling-one`, `pid=55555`, `host=repro-host`) with real absolute `--repo`.
- Step 2: Locked linked worktree `issue-42` with `session=agy:sibling-two`, different live `pid=66666`: human roster printed `(claim) ... issue=42 pid=66666`, JSON `unregistered_claims` had 1 entry, `FLOW_WAVE_CLAIM_SCAN_SKIPPED=0`.
- Step 3 (RED): Recreated lock with `session=agy:sibling-two`, SAME live `pid=55555`: human `(claim)` row vanished, JSON `unregistered_claims` was ABSENT, `FLOW_WAVE_CLAIM_SCAN_SKIPPED=0`.
- Step 4a (RED, Codex sibling): Registered Codex `codex-a` (`CODEX_THREAD_ID=codex-thread-one`, `--driver codex:auto`, `pid=77777` -> `session=-`, `codex_thread=codex-thread-one`); sibling lock (`pid=77777`, `session=codex-thread-two`) vanished (`unregistered_claims` ABSENT).
- Step 4b (RED, Codex exact match): Own lock (`pid=88888`, `session=codex-thread-one`) duplicated in `unregistered_claims` because `collect_unregistered_claims` ignored `.codex_thread`.
- Step 4c (RED, sentinel): `known_sessions` collected literal `"-"` from live entries with `session="-"`, hiding unrelated `session=-` claims on different PIDs.
- RED pytest run on unedited 9cc99f55 (`tests/test_flow_wave_registry_shared_pid_claims.py`): 8 failed, 3 passed.

### Section C
1. `scripts/flow-wave-registry.sh` - replace flat `known_pids`/`known_sessions` lookup in `collect_unregistered_claims` with per-entry `claim_accounted_for_by_entry` implementing the 3-arm identity rule (AGY exact `agy:<conv>`, Codex exact `codex_thread`/legacy session without PID fallback, dedicated-process exact session when both non-`-` else same-host PID fallback; `"-"` never matches as a session).
2. `codex/skills/flow-cleanup/scripts/flow-wave-registry.sh` - resync bundled mirror via `scripts/codex-skill-sync.py`.
3. `codex/skills/flow-cleanup/scripts/SHA256SUMS` - resync mirror checksum manifest via `scripts/codex-skill-sync.py`.
4. `codex/skills/flow-register/scripts/flow-wave-registry.sh` - resync bundled mirror via `scripts/codex-skill-sync.py`.
5. `codex/skills/flow-register/scripts/SHA256SUMS` - resync mirror checksum manifest via `scripts/codex-skill-sync.py`.
6. `codex/skills/flow-wave/scripts/flow-wave-registry.sh` - resync bundled mirror via `scripts/codex-skill-sync.py`.
7. `codex/skills/flow-wave/scripts/SHA256SUMS` - resync mirror checksum manifest via `scripts/codex-skill-sync.py`.
8. `tests/test_flow_wave_registry_shared_pid_claims.py` - disposable-registry/disposable-repo test suite using real `scripts/flow-worktree-claim.sh` for AGY and Codex lock creation and asserting human + `--json` rosters + `FLOW_WAVE_CLAIM_SCAN_SKIPPED=0` on every case.
9. `controls/antigravity-skill-build/codex-baseline.json` - branch-local standalone commit for review, cleanly re-derived in fresh `umask 022` clone at serialized queue turn (`#2211 -> #2208 -> #2196 -> #2163`).

### Lanes for this change
| Lane | Disposition | Values / Reason |
|---|---|---|
| Checkout | will test | main checkout / linked worktree |
| Harness | will test | Claude install / Codex install |
| Driver | not applicable | `collect_unregistered_claims` runs inside `flow-wave-registry.sh list` independent of lifecycle driver routing; AGY, Codex, and Claude registration records are tested directly |
| Coordination | not applicable | Offline local registry reconciliation only; Kyle fleet is not invoked |
| CI provider | not applicable | Registry list does not read CI providers |
| Project state | will test | a repository that has adopted a feature's file or record / one that has not |
| Toolchain version | not applicable | Pure bash + jq + git registry helper; no Python uv version matrix |
| Clone shape | will test | a full clone with all refs / depth-1 / depth-1 with filter=tree:0 |
| Run location | will test | invoked from the CPP root / from another directory |
| Gate target | not applicable | Runs against disposable local git repositories, not consumer toolchains |
| Wave role state | will test | a fresh role / a released role returning to work |
| CI shape identity | not covered | non-root local only (`CI_SHAPE_ROOT` requires real uid 0 image run) |
| Source permissions | will test | ordinary umask / umask 000 / umask 0002 |
| Home and temporary paths | will test | ordinary HOME / private HOME; direct TMPDIR / symlink TMPDIR |
| Tool discovery | not applicable | Uses system bash/jq/git; no staged-tool discovery path modified |
| CI environment | will test | CI unset / CI=true |

### Readers of changed output
- Reader: `scripts/flow-wave-registry.sh` (`emit_claim_rows`, human `list` overlap loop, and `--json` `unregistered_claims` serializer)
- Reader: `tests/test_flow_wave_registry.py` (`TestUnregisteredClaimReconciliation`)
- Reader: `tests/test_flow_driver_retirement.py` (`unregistered_claims` sibling-array contract)
- Reader: `codex/skills/flow-cleanup/scripts/flow-wave-registry.sh`, `codex/skills/flow-register/scripts/flow-wave-registry.sh`, `codex/skills/flow-wave/scripts/flow-wave-registry.sh`, and their `SHA256SUMS` (`scripts/codex-skill-sync.py --check`, `controls/antigravity-skill-build`)
- Reader: `controls/flow-wave-registry`, `controls/flow-wave-registry-observed`, `controls/flow-wave-registry-malformed`, `controls/flow-wave-registry-takeover`, `controls/flow-wave-reregister-work`
