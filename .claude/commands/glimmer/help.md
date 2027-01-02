---
description: Self-hosted Glimmer command family overview
---

# Glimmer Commands (Self-Hosted Model)

Drive **Muse Glimmer 1.5 30B** (NVFP4 build on vLLM, served id `glimmer`,
262,144-token context) headlessly through Claude Code (`>= 2.1.358`) via
`scripts/glimmer-run.py`, with environment scrubbing, loopback enforcement, and
honest local-endpoint provenance.

**Until #2259 this family runs from a CPP checkout only** (`scripts/glimmer-run.py`
imports `lib/glimmer_run.py` and `lib/claude_run.py` beside itself).

## Available Commands

| Command | Description |
|---------|-------------|
| `/glimmer:status` | Check Claude Code CLI floor (`>= 2.1.358`), loopback `GLIMMER_BASE_URL`, tunnel reachability, and `/v1/models` readiness |
| `/glimmer:ask <QUESTION>` | Read-only question over a committed snapshot (`Read`, `Grep`, `Glob` only) with `glimmer-run/1` provenance |
| `/glimmer:code_review [BASE]` | Read-only branch diff review validated against `/codex:code_review`'s `## Findings` + `## Red cases` schema |
| `/glimmer:exec <PROMPT>` | One-shot execution in `--cwd` (including empty non-git directories) with `glimmer-exec/1` packet and redacted stream |
| `/glimmer:help` | This overview (`/glimmer:auto` delegated issue lifecycle lands in #2257) |

## Tunnel, Variables, and Non-Collision

The serving vLLM instance binds to loopback on the serving host. Callers reach
it over an SSH local forward:

```bash
ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:<local-port>:127.0.0.1:<serving-port> <user>@<serving-host>
export GLIMMER_BASE_URL="http://127.0.0.1:<local-port>"
```

- **`GLIMMER_BASE_URL` (required):** loopback URL for the forward. Withheld from
  `/glimmer:status`, runner diagnostics, and `/glimmer:exec` packets (read-only
  `ask` and `code-review` relay the model's answer as-is; see
  `docs/scripts/glimmer-run.md`). `glimmer-run.py` **never** reads the
  session's `ANTHROPIC_BASE_URL` (which `/copilot:*` uses for its own gateway)
  and sets Anthropic variables only inside the scrubbed child process, using a
  fresh per-run random token. Non-loopback URLs are refused unless
  `--allow-non-loopback` is explicitly passed.
- **`GLIMMER_MODEL` (optional):** defaults to `glimmer`.
- **Cold start:** after a serving-host reboot, vLLM takes about **5.5 minutes**
  to load weights. During loading `/glimmer:status` reports `not-ready` (model
  state `unknown`), distinct from `unreachable` when the SSH tunnel is down.

## Local-Model Calibration and Escalation

- **Throughput and effort:** ~50 tok/s on code, ~25 tok/s on prose (`exec`
  defaults `--timeout` to `1800`s). Effort accepts `low`, `medium`, `high`
  (harness default), or `xhigh`; `max` and fixed thinking budgets are rejected
  by vLLM with HTTP 400 and are refused before launch.
- **Supervision, reads, and unsandboxed execution:** Glimmer is a capable 30B
  local model, not a frontier cloud model. Under `/glimmer:exec`, file reads are
  not confined to the paths a task prompt mentions, and child `Bash` has **no
  OS sandbox** (`WebFetch`/`WebSearch` are denied). Read every model edit line
  by line and check imports/APIs against the real tree before running
  model-written code on the host.
- **When to escalate:**
  - Broad multi-subsystem refactors, subtle concurrency/security architecture,
    or tasks where a 30B pass drifts or hallucinates APIs -> escalate to
    `/codex:auto` or `/flow:auto`.
  - Tasks requiring live web research, MCP tools, or non-implementation
    deliverables -> use `/flow:auto`.
