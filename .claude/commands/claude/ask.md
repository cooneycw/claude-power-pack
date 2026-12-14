---
description: Ask Claude Code a read-only question from a non-Claude harness with verified model provenance
allowed-tools: Bash(python3 ~/.claude/scripts/claude-run.py:*), Read
---

# Ask Claude

Send the user's question to the Claude Code CLI through `claude-run.py` and
relay the answer verbatim with its verified provenance (`model`, `cli_version`,
and `read_only_layers`).

Use `~/.claude/scripts/claude-run.py`; never call `claude` directly. The runner
builds the child environment from an allowlist (PATH, HOME, LANG, TERM, XDG_*),
so foreign provider keys and proxies never reach Claude. Claude signs in with
the operator's own login, checked pre-flight without echoing account details or
raw stderr.

Take the question from the command arguments; ask for one if missing. Choose a
new output path outside the repository and pass the question on stdin:

```bash
python3 ~/.claude/scripts/claude-run.py ask --root REPOSITORY --output /tmp/claude-ask-UNIQUE.json
```

Pass `--network` only when the user explicitly requests web lookup. By default
network access is off, no session is persisted, and Claude works inside a
private read-only snapshot of COMMITTED files. Writes, shell commands, MCP, and
unknown tools are refused; any checkout or snapshot mutation refuses the run.

On exit 0, read the packet's `answer`, `model`, and `cli_version`, and relay
the answer verbatim attributed to that Claude model. On exit 3, report the
`CLAUDE_RUN: refused (...)` reason verbatim and claim no answer. A refusal
naming network egress means a request left the host before refusal: say so. See
`docs/scripts/claude-run.md`.
