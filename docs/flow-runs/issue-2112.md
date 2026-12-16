# Flow run record - issue #2112

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=098dd24c64b14ad19dc4e4198ae0b98c -->
## Run 1

- Run-id:            098dd24c64b14ad19dc4e4198ae0b98c
- Run-start:         2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Issue:             #2112
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner, adding #2112 to v16.0.1, relayed by the fleet orchestrator (kyle-cli-helper_v4)
- Recorded at:       2026-12-16T13:18:31Z

### Section B evidence
none - at the base, lib/antigravity_mcp.py parses a 0-byte or whitespace-only mcp_config.json as JSON and reports invalid JSON (exit 4).

### Section C - the approved plan
1. `lib/antigravity_mcp.py` - a 0-byte or JSON-whitespace-only mcp_config.json reads as absent in both check and merge; any other content is still parsed, so truncated JSON stays exit 4
2. `tests/test_agy_mcp_empty_config.py` - hermetic case table through the real mcp-drift CLI (absent, 0 bytes, whitespace, {}, valid, invalid; unselected and --agy-select), merge into an empty file, invalid JSON never overwritten
3. `controls/antigravity-mcp/run-case.py` - merge-into-empty and invalid-json scenarios with their postconditions
4. `controls/antigravity-mcp/control.json` - register good-merge-into-empty-config and unknown-invalid-json
5. `docs/scripts/mcp-drift.md` - the empty-config verdicts
6. `docs/ANTIGRAVITY_SETUP.md` - empty is "no MCP configured"; what was and was not confirmed about the AGY CLI creating the file

Scope: small. Risk: widening what counts as empty could blind the invalid-JSON check; only JSON whitespace counts as empty, and a committed unknown-invalid-json case keeps truncated JSON at exit 4.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree; main checkout not covered (no install path changes) |
| Harness | not applicable - no claude install or codex install change; the AGY MCP config check is exercised through the real mcp-drift CLI with a private HOME |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - no lock or coordination changes |
| CI provider | not covered - local checks only until PR CI |
| Project state | not applicable - no project-adopted file or record; the host-level mcp_config.json states (absent, 0 bytes, whitespace, {}, valid, invalid) are the case table |
| Toolchain version | will test - the host's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | not applicable - no history reads |
| Run location | will test - invoked from the CPP root; from another directory not covered |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - no mode handling changes |
| Home and temporary paths | will test - private HOME per case |
| Tool discovery | not applicable - no PATH lookups |
| CI environment | not covered - local checks only until PR CI |
