# Lanes demonstrated - issue #2112

<!-- lanes-demonstrated run=098dd24c64b14ad19dc4e4198ae0b98c plan=e10e631ef8399dd8e05b69148395e837d296754e3837305aaa3105beeacca833 -->

| Lane | What was demonstrated |
|---|---|
| Checkout | passed - linked worktree: `tests/test_agy_mcp_empty_config.py` (9 passed) and the `antigravity-mcp` control (PASS) ran from it. Main checkout: not covered (no install path changes). |
| Toolchain version | passed - the host's installed Python and uv ran the tests and controls below. CI's pinned uv and Python: not covered until PR CI. |
| Run location | passed - invoked from the CPP root of the linked worktree. Another directory: not covered. |
| Home and temporary paths | passed - every case builds its own private HOME with a planted `~/.gemini/config/mcp_config.json` state and passes it as `--agy-home`; nothing reads the host's real AGY config. Only TMPDIR was tested directly. |

## Readers of the changed output

Searched with `git grep -ln "antigravity_mcp\|agy_mcp\|mcp-drift.py --antigravity"` over `lib/ scripts/ tests/ .claude/ controls/`.

| Reader | Answer |
|---|---|
| Reader: `scripts/mcp-drift.py --antigravity` (prints the `AgyMcpReport` verdict and exit code) | tested against real output - the case table runs the real CLI for absent, 0 bytes, whitespace, `{}`, valid and invalid, with and without `--agy-select` |
| Reader: `merge_agy_mcp` (writes the merged config) | tested against real output - a merge into a 0-byte or whitespace file writes `{"mcpServers": <CPP entries>}` only, and the `good-merge-into-empty-config` control case checks it; truncated JSON is never overwritten |
| Reader: `lib/host_update/host.py` `_merge_agy_mcp_into_row` (treats exit 0/5 as clean, anything else as a conflict row) | tested against real output - it consumes the fixed report unchanged; `tests/test_host_update_adapters.py` (20 passed) and `tests/test_host_update_command.py` (44 passed) |
| Reader: `/cpp:status` AGY MCP block (`status.md`, branches on exit 0/1/4/5) | reader unchanged - its exit-code branches are the same; an empty config now takes the not-applicable branch instead of `UNKNOWN` |
| Reader: `/cpp:init` `cpp_register_agy_mcp` (`init.md`, check then merge) | tested against real output - `tests/test_antigravity_capability_integration.py` (15 passed) and `tests/test_antigravity_mcp.py` (45 passed) run the real routines |
| Reader: `controls/antigravity-mcp`, `controls/cpp-update-host-refresh`, `controls/claude-host-links` | tested against real output - all PASS under `--strict`; `antigravity-mcp` reads BLIND on the unchanged library (the new GOOD case observed UNKNOWN) |
| Reader: `tests/test_qwen_mcp.py` (reuses the AGY control runner as a mutant harness) | tested against real output - 21 passed |

## AGY CLI and the empty file

On 2026-12-16, `agy` 1.5.31 run with `--version` or `--help` in an empty HOME created no `~/.gemini` at all. Whether an interactive or headless session start creates the empty file the owner saw is not confirmed. That needs a signed-in session, and this run made no live model call.
