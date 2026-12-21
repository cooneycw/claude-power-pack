# Antigravity (AGY 1.5.30) MCP Registration, Transport Policy, and Health Measurement (#1891)

- **Date:** 2026-12-14
- **Observed CLI version:** `agy 1.5.30`
- **Isolation:** Disposable `mktemp -d` `HOME` and ephemeral loopback ports (`127.0.0.1:0`); real `~/.gemini/config/mcp_config.json` untouched, zero credentials or tokens used, zero background listeners left running.

## 1. Measured `agy 1.5.30` Global Config Contract

Running `agy mcp add --type stdio` and `agy mcp add --type http` against a clean disposable `HOME` produced:

- **Config path:** `~/.gemini/config/mcp_config.json`
- **Default file mode:** `0600` (`-rw-------`)
- **CLI flags:** `agy mcp add --type <stdio|http> <name> <commandOrUrl> [args...]` (no `sse` type)
- **JSON schema:**
  - Top-level object with `"mcpServers"` mapping server name to spec object.
  - Stdio entry: `{"command": "<exe>", "args": ["..."], "disabled": false}` (optional `"env"` mapping).
  - Streamable HTTP entry: `{"serverUrl": "http://127.0.0.1:<port>/mcp", "disabled": false}` (optional `"headers"` mapping). Note that `agy 1.5.30` uses `"serverUrl"`, not `"url"`.

## 2. Controlled Live Verification Through Option B Emitted Config

A disposable `HOME/.gemini/config/mcp_config.json` was pre-seeded with a foreign top-level key (`customTopKey`) and a foreign server (`foreign-custom`), then updated via `scripts/mcp-drift.py --antigravity --agy-merge --agy-home <disposable-home> --agy-spec-json <desired.json> --json`:

| Check | Transport / Case | Observed Result |
|---|---|---|
| Option B key-scoped merge | `stdio` + `streamable-http` + dead loopback | `verdict=current` (exit `0`), `foreign_entries_preserved=1`, `foreign_top_level_keys=["customTopKey"]`, file mode `0600` preserved |
| Static health boundary | Merge / check output | `health: "unknown (static config merge only; live server not probed)"` |
| Native `agy 1.5.30` parse | `HOME=<disposable> agy mcp list` | Exit `0`; listed `demo-stdio` (`stdio`, enabled), `demo-http` (`http`, enabled), `demo-dead` (`http`, enabled), and preserved `foreign-custom` (`stdio`, enabled) |
| Live stdio tool-call nonce | Local Python stdio MCP (`protocolVersion: 2025-11-25`) | `healthy=True`, observed fresh server-generated nonce matched exact expected nonce |
| Live Streamable HTTP tool-call nonce | Local `127.0.0.1:<ephemeral>/mcp` (`POST /mcp`, `Mcp-Session-Id`) | `healthy=True`, observed fresh server-generated nonce matched exact expected nonce |
| Dead server negative control | Guaranteed-closed `127.0.0.1:<closed>/mcp` | Static config check reported `current` (`health: unknown`), while `verify_streamable_http_nonce()` reported `healthy=False` (`Errno 111 Connection refused`) |
| Legacy `/sse` negative control with live compatible client | Local `127.0.0.1:<ephemeral>/sse` (`GET /sse` -> `200 text/event-stream` with nonce; `POST /sse` -> `405`) | Compatible SSE client succeeded (`GET /sse` -> `200`, observed nonce), `POST /sse` returned `405`, and `scripts/mcp-drift.py --antigravity` rejected the `/sse` registration as `unsupported-transport` (exit `1`) |

## 3. Claim Boundaries

- Static config fidelity (`scripts/mcp-drift.py --antigravity`) verifies ownership, key-scoped preservation, `O_NOFOLLOW` confinement, restrictive permissions, and transport policy (`stdio` and Streamable HTTP `serverUrl`; rejecting legacy `/sse` and legacy `url`). It never claims live server health.
- Live health requires a separate real JSON-RPC handshake (`initialize` + `tools/call`) with an independently observed server-response nonce (`verify_stdio_nonce` / `verify_streamable_http_nonce`).
- No live external services (Playwright browser launch or external second-opinion server) were invoked by this measurement; those remain outside static config verification.
