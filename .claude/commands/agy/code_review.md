---
description: Antigravity (agy) reviews the branch's committed changes read-only - advisory, never a receipt
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(gh issue view:*), Bash(git rev-parse:*), Read
---

# Review through Antigravity

Have an Antigravity CLI (`agy`) version in the measured version set in
`lib/agy_run.py` (see `agy-run.py status`) review the branch's committed diff
through `agy-run.py`, and relay its findings attributed to **Antigravity (model
unattested)**. This is an ADVISORY second opinion. agy reports no served model,
so it cannot satisfy the `/flow:auto` counter-model review and produces no
receipt: the runner refuses `--receipt` by name, and the receipt writer refuses
agy evidence. Receipt-grade Antigravity review waits for #1929 and #1886.

Commit first; the runner refuses dirty checkouts and reviews only committed
content. Resolve the base (default `origin/main`) and the linked issue from the
user's instructions. Gather context for stdin, for example the issue title and
body:

```bash
gh issue view ISSUE --json title,body --jq '.title + "\n\n" + .body' > /tmp/agy-context-UNIQUE.md
```

If that fails, stop and report it; never review without it. Then:

```bash
python3 ~/.claude/scripts/agy-run.py code-review --root REPOSITORY --base BASE --output /tmp/agy-review-UNIQUE.json < /tmp/agy-context-UNIQUE.md
```

agy reviews a private read-only snapshot; any write or unknown tool refuses
the run. The runner always sets `AGY_CLI_DISABLE_AUTO_UPDATE=true` for version
probes and model calls (caller override ignored).

On exit 0, show the packet's `answer` (the `## Findings` shape of
`/codex:code_review`) attributed to "Antigravity (model unattested)", then add
your own labelled triage: agree, disagree (with the reason) or defer. Route
deferred findings to the Nit Store with attribution. On exit 3, report the
`AGY_RUN: refused (...)` reason verbatim and claim no review; a refusal naming
`search_web` means query text already reached Google search. See
`docs/scripts/agy-run.md`.
