---
description: Ask Antigravity (agy) a read-only question - a second opinion with unattested provenance
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Read
---

# Ask Antigravity

Send the user's question to the pinned Antigravity CLI (agy 1.5.29) through
`agy-run.py`, and relay the answer as **Antigravity (model unattested)**. agy
reports no served model, so never name one and never call the answer a receipt.

Use the paired runner, normally `~/.claude/scripts/agy-run.py`; never call `agy`
directly. The runner builds the child environment from an allowlist (PATH,
HOME, LANG, TERM, XDG_*), so no Anthropic key or other token reaches agy. agy
signs in with its own login, which CPP never reads, copies or moves.

Take the question from the command arguments; ask for one if missing. Choose a
new output path outside the repository and pass the question on stdin:

```bash
python3 ~/.claude/scripts/agy-run.py ask --root REPOSITORY --output /tmp/agy-ask-UNIQUE.json
```

agy works in a private read-only snapshot of the COMMITTED files: commit
anything it should see. Writes, shell commands, web, MCP and browser tools are
denied, and the run is refused if anything changes, if a non-read or unknown
tool completes, or if agy is not 1.5.29.

On exit 0, read the packet's `answer` and relay it attributed to "Antigravity
(model unattested)". On exit 3, report the `AGY_RUN: refused (...)` reason
verbatim and claim no answer. A refusal naming `search_web` means query text
already reached Google search: say so. agy keeps the conversation in its own
history under `~/.gemini`. See `docs/scripts/agy-run.md`.
