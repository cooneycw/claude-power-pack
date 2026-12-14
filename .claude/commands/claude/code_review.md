---
description: Have Claude Code review the branch's committed diff read-only in the shared findings schema
allowed-tools: Bash(python3 ~/.claude/scripts/claude-run.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(gh issue view:*), Bash(git rev-parse:*), Read
---

# Review through Claude

Have Claude Code review the branch's committed diff read-only through
`claude-run.py` and emit the shared `## Findings` schema used by
`/codex:code_review`. Unlike `/claude:ask`, `code-review` persists its review
session with an explicit UUID so `counter-model-receipt.py` can record Claude
as the counter-model reviewer when the implementer is Codex, AGY, or Qwen.

Commit first; the runner refuses dirty checkouts and reviews only committed
content inside a private read-only snapshot. Network access is always off.
Resolve the base (default `origin/main`) and linked issue from the user's
instructions, then gather review context on stdin:

```bash
gh issue view ISSUE --json title,body --jq '.title + "\n\n" + .body' > /tmp/claude-context-UNIQUE.md
```

If that fails, stop and report it; never review without task context. Run:

```bash
python3 ~/.claude/scripts/claude-run.py code-review --root REPOSITORY --base BASE --output /tmp/claude-review-UNIQUE.json < /tmp/claude-context-UNIQUE.md
```

On exit 0, relay the packet's `answer` attributed to the packet's `model` and
`cli_version`, then add labelled triage (agree, disagree with reason, or defer
to the Nit Store). To record a counter-model receipt, pass the packet's
`session_id` (and `claude_projects_dir` when set) to
`~/.claude/scripts/counter-model-receipt.py write --scope diff-only --reviewer-session-id SESSION_ID`.

On exit 3, report the `CLAUDE_RUN: refused (...)` reason verbatim and claim no
review. See `docs/scripts/claude-run.md`.
