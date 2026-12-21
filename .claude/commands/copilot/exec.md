---
description: One-shot Claude Code execution in cwd through the env-scrubbed Copilot gateway
allowed-tools: Bash(python3 ~/.claude/scripts/copilot-run.py:*), Read
---

# Copilot Exec: One-Shot Gateway Execution

Run a one-shot Claude Code child in the current working directory through the
session's own Copilot gateway with env-scrubbed isolation and structured JSONL
stream monitoring.

Choose by precondition: `/copilot:exec` works in any directory, including a
brand-new empty directory, with no git repository or filed issue required and no
automatic commit. Use `/copilot:auto` for an existing repository with a filed
issue and full lifecycle gates.

Run `/copilot:status` first when gateway readiness is unknown. Pass the task
prompt on stdin (never in CLI arguments) and write evidence to a new path
outside the working tree:

```bash
python3 ~/.claude/scripts/copilot-run.py exec --model MODEL --cwd DIRECTORY --output /tmp/copilot-exec-UNIQUE.packet
```

Optional `--timeout SECONDS` bounds execution to `1..3600` seconds (invalid or
duplicate values refuse with exit 3 before launching).

The helper constructs the child environment from empty (`env -i` semantics),
admits only the staged `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` pair plus
explicit runtime settings and retry cap zero, isolates `HOME` in a private 0700
temporary directory outside any git checkout, checks managed policy hooks,
preflights `/v1/status`, disables ambient hooks/MCP/slash-commands and web tools
(`WebFetch`, `WebSearch`), streams the prompt over bounded stdin, cleans up the
entire child process group on exit or timeout, and seals/verifies upstream
gateway identity.

On exit zero, read the retained packet's `identity`, `tools`, and `answer` (or
relay stdout when `--output` is omitted) and inspect any files changed in the
working directory. On exit 3 (`COPILOT_RUN: refused; ...`), report unavailable
and stop; raw stderr and credentials are never echoed.
