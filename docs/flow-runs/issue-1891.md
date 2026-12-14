# Flow run record - issue #1891

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=acd3495c65ad40159e89fb3f0e0cf457 -->
## Run 1

- Run-id:            acd3495c65ad40159e89fb3f0e0cf457
- Run-start:         dc886e7b6617a84eff01daed6e5d72011ad76fdb
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Stage 1b GO (#1891: AGY 2.2 global MCP key-scoped merge, drift, and nonce-backed health)

### Section B evidence
ADR 0014 Wave 2.2 (#1891) requires Option B key-scoped merges into `~/.gemini/config/mcp_config.json` under the CPP coordination lock (`~/.gemini/config/.cpp-skill-install.lock`), preserving foreign registrations and extra top-level keys, enforcing the measured transport policy (`agy 1.5.30`: `stdio` and Streamable HTTP `serverUrl`, rejecting legacy `/sse`), separating static config-current from nonce-backed live health, and extending `scripts/mcp-drift.py` and `scripts/cpp-mcp-state.py` with committed negative controls (`controls/antigravity-mcp`) while avoiding overlap with `#1890`/`#1892`/`#2011`/`#2045`.

### Section C - the approved plan
1. `lib/antigravity_mcp.py` - implement Option B key-scoped AGY MCP merge/check/transport-policy/live-health engine with O_NOFOLLOW confinement, non-blocking regular-file checks, duplicate-key/depth JSON guards, restrictive 0600 file/backup modes, lexical+physical deferral, and separate static drift vs nonce-backed live health.
2. `scripts/mcp-drift.py` - add `--antigravity` check/merge mode delegating to `lib/antigravity_mcp.py`, `#: NEGATIVE-CONTROL: controls/antigravity-mcp`, and authored `#: HOST-SURFACE:` declarations while preserving existing Docker drift and `--scope-check` modes.
3. `scripts/cpp-mcp-state.py` - add `agy-second-opinion` and `agy-playwright` to `STEPS`.
4. `docs/measurements/antigravity-mcp-1891.md` - record sanitized `agy 1.5.30` live stdio + Streamable HTTP nonce-backed measurement, compatible-client legacy `/sse` contrast, and dead-server health-separation proof.
5. `docs/scripts/mcp-drift.md` - document `--antigravity` key-scoped merge, drift verdicts, transport policy, and static-vs-health boundary.
6. `docs/HOST_MANAGED_ARTIFACTS.md` - document Antigravity global MCP configuration and management state under `~/.gemini/config/`.
7. `Makefile` - add `test-antigravity-mcp` and `antigravity-mcp-controls` with `verify-coverage:` markers.
8. `controls/census.md` - update row 49 (`mcp-drift.py`) to register `controls/antigravity-mcp`.
9. `controls/antigravity-mcp/` - add strict negative control (`control.json`, `run-case.py`, constructed blind anchor, 7 cases) exercising `scripts/mcp-drift.py --antigravity` under `PYTHONOPTIMIZE=1`.
10. `tests/test_antigravity_mcp.py` - comprehensive test suite for key-scoped merge, foreign preservation, adopt backups, legacy `/sse` refusal + compatible SSE contrast, symlink/FIFO/corrupt/permission/lock/deferral edge cases, local loopback stdio & Streamable HTTP nonce-backed live health, and CLI integration.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated disposable homes in pytest and controls |
| Harness | not applicable | no `.claude/commands/**` edits in #1891 |
| Driver | not applicable | MCP configuration merge/drift/health library and CLI only; no delegated driver execution |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv and live `agy 1.5.30` probe only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from the cpp root and from another directory (`tests/test_antigravity_mcp.py`) |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | disposable homes, `O_NOFOLLOW` confinement, non-blocking FIFO/symlink refusal, restrictive `0600` modes, lexical+physical deferral, and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=2 id=3e8c0937a4684fcf8cf648383a7a755a -->
## Run 2

- Run-id:            3e8c0937a4684fcf8cf648383a7a755a
- Run-start:         1741d8b8b6e9f29787771c9fd173cba23a0d0c36
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Host Codex Pass 1 review directives (#1891 Run 2 hardening and downstream integration)

### Section B evidence
Host Codex Pass 1 on `1741d8b8` verified the Run 1 implementation and identified 11 concrete Pass 2 findings: full root-to-config `O_NOFOLLOW` confinement, strict endpoint/subprocess-arg privacy redaction, two-phase merge atomicity and structured error handling, strict live-health JSON-RPC validation (`notifications/initialized`, exact `id`, non-`isError`, stdio exit 0), real downstream integration (`.claude/commands/cpp/status.md`, `.claude/commands/cpp/init.md`, `lib/host_update/antigravity.py`, `lib/host_update/host.py`), missing-lock read consistency, post-merge size/depth/`allow_nan=False`/`mcpServers` object validation, transport classification and `unsupported-transport` verdict consistency, fail-closed explicit CLI inputs, strengthened `controls/antigravity-mcp/run-case.py` GOOD assertions, and restrictive backup mode preservation (`existing_mode & 0o600`).

### Section C - the approved plan
1. `lib/antigravity_mcp.py` - enforce root-to-config `O_NOFOLLOW` confinement, withhold endpoint identity and redact subprocess timeout diagnostics, stage/rollback merge atomicity with structured `unknown` error handling, harden live-health JSON-RPC validation, add consistent snapshot re-read when lock is absent, validate serialized output size/depth/non-NaN/`mcpServers` object, enforce strict transport type/hostname agreement and `unsupported-transport` verdict on invalid desired specs, add non-blocking spec-JSON reader, and preserve `existing_mode & 0o600` on adoption backups.
2. `scripts/mcp-drift.py` - reject explicitly empty `--agy-home`, `--agy-spec-json`, `--agy-server`, and `--agy-adopt` (exit 2), read `--agy-spec-json` non-blockingly with `O_NOFOLLOW`/`S_ISREG`, and emit structured JSON + `AGY_MCP: unknown` on invalid spec inputs.
3. `lib/host_update/antigravity.py` - add `mcp_check()` and `mcp_merge()` helper methods on `AntigravityAdapter` delegating to `lib/antigravity_mcp.py`.
4. `lib/host_update/host.py` - add `check_antigravity_mcp()` and `merge_antigravity_mcp()` helpers over `registry(...)` while preserving `HostReport` schema 2 unchanged.
5. `.claude/commands/cpp/status.md` - wire `scripts/mcp-drift.py --antigravity` drift/unknown/not-applicable reporting in the MCP drift section within the existing word budget.
6. `.claude/commands/cpp/init.md` - add `cpp_register_agy_mcp()` inside `CPP_MCP_ROUTINES_BEGIN..END` and invoke it in Section 3c to record real `agy-second-opinion`/`agy-playwright` outcomes via `scripts/cpp-mcp-state.py` within the existing word budget.
7. `controls/antigravity-mcp/run-case.py` - strengthen `PYTHONOPTIMIZE=1`-safe GOOD assertions to verify ownership ledger schema, canonical digests, transport identities, operation, endpoint redaction, and report/disk agreement.
8. `docs/scripts/mcp-drift.md` - update CLI documentation for withheld endpoint redaction and fail-closed explicit inputs.
9. `tests/test_antigravity_mcp.py` - add regression tests for all 11 Pass 1 findings and real downstream handoff execution (`init.md`, `status.md`, `lib/host_update`).

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated disposable homes in pytest and controls |
| Harness | will test | `claude install` (real `init.md` `CPP_MCP_ROUTINES` via `cpp-mcp-state.py` and `status.md` MCP drift check); `codex install` not changed (verified via existing `test_cpp_init_mcp_registration.py`) |
| Driver | not applicable | MCP configuration merge/drift/health library and CLI only; no delegated driver execution |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from repo root and from another directory |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | root-to-config `O_NOFOLLOW`, symlinked home/ancestor refusal, unwritable dirs, FIFO spec/config/lock, restrictive `0400`/`0600` backup modes, and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=3 id=6b9ff34cc71049dbbc91bb9c2f91e54f -->
## Run 3

- Run-id:            6b9ff34cc71049dbbc91bb9c2f91e54f
- Run-start:         0db6cf512e97f7602a5b1e6eebe7abd0fa926f9a
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Host Codex Pass 2 review directives (#1891 Run 3 receipt, run_host, consent, RPC, and redaction fixes)

### Section B evidence
Host Codex Pass 2 on `0db6cf51` confirmed 8 of 11 Pass 1 findings resolved and identified 9 integration and edge-case items for Pass 3 approval: adding `agy-second-opinion`/`agy-playwright` to `scripts/cpp-install-receipt.py`, wiring `AntigravityAdapter.mcp_check()` into `lib/host_update/host.py` `run_host()` (preserving schema 2, skills-only compatibility, and `--defer-surface`), disclosing AGY MCP destinations in `.claude/commands/cpp/init.md` pre-confirmation inventory, tightening live-health JSON-RPC 2.0 / boolean `isError` / exact-boundary nonce matching, retrying unlocked snapshot reads when `lock_present` is observed, explicitly reporting dual ledger+rollback failures, deriving per-server `cpp_register_agy_mcp` receipt outcomes from the requested server's own JSON status, distinguishing AGY registration output so `tests/test_mcp_json_override.py` passes with `agy` on PATH, and redacting all stdio argument values.

### Section C - the approved plan
1. `lib/antigravity_mcp.py` - require `jsonrpc == "2.0"`, boolean `isError is False`, and exact-boundary nonce matching in live health; retry unlocked reads whenever `lock_present` is true in either snapshot; explicitly report combined ledger-commit and rollback failures; withhold all stdio argument values in redaction.
2. `scripts/cpp-install-receipt.py` - register `agy-second-opinion` and `agy-playwright` in `REFERENCES`, `STEP_REFS`, `OPTIONAL_STEPS`/`STEPS`, and `CAPABILITY_OPTIONAL["mcp"]`.
3. `lib/host_update/host.py` - wire `AntigravityAdapter.mcp_check()` into `run_host()` when Antigravity is selected and MCP config/ledger exists or is uninspectable, preserving `HostReport` schema 2, skills-only compatibility, and `--defer-surface`.
4. `.claude/commands/cpp/init.md` - disclose `~/.gemini/config/mcp_config.json`, `~/.gemini/config/.cpp-managed/mcp-ownership.json`, and `~/.gemini/config/.cpp-skill-install.lock` in the pre-confirmation `mcp` consent row; derive per-server `cpp_register_agy_mcp` outcomes from the requested server's JSON status; prefix AGY status lines with `AGY` so `tests/test_mcp_json_override.py` passes with `agy` on PATH; stay within the existing word budget.
5. `controls/antigravity-mcp/anchors/constructed-always-current.py` - update blind anchor stdio redacted endpoint string to match full stdio arg redaction.
6. `controls/antigravity-mcp/control.json` - update blind anchor sha256 to match the updated anchor.
7. `controls/antigravity-mcp/run-case.py` - assert stdio argument values are withheld in GOOD cases under `PYTHONOPTIMIZE=1`.
8. `tests/test_antigravity_mcp.py` - add regression tests for all 9 Pass 2 findings, full Step 7 `cpp-install-receipt.py` persistence (installed/skipped/absent AGY rows), and end-to-end `scripts/cpp-host-update.py` verify/refresh against corrupted `mcp_config.json`.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated disposable homes in pytest and controls |
| Harness | will test | `claude install` (real `init.md` 3c + Step 7 `cpp-install-receipt.py` + `tests/test_mcp_json_override.py` with `agy` on PATH); `codex install` not changed (verified via existing `test_cpp_init_mcp_registration.py`) |
| Driver | not applicable | MCP configuration merge/drift/health library, receipt schema, and updater integration only |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | will test | both `a repository that has adopted a feature's file or record` (installed/skipped AGY MCP rows in `.claude/cpp-install.json`) and `one that has not` (absent AGY MCP rows in `.claude/cpp-install.json`) |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from repo root and from another directory |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | disposable homes, `cpp-host-update.py` verify/refresh with corrupt `mcp_config.json` and `--defer-surface`, lock-present snapshot retry, rollback-failure reporting, stdio arg redaction, and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=4 id=9b3483de26c340bbb3bb6ce63217de22 -->
## Run 4

- Run-id:            9b3483de26c340bbb3bb6ce63217de22
- Run-start:         5ebb975ed1d5cf139c27923f82b9ccb4c6500854
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator Host Codex Pass 3 review directives (#1891 Run 4 schema-2 preflight, OFFERED_STEPS_JSON, multi-block nonce, and full-suite regression fixes)

### Section B evidence
Host Codex Pass 3 on `5ebb975e` confirmed `test_antigravity_mcp.py` 45/45, `test_mcp_json_override.py` 33/33 with stub AGY, and 7/7 strict controls PASS, and identified 6 remaining items for Pass 4 approval: preflighting `AntigravityAdapter.mcp_check()` before skills mutation on `refresh` to preserve schema-2 invariants, including `agy-second-opinion`/`agy-playwright` in `OFFERED_STEPS_JSON` in `init.md` whenever `mcp` is selected, reconciling multi-block and contradictory nonces across all content blocks in `lib/antigravity_mcp.py`, updating `tests/test_cpp_capability_plan.py` MCP optional inventory, syncing `controls/cpp-host-install-receipt` blind anchor + sha256, and staging `lib/antigravity_mcp.py` (plus lazy imports) for synthetic host-update fixtures (`controls/claude-host-links`, `controls/cpp-update-host-refresh`, `tests/test_host_update_adapters.py`).

### Section C - the approved plan
1. `lib/antigravity_mcp.py` - collect and reconcile all nonce tokens across all response content blocks (accepting multi-block intro + matching explicit nonce; refusing contradictory nonces on stdio and HTTP).
2. `lib/host_update/antigravity.py` - lazy-import `lib.antigravity_mcp` inside `mcp_check()` and `mcp_merge()` (with `TYPE_CHECKING` guard) so synthetic fixtures remain import-safe.
3. `lib/host_update/host.py` - preflight `AntigravityAdapter.mcp_check(selected=False)` before mutating skills on `refresh` (and emit schema-2 valid `action="not-attempted"`/`"refused"`/`"failed"`, never `refreshed/unknown/4`), and move `AgyMcpReport` import under `TYPE_CHECKING`.
4. `.claude/commands/cpp/init.md` - ensure `OFFERED_STEPS_JSON` includes `agy-second-opinion` and `agy-playwright` whenever the `mcp` capability is selected (both in documentation and in `# CPP_MCP_RECEIPT_MERGE_BEGIN..END`) within the existing word budget.
5. `tests/test_cpp_capability_plan.py` - update `OPTIONAL_CONTENTS["mcp"]` to include `agy-second-opinion` and `agy-playwright`.
6. `controls/cpp-host-install-receipt/anchors/assume-host-written.py` - mirror the AGY receipt definitions from `scripts/cpp-install-receipt.py` while preserving the intended blind `host_ci_results`.
7. `controls/cpp-host-install-receipt/control.json` - update the constructed anchor sha256.
8. `controls/claude-host-links/run-case.py` - include `lib/antigravity_mcp.py` in the synthetic source fixture inputs.
9. `controls/cpp-update-host-refresh/run-case.py` - include `lib/antigravity_mcp.py` in the synthetic source fixture inputs.
10. `tests/test_host_update_adapters.py` - include `lib/antigravity_mcp.py` in the adapter source template copy list.
11. `tests/test_antigravity_mcp.py` - add end-to-end tests for corrupt `mcp_config.json` + missing `boot/SKILL.md` refresh, real `init.md` Step 3c -> Step 7 receipt using `cpp-install-receipt.py plan` for `OFFERED_STEPS_JSON`, and multi-block + contradictory nonce shapes on stdio and HTTP.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated disposable homes in pytest and controls |
| Harness | will test | `claude install` (real `init.md` Step 3c -> Step 7 receipt persistence with `OFFERED_STEPS_JSON` from `cpp-install-receipt.py plan`); `codex install` not changed (verified via existing `test_cpp_init_mcp_registration.py`) |
| Driver | not applicable | MCP configuration, receipt schema, and updater integration only |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | will test | both `a repository that has adopted a feature's file or record` (installed/skipped AGY rows via Step 3c -> Step 7) and `one that has not` (unselected/absent AGY receipt) |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from repo root and from another directory |
| Gate target | not covered | full `flow-finish-gate.sh` held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | disposable homes, corrupt `mcp_config.json` + missing `boot/SKILL.md` preflight refresh, synthetic fixture controls (`claude-host-links`, `cpp-update-host-refresh`), and `check-host-account-paths.py` |
| Tool discovery | not applicable | no external tool discovery changed |
