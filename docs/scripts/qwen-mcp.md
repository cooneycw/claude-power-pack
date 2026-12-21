# `qwen-mcp.py`

Key-scoped Qwen Code global MCP registration and drift check over `~/.qwen/settings.json` (#2078 Slice 3).

## Usage

```bash
python3 scripts/qwen-mcp.py --check [--selected auto|yes|no] [--home DIR] [--json] [--quiet]
python3 scripts/qwen-mcp.py --merge [--adopt SERVER ...] [--home DIR] [--spec-json FILE | --server NAME ...] [--json]
```

## Contract

- **Config path:** `~/.qwen/settings.json` (key-scoped under `"mcpServers"`, preserving all unrelated top-level keys such as `"$version"` and all foreign `mcpServers` entries verbatim).
- **Ownership & backups:** Recorded under `~/.qwen/.cpp-managed/mcp-ownership.json` (mode `0600`) with restrictive pre-adoption backups under `~/.qwen/.cpp-managed/backups/` under shared lock `~/.qwen/.cpp-skill-install.lock`.
- **Transport policy (`qwen 0.15.10`):** Accepts `stdio` (`command`, optional `args`/`env`/`cwd`) and Streamable HTTP (`httpUrl`, optional `headers`). Rejects legacy SSE (`url`, `/sse`, `type: sse`) and Antigravity `serverUrl` as `unsupported-transport` (exit `1`).
- **Verdicts & exit codes:**
  - `QWEN_MCP: current` (exit `0`)
  - `QWEN_MCP: absent|stale|hand-edited|unmanaged|unsupported-transport` (exit `1`)
  - Usage error (exit `2`)
  - `QWEN_MCP: unknown` (exit `4`: symlink, non-regular file, invalid JSON, duplicate keys, unreadable/locked)
  - `QWEN_MCP: not-applicable` (exit `5`)
- **Negative control:** `controls/qwen-mcp` (`make qwen-mcp-controls`).
- **Claim boundary:** Static config fidelity only; never probes or claims live MCP server health, and never echoes secret env values, headers, or endpoint URLs.
