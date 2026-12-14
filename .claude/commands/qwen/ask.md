---
description: Ask the local Qwen server a read-only, offline (no-web) question - advisory second opinion
allowed-tools: Bash(python3 scripts/qwen-run.py:*), Bash(python3 ~/.claude/scripts/qwen-run.py:*), Read
---

# Ask Local Qwen

Send the user's question to the configured local Qwen model (`QWEN_MODEL`,
default `qwen4-code:latest`) on the configured Ollama server (`QWEN_OLLAMA_URL`,
value withheld) through `qwen-run.py`, and relay the answer verbatim with
provenance: model tag, withheld server label, `local-only (no-web)`, and the
read-only proof from the packet.

Use `qwen-run.py`; never invoke `qwen` directly for `/qwen:ask`. The runner
checks Ollama reachability and exact model presence within 5 seconds before
launching, refuses fast by name when the server or model is unavailable, and
builds the child environment from an allowlist (`PATH`, `HOME`, `LANG`, `TERM`,
`XDG_*`) so no unrelated API keys reach `qwen`.

Take the question from the command arguments; ask for one if missing. Pass any
optional repository-relative focus files via repeatable `--file REL`. Choose a
new output path outside the repository and pass the question on stdin:

```bash
python3 scripts/qwen-run.py ask --root REPOSITORY --output /tmp/qwen-ask-UNIQUE.json [--file REL ...]
```

Qwen works in a private read-only snapshot (`0444`/`0500`) of COMMITTED files:
commit anything it should see. Non-read, shell, web, and MCP tools are excluded
under `--approval-mode plan`; any observed checkout or snapshot change, unknown
tool, or completed non-read tool refuses the run. Note that a shared Ollama
server can stall during long-context prefill when other lanes share the host.

On exit 0, read the packet's `answer` and relay it verbatim attributed to
**Local Qwen (`<model>`, local-only no-web, read-only verified)** without
printing `QWEN_OLLAMA_URL`. On exit 3, report the `QWEN_RUN: refused (...)`
reason verbatim and claim no answer. See `docs/scripts/qwen-run.md`.
