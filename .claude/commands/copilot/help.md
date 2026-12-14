---
description: Copilot gateway command family overview
---

# Copilot Commands

Drive Claude Code through the session's own Copilot gateway (`scripts/copilot-run.py`)
with env-scrubbed isolation, strict `/v1/status` quota checks, and sealed
gateway-log upstream model evidence.

## Available Commands

| Command | Description |
|---------|-------------|
| `/copilot:auto <ISSUE>` | Full issue lifecycle in an existing repo with a filed issue: worktree, plan gate, gateway-backed implementation, review, quality gates, PR |
| `/copilot:exec <PROMPT>` | One-shot execution in the current directory with stdin prompt transport and JSONL stream monitoring |
| `/copilot:ask <QUESTION>` | Ask a read-only question over a committed snapshot with sealed gateway-log model attribution |
| `/copilot:code_review [BASE]` | Read-only branch review over a committed snapshot for counter-model receipts |
| `/copilot:status` | Check gateway reachability, strict `/v1/status` schema, remaining request quota, managed hooks, and Claude CLI |
| `/copilot:help` | This overview |

## Quick Start

Choose by precondition, not task size (issue #758):

- `/copilot:auto <ISSUE>` requires an existing git repository and a filed issue.
  It pauses at the non-bypassable Step 3 plan gate before writing code.
- `/copilot:exec <PROMPT>` works in any directory, including a brand-new empty
  directory, with no repository or issue required and no automatic commit.

Then check capability, which is a separate axis from precondition (issue #783):

- `/copilot:auto` cannot take `research`, `web`, `container`, or `meta` work.
  It runs under the `#735` IMPLEMENTATION-ONLY fence, `copilot-run.py exec`
  denies `WebFetch`/`WebSearch`, live-gateway container access is unverified,
  and `.claude/commands/**` + `.claude/skills/**` are fenced off (`#877`).
  Route those classes to `/flow:auto`. Inspect declared data with
  `~/.claude/scripts/flow-driver-capability.sh show copilot:auto`.

## Prerequisites

- Session-staged `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` from Kyle's
  Copilot gateway (Kyle #3009). Each user supplies their own login and quota.
- Local `claude` CLI on `PATH` and no hook-declaring managed Claude policy.
- Verify readiness before running with `/copilot:status`.
