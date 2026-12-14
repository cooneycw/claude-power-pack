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
