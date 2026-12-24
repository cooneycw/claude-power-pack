---
description: Antigravity (agy) reviews the branch's committed diff read-only, with optional packet-bound receipt
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(gh issue view:*), Bash(git rev-parse:*), Read
---

# Review through Antigravity

Have Antigravity (`agy`, see `agy-run.py status`) review the branch's committed
diff through `agy-run.py`, and relay its findings attributed to **Antigravity
(model unattested)** along with `agy_version` and `agy_version_measured`. The
runner refuses `--receipt` directly; to record a schema-5 counter-model receipt
bound to the packet's `cli_version` and `cli_version_measured`, run
`python3 ~/.claude/scripts/counter-model-receipt.py write --scope diff-only --review-base BASE --reviewer-agy-packet /tmp/agy-review-UNIQUE.json`.

Commit first; runner refuses dirty checkouts and reviews committed content only. Resolve the base (default `origin/main`) and the linked issue from the
user's instructions. Gather stdin context, e.g. the issue title and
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
