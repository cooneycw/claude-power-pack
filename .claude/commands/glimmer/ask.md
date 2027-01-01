---
description: Ask the self-hosted Glimmer model a read-only question through Claude Code, with honest local-endpoint provenance
allowed-tools: Bash(python3 scripts/glimmer-run.py ask:*), Read
---

# Ask Glimmer

Send the user's question to Glimmer, the model the owner hosts, through
`glimmer-run.py`, and relay the answer verbatim with its provenance.

**Until #2259 this runs from a CPP checkout only.** The runner is not installed
under `~/.claude/scripts/`. Run it from the root of the Claude Power Pack
checkout and point `--root` at the repository the question is about.

Never call `claude` directly. The runner reads the endpoint from
`GLIMMER_BASE_URL` (normally the local end of an SSH forward) and never from
the session's `ANTHROPIC_BASE_URL`. It refuses an address that is not loopback.
Do not pass `--allow-non-loopback` unless the user asks for it by name: it sends
the prompt and the source to whatever answers at that address.

Take the question from the command arguments; ask for one if missing. Choose a
new output path outside the repository and pass the question on stdin:

```bash
python3 scripts/glimmer-run.py ask --root REPOSITORY --output /tmp/glimmer-ask-UNIQUE.json
```

`--effort` takes `low`, `medium`, `high` or `xhigh`. Leave it out unless asked.

Glimmer is given a private read-only snapshot of COMMITTED files and only
Read, Grep and Glob: no web access, no shell, no subagents. That is not a
sandbox. The child reads with your own file permissions, and the runner only
refuses afterwards a run whose read calls it cannot account for.

On exit 0, read the packet's `answer`, `model.requested`, `network` and
`claude_code_version`, and relay the answer verbatim, attributed to that model
on the packet's own `network` label. The answer is the model's text, relayed
as it is; it may name the endpoint. Never write "local" yourself: if
`endpoint.non_loopback_override` is true, say plainly that the prompt and the
source were sent to a non-loopback address. The served model id is
self-reported by an endpoint the operator controls; say no more than that.

On exit 3, report the `GLIMMER_RUN: refused (...)` line verbatim and claim no
answer. `unreachable` usually means the forward is closed. `not-ready` means
the endpoint answered without a usable model list. `tool-not-offered` means
the model asked for a tool this read-only lane does not have. The runner
refuses such a run whole and does not judge whether the tool ran, so say
exactly that: nothing is claimed about the run, including what it did or did
not write. Tell the user, and run the command again only if they ask. See
`docs/scripts/glimmer-run.md`.
