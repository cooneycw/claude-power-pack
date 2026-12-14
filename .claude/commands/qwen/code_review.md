---
description: Local Qwen reviews the branch's committed diff read-only in /codex:code_review's Findings schema
allowed-tools: Bash(python3 scripts/qwen-run.py:*), Bash(python3 ~/.claude/scripts/qwen-run.py:*), Bash(gh issue view:*), Bash(git rev-parse:*), Read
---

# Review through Local Qwen

Have the configured local Qwen model (`QWEN_MODEL`, default `qwen4-code:latest`)
review the branch's committed diff read-only and offline (`no-web`) through
`qwen-run.py`, and relay its findings in the exact `## Findings` schema of
`/codex:code_review`. This review is **advisory** (`local-ollama-advisory`):
`--receipt` is refused by name until a Qwen runtime-evidence adapter is
registered in `counter-model-receipt.py` (#1929).

Commit first; the runner refuses dirty checkouts and reviews only committed
content. Resolve the base ref (default `origin/main`) and linked issue from the
user's instructions. Gather context for stdin, for example the issue title and
body:

```bash
gh issue view ISSUE --json title,body --jq '.title + "\n\n" + .body' > /tmp/qwen-context-UNIQUE.md
```

If that fails, stop and report it; never review without context. Then run:

```bash
python3 scripts/qwen-run.py code-review --root REPOSITORY --base BASE --output /tmp/qwen-review-UNIQUE.json < /tmp/qwen-context-UNIQUE.md
```

The runner checks Ollama reachability and model presence fast (5s), reviews a
private read-only snapshot (`0444`/`0500`) under `--approval-mode plan` with
write, shell, web, and MCP tools excluded, and refuses on any mutation or
non-read tool completion. Shared Ollama servers can stall on long-context
prefill when other lanes share the server; keep diffs focused.

On exit 0, display the packet's `answer` (`## Findings` schema) verbatim with
model tag, withheld server label (`configured QWEN_OLLAMA_URL (value withheld)`),
`local-only (no-web)`, and read-only proof, then add your own labelled triage:
agree, disagree (with reason), or defer (routing deferred items to the Nit
Store). On exit 3, report `QWEN_RUN: refused (...)` verbatim and claim no
review. See `docs/scripts/qwen-run.md`.
