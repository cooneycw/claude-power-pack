# Qwen Code (0.15.10) MCP Registration and Transport Policy Measurement (#2078)

- **Date:** 2026-12-14
- **Observed CLI version:** `qwen 0.15.10`
- **Isolation:** Disposable `mktemp -d` `HOME`; real `~/.qwen/settings.json` untouched, zero credentials or network calls used, zero background listeners left running.

## 1. Measured `qwen 0.15.10` User MCP Config Contract

Running `qwen mcp add --scope user --transport <stdio|http|sse>` against a clean disposable `HOME` produced:

- **Config path:** `~/.qwen/settings.json`
- **CLI flags:** `qwen mcp add --scope user --transport <stdio|sse|http> [-e KEY=value] [-H "Header: val"] <name> <commandOrUrl> [args...]`
- **JSON schema:**
  - Top-level JSON object containing `"mcpServers"` (mapping server name to spec object) alongside unrelated user settings such as `"$version": 4`, auth, model, and telemetry settings.
  - Stdio entry (`--transport stdio`): `{"command": "<exe>", "args": ["..."]}` (optional `"env"` mapping of string key/values, `"cwd"`, `"timeout"`, `"trust"`, `"description"`, `"includeTools"`, `"excludeTools"`).
  - Streamable HTTP entry (`--transport http`): `{"httpUrl": "http://127.0.0.1:<port>/mcp", "headers": {"...": "..."}}` (optional `"timeout"`, `"trust"`, `"description"`, `"includeTools"`, `"excludeTools"`). Note that `qwen 0.15.10` uses `"httpUrl"` for Streamable HTTP.
  - Legacy SSE entry (`--transport sse`): `{"url": "http://127.0.0.1:<port>/sse"}`.

## 2. CPP Option B Transport and Safety Policy

- `lib/qwen_mcp.py` and `scripts/qwen-mcp.py` manage CPP-owned server keys inside `~/.qwen/settings.json` under the shared Qwen advisory lock `~/.qwen/.cpp-skill-install.lock`, storing ownership digests and restrictive `0600` (or `existing_mode & 0o600`) pre-adoption backups under `~/.qwen/.cpp-managed/`.
- All foreign top-level keys (such as `"$version"`, auth, telemetry, theme, model config) and all foreign `mcpServers` entries are preserved verbatim and never read for secret content or echoed in output.
- CPP-owned entries accept only `stdio` (`command` + optional `args`/`env`) and Streamable HTTP (`httpUrl` + optional `headers`); legacy SSE (`url`, `/sse` paths, type mismatches, or malformed URLs) are refused as `unsupported-transport` (exit `1`).
- Secret env values, HTTP headers, URL userinfo/query/fragment components, and raw stderr/error secrets are strictly redacted in stdout, stderr, and `--json` reports.
- Static config fidelity (`current`, exit `0`) verifies ownership, key-scoped preservation, `O_NOFOLLOW` confinement, and transport policy only; it never claims live MCP server health or live Qwen runtime loading.
