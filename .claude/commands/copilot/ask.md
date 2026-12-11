---
description: Ask a read-only Claude child through the session's own Copilot gateway
allowed-tools: Bash(python3 ~/.claude/scripts/copilot-run.py:*), Read
---

# Ask through Copilot

Send the user's question to a Claude Code child using the session's own
Copilot gateway. Relay the answer attributed to the upstream model recorded
by that gateway. Each user supplies their own login and request allowance.

Use `scripts/copilot-run.py` from the paired CPP installation, normally
`~/.claude/scripts/copilot-run.py`. Never replace it with a direct `claude`
invocation. The helper constructs the child environment from empty, admits
only the staged `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` gateway pair
plus explicit runtime settings, and fixes retries at zero. Never print these
values or put authentication in arguments. No GitHub or Copilot login token
is passed to the child.

Take the question from the command arguments. Use the user's requested model
id, or the session's selected gateway model if known. Ask for missing question
or model information. Do not infer the served model from the requested id.

Pass the question on stdin and choose a new output path outside the repository:

```bash
python3 ~/.claude/scripts/copilot-run.py ask --model MODEL --root REPOSITORY --output /tmp/copilot-ask-UNIQUE.packet
```

Supply the question to that invocation's stdin. Do not append it after the
tool-denial flags. Use a unique path for each run; the helper refuses to
overwrite a file. It reviews committed, tracked regular files in a private
read-only snapshot. Commit tracked edits first. Untracked files are excluded;
symlinks and submodules are refused. Only Read, Grep and Glob are available;
Edit, Write, NotebookEdit, Bash and WebFetch are denied. Ambient hooks, MCP
servers, settings and slash commands are disabled.

On exit zero, read the retained packet's `answer` and `identity`, relay the
answer with its attribution, and retain the packet if the user needs evidence.
The identity comes from the authenticated gateway log, fetched after sealing
the run's request population. The gateway enforces the session request cap.
The parent and child share that allowance. A status preflight is advisory;
concurrent requests can exhaust it before the child finishes.

On any nonzero exit, report unavailable. Do not claim an answer or receipt.
Missing, unsealed or inconsistent upstream evidence cannot fall back to the
transcript's `message.model`. A retained packet is session-writable evidence,
not a tamper-proof attestation. The gateway schema is awaiting final producer
fixture qualification in CPP #2036; the model-proof addition is owner-approved
in Kyle #3009. No live service qualification is implied by local tests.
