---
description: Ask Antigravity (agy) a read-only question - a second opinion with unattested provenance
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Read
---

# Ask Antigravity

Send the user's question to the pinned Antigravity CLI (agy 1.6.2) through
`agy-run.py`, and relay the answer as **Antigravity (model unattested)**. agy
reports no served model, so never name one and never call the answer a receipt.

Use `~/.claude/scripts/agy-run.py`; never call `agy` directly. The runner builds
the child env from an allowlist (PATH, HOME, LANG, TERM, XDG_*) plus forced
`AGY_CLI_DISABLE_AUTO_UPDATE=true` (caller override ignored), so no API key or
token reaches agy. agy signs in with its own login, unread by CPP.

Take the question from the command arguments; ask for one if missing. Choose a
new output path outside the repository and pass the question on stdin:

```bash
python3 ~/.claude/scripts/agy-run.py ask --root REPOSITORY --output /tmp/agy-ask-UNIQUE.json
```

agy works in a private read-only snapshot of the COMMITTED files: commit
anything it should see. The deny settings configure pre-execution rules for
writes, shell commands, MCP, and URL tools (`read_url`, `execute_url`); on
1.6.2, live L2 measurement observed pre-execution denial (`ERROR`) for the five
workspace/outside write and shell-command attempts (`write_file`, `edit_file`,
`run_command`), while URL and MCP rules were configured without live network
exercise. Undeniable tools such as `search_web`, subagents, and image
generation cannot be denied ahead of time and are detected and refused after
completion, so the runner cannot guarantee network isolation or pre-execution
egress blocking before refusal. The run is also refused if anything changes, if
any non-read or unknown tool completes, or if agy is not 1.6.2.

On exit 0, read the packet's `answer` and relay it attributed to "Antigravity
(model unattested)". On exit 3, report the `AGY_RUN: refused (...)` reason
verbatim and claim no answer. A refusal naming `search_web` means query text
already reached Google search: say so. agy keeps the conversation in its own
history under `~/.gemini`. See `docs/scripts/agy-run.md`.
