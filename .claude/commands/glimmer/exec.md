---
description: Run one-shot Claude Code execution in cwd against the self-hosted Glimmer endpoint
allowed-tools: Bash(python3 scripts/glimmer-run.py exec:*), Bash(python3 scripts/glimmer-run.py status:*), Read
---

# Glimmer Exec: One-Shot Execution

Run a one-shot Claude Code child in a target directory against the self-hosted
Glimmer endpoint (`GLIMMER_BASE_URL`), with an environment built from empty,
bounded I/O, process-group cleanup, a structurally redacted stream artifact, and
a `glimmer-exec/1` evidence packet.

**Until #2259 this runs from a CPP checkout only.** Run `scripts/glimmer-run.py`
from the Claude Power Pack checkout root and pass `--cwd DIRECTORY` to target
any directory, including a brand-new empty non-git directory. No git repository
or filed issue is required and no commit is made automatically.

Run `/glimmer:status` first when readiness is unknown. Never call `claude`
directly, never pass `--allow-non-loopback` unless the user asks for it by
name, and always pass the task prompt on stdin (never in CLI arguments),
writing `--output` (and optional `--stream-output`) outside `--cwd`:

```bash
python3 scripts/glimmer-run.py exec --cwd DIRECTORY --output /tmp/glimmer-exec-UNIQUE.json --stream-output /tmp/glimmer-exec-UNIQUE.jsonl
```

Key flags:

- `--permission-mode`: `acceptEdits` (default: allows file edits/writes while
  denying arbitrary compound shell commands), `bypassPermissions` (only when
  the user explicitly authorizes unrestricted shell commands), or `default`.
- `--timeout SECONDS`: `1..3600` (default `1800`, tuned for ~50 tok/s local
  throughput). Invalid or duplicate values refuse with exit 3 before launch.
- `--effort`: `low`, `medium`, `high`, or `xhigh` (omit unless asked).

**Security boundary:** `WebFetch` and `WebSearch` are denied, `HOME` is a fresh
`0700` temporary directory outside every checkout, and the whole child process
group is killed on exit or timeout. However, child `Bash` and file tools have
**no OS sandbox** - review model-written edits line by line before executing
any changed code on the host.

On exit 0, read the `glimmer-exec/1` packet (`answer`, `tools`,
`execution_posture`, `network`) and inspect changed files in `--cwd`. On exit 3,
report `GLIMMER_RUN: refused (...)` verbatim and stop. See
`docs/scripts/glimmer-run.md`.
