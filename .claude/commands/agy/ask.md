---
description: Ask Antigravity (agy) a read-only question - a second opinion with unattested provenance
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Read
---

# Ask Antigravity

Send the user's question to `agy` (measured versions in `lib/agy_run.py`; see
`agy-run.py status`) via `~/.claude/scripts/agy-run.py` (never call `agy`
directly) and relay the answer as **Antigravity (model unattested)**. `agy`
reports no served model; never name one or call the answer a receipt.

The runner builds an allowlisted child env (`PATH`, `HOME`, `LANG`, `TERM`,
`XDG_*`) plus forced `AGY_CLI_DISABLE_AUTO_UPDATE=true` (override ignored), so
no API key reaches `agy`. `agy` uses its own login, unread by CPP.

Take the question from arguments (ask if missing). Pick a new output path
outside the repository and pass the question on stdin:

```bash
python3 ~/.claude/scripts/agy-run.py ask --root REPOSITORY --output /tmp/agy-ask-UNIQUE.json
```

`agy` runs on a private read-only snapshot of COMMITTED files. Deny rules
configure pre-execution blocks for writes, shell commands, MCP, and URL tools
(`read_url`, `execute_url`); live L2 measurement verified write/command denials
(see `docs/measurements/agy-run/`), while URL/MCP rules were not exercised live.
Undeniable tools (`search_web`, subagents, image generation) are refused only
after completion, so network isolation and pre-execution egress blocking are not
guaranteed. Runs also refuse changes, non-read/unknown tool completions, or
malformed `agy --version` output. An unmeasured `agy` version (outside
`AGY_MEASURED_VERSIONS`) runs with one `AGY_RUN_WARNING` stderr line and is
recorded as `agy_version_measured: false` in the packet (#2220); relay that
warning with the answer.

On exit 0, relay the packet `answer` as "Antigravity (model unattested)". On
exit 3, report `AGY_RUN: refused (...)` verbatim; a `search_web` refusal means
query text already reached Google search (say so). History stays under
`~/.gemini`. See `docs/scripts/agy-run.md`.
