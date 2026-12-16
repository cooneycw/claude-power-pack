---
description: Overview of Claude Power Pack (CPP) commands
---

# Claude Power Pack Commands

New to the workflow? Read the [short flow and permission guide](../../../docs/agents/flow-permissions-guide.md)
for command choices, setup menus and what the optional allowlist changes.

CPP provides commands for setting up and managing Claude Code enhancements.

## Available Commands

| Command | Description |
|---------|-------------|
| `/cpp:init` | Interactive setup wizard - install CPP components |
| `/cpp:update` | Pull latest version, sync deps, refresh Docker/systemd runtime, offer tier upgrades |
| `/cpp:status` | Check current installation state |
| `/cpp:help` | This help overview |
| `/cpp:dockers` | Docker container status, health, and project linkages |
| `/cpp:happy-check` | Check happy-cli version (optional) |
| `/cpp:load-best-practices` | Load the full best-practices guide (25K tokens) |
| `/cpp:load-mcp-docs` | Load MCP Second Opinion server documentation |

The four utility commands above were folded into the `cpp` family from loose
top-level files (issue #582) so plugin and Codex-skill packaging deliver them;
`/cpp:init|status|update` remain repo-local (not shipped in the cpp plugin).

## Installation Capabilities and Presets

`/cpp:init` selects commands, scripts, MCP servers, CI/CD host checks, Codex,
Qwen, Gemma, Antigravity, Copilot and optional extras independently. The
resolver adds prerequisites: Codex, Antigravity and Copilot need commands and
scripts; Qwen and Gemma need commands. Custom Codex + Gemma includes commands and scripts without Claude
MCP servers or CI/CD setup. Each optional extra has its own consent question.

Historical tier names remain quick-start presets:

| Preset | Name | Preselected capabilities |
| --- | --- | --- |
| 1 | Minimal | commands, extras |
| 2 | Standard | commands, scripts, extras |
| 3 | Full | commands, scripts, mcp, extras |
| 4 | CI/CD | commands, scripts, mcp, cicd, extras |
| 5 | Codex | commands, scripts, mcp, cicd, codex, extras |
| 6 | Local Qwen | commands, qwen, extras |
| 7 | Local Gemma | commands, gemma, extras |
| 8 | Antigravity | commands, scripts, antigravity, extras |
| 9 | Copilot | commands, scripts, copilot, extras |

The `cicd` capability records host CI capabilities. Project build files,
pipelines and containers belong to `/project:init` or `/cicd:init`.

## Quick Start

```bash
# Check what's installed
/cpp:status

# Run the setup wizard
/cpp:init
```

## Components

### Tier 1 - Minimal
- **Commands**: `/project:next`, `/flow:*`, `/spec:*`, `/github:*`
- **Skills**: Best practices loaders, secrets management

### Tier 2 - Standard
- **Scripts**: Secret masking, worktree cleanup, shell prompt context, bash-prep
- **Hooks (optional, default N)**: `/cpp:init` offers two user-level hooks - an observe-only PermissionRequest census and a pending-retro SessionStart notice. Neither validates commands or filters output
- **Shell prompt**: Worktree context display (`[CPP #42]`)
- **Workstation tuning**: Optional swap, sysctl, inotify optimization

### Tier 3 - Full
- **MCP Second Opinion**: Gemini/OpenAI code review from the external `cooneycw/mcp-second-opinion` server, registered at user scope as a streamable-http client (`http://127.0.0.1:8080/mcp`, or a Tailscale URL via `SECOND_OPINION_URL`)
- **Browser automation**: upstream `@playwright/mcp` registered via npx/stdio (no container; needs Node.js 18+)
- **Tavily web tools**: upstream `tavily-mcp` registered via npx/stdio for web search, extract, crawl, and map (needs Node.js 20+ and `TAVILY_API_KEY`)
- **MCP wiring**: `/cpp:init` registers every MCP server at user scope; CPP ships no `.mcp.json` and no container runtime
- **Systemd services**: Auto-start on boot (optional for native installs)

### Tier 4 - CI/CD
- **Build System**: Framework detection, Makefile generation/validation (`/cicd:init`, `/cicd:check`)
- **Health Checks**: Endpoint and process verification (`/cicd:health`)
- **Smoke Tests**: Post-deploy command verification (`/cicd:smoke`)
- **CI/CD Pipelines**: GitHub Actions workflow generation (`/cicd:pipeline`)
- **Containers**: Dockerfile and docker-compose generation (`/cicd:container`)

### Tier 5 - Codex
- **Codex Auto** (`/codex:auto`): Full issue lifecycle delegated to Codex CLI
- **Codex Exec** (`/codex:exec`): One-shot Codex execution with JSONL monitoring
- **Codex Ask** (`/codex:ask`): Delegate a read-only question to Codex and relay its answer
- **Cross-model review**: Claude reviews Codex's implementation
- **Fix loop**: Automatic re-prompt on quality gate failure (max 2 retries)

### Tier 6 - Local Qwen (optional)
- **Qwen Auto** (`/qwen:auto`): Full issue lifecycle delegated to a locally hosted Qwen model (Ollama-served, zero API cost)
- **Qwen Exec** (`/qwen:exec`): One-shot local Qwen execution with JSONL monitoring
- **Harness**: Qwen Code CLI in headless mode (no cloud API key needed; Codex harness retired in issue #745)
- **Network serving**: one machine hosts the model; others reach it over LAN/Tailscale via `QWEN_OLLAMA_URL`
- **Same safety machinery**: execution fence, sandbox, overrun verification

### Tier 7 - Local Gemma (optional)
- **Gemma Auto** (`/gemma:auto`): Full issue lifecycle delegated to a locally hosted Gemma 4 model (Ollama-served on a GPU box, zero API cost)
- **Gemma Exec** (`/gemma:exec`): One-shot local Gemma execution with JSONL monitoring
- **Harness**: OpenCode in headless mode, pinned to Ollama's NATIVE `/api/chat` - never the `/v1` shim, which silently drops tool calls on long system prompts (ollama/ollama#14958)
- **Network serving**: one machine hosts the model; others reach it over LAN/Tailscale via `GEMMA_OLLAMA_URL`
- **Mechanical fence**: an OpenCode permission profile (`gemma-implementer`) rather than a container, so it stays active for remote endpoints

## CI/CD Commands (Tier 4)

| Command | Purpose |
|---------|---------|
| `/cicd:init` | Detect framework, generate Makefile and cicd.yml |
| `/cicd:check` | Validate Makefile against CPP standards |
| `/cicd:health` | Run health checks (endpoints + processes) |
| `/cicd:smoke` | Run smoke tests from cicd.yml |
| `/cicd:pipeline` | Generate GitHub Actions CI/CD workflows |
| `/cicd:container` | Generate Dockerfile and docker-compose.yml |
| `/cicd:help` | CI/CD command overview |

## Codex Orchestration Commands (Tier 5)

| Command | Purpose |
|---------|---------|
| `/codex:auto <ISSUE>` | Full issue lifecycle delegated to Codex CLI |
| `/codex:exec <PROMPT>` | One-shot Codex execution with JSONL monitoring |
| `/codex:ask <QUESTION>` | Delegate a read-only question to Codex and relay its answer |
| `/codex:status` | Check Codex CLI installation and readiness |
| `/codex:help` | Codex commands overview |

## Local Qwen Orchestration Commands (Tier 6, optional)

| Command | Purpose |
|---------|---------|
| `/qwen:auto <ISSUE>` | Full issue lifecycle delegated to local Qwen model |
| `/qwen:exec <PROMPT>` | One-shot local Qwen execution with JSONL monitoring |
| `/qwen:status` | Check Ollama server, model, and harness readiness |
| `/qwen:help` | Qwen commands overview |

## Local Gemma Orchestration Commands (Tier 7, optional)

| Command | Purpose |
|---------|---------|
| `/gemma:auto <ISSUE>` | Full issue lifecycle delegated to local Gemma model |
| `/gemma:exec <PROMPT>` | One-shot local Gemma execution with JSONL monitoring |
| `/gemma:status` | Check Ollama server, model, harness, agent profile, and tool-calling readiness |
| `/gemma:help` | Gemma commands overview |

## Skills Ecosystem

The `/skills:*` wrapper was retired (issue #437), absorbed by the native
Claude Code ecosystem. Manage skills directly:

| Task | Native path |
|------|-------------|
| Discover / install / manage skills | `npx skills find|add|list|update <...>` (from [skills.sh](https://skills.sh/)) |
| Browse a marketplace | `/plugin` |
| Project-local skills | Auto-loaded from `.claude/skills`; `/reload-skills` to refresh |

## Related Documentation

- `CLAUDE.md` - Project reference
- `ISSUE_DRIVEN_DEVELOPMENT.md` - IDD guide
- `/cpp:load-best-practices` - Community tips
