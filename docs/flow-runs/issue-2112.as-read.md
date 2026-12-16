<!-- flow-run n=1 id=098dd24c64b14ad19dc4e4198ae0b98c -->
## Run 1 - issue #2112 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2112
- Read at:      2026-12-16T13:18:13Z
- updatedAt:    2026-12-16T10:49:08Z   (context only - moves on comments and labels)
- Body digest:  7ec67cd42a3189e18856b10c599848e03022fcecb0152d51046dea2ff4d45339   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2031 of 2031 (cap 16384)

### Body as read
`scripts/mcp-drift.py --antigravity` reports **exit 4 ("invalid JSON")** when `~/.gemini/config/mcp_config.json` exists but is **empty (0 bytes)**. `/cpp:update` then lists it under "reserved items for manual follow-up", even though nothing is actually wrong: AGY simply has no MCP servers configured.

Observed on the owner's host (2026-12-15):
- In the morning the file was a 0-byte stub dated Nov 21. It made `mcp-drift.py --antigravity` exit 4 and blocked the AGY skill refresh. It was deleted, after which the check reported `AGY_MCP: not-applicable (exit 5)`, the same as `qwen-mcp.py`. Initialising it to `{}` instead made AGY MCP report `absent`.
- Later the same day a `/cpp:update` run reported exit 4 again ("invalid/empty JSON"). So the empty file came back. The likely cause is the AGY CLI creating an empty `mcp_config.json` on startup. This still needs confirming.

Why it matters:
- Every update now raises a manual follow-up item that the operator can't fix permanently, because deleting the file doesn't stick.
- Under the selective-install rule (#2110), "AGY installed, no MCP configured" is a normal, supported state and should not be reported as an error.

Needed (red first):
- Treat a 0-byte or whitespace-only `mcp_config.json` as "no MCP configured": the same verdict as an absent file, exit 5 / not-applicable, or `absent` if MCP was selected. Never exit 4.
- Genuinely invalid JSON (for example `{"mcpServers":`) must still exit 4. That is the committed BAD case, so the instrument doesn't go blind.
- If CPP writes an AGY MCP entry into an empty file, it must write valid JSON and preserve nothing else, since there is nothing to preserve.
- Confirm whether the AGY CLI recreates the file, and document that in the AGY adapter notes.
- Cases: absent, 0 bytes, whitespace only, `{}`, valid with servers, invalid. Each has an expected exit, run hermetically with a temporary HOME.

Proposed for v16.0.1 alongside #2111, which reworks how `/cpp:init` and `/cpp:update` handle AGY being present or absent.


<!-- end of body -->
