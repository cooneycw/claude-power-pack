---
description: Have the self-hosted Glimmer model review the branch's committed diff read-only in the shared findings schema
allowed-tools: Bash(python3 scripts/glimmer-run.py:*), Bash(gh issue view:*), Bash(git rev-parse:*), Read
---

# Review through Glimmer

Have Glimmer, the model the owner hosts, review the branch's committed diff
read-only through `glimmer-run.py`, in the shared `## Findings` schema used by
`/codex:code_review`. The review is ADVISORY: it writes no counter-model
receipt and is not evidence for a merge gate. Recording one is #2258.

**Until #2259 this runs from a CPP checkout only.** The runner is not installed
under `~/.claude/scripts/`. Run it from the root of the Claude Power Pack
checkout and point `--root` at the repository under review.

Commit first: the runner refuses a dirty checkout and reviews only committed
content in a private read-only snapshot. Resolve the base (default
`origin/main`) and the linked issue from the user's instructions, then gather
the review context:

```bash
gh issue view ISSUE --json title,body --jq '.title + "\n\n" + .body' > /tmp/glimmer-context-UNIQUE.md
```

If that fails, stop and report it; never review without task context. Run:

```bash
python3 scripts/glimmer-run.py code-review --root REPOSITORY --base BASE --output /tmp/glimmer-review-UNIQUE.json < /tmp/glimmer-context-UNIQUE.md
```

The endpoint comes from `GLIMMER_BASE_URL`, never the session's
`ANTHROPIC_BASE_URL`, and must be loopback. Do not pass `--allow-non-loopback`
unless the user asks for it by name.

On exit 0, relay the packet's `answer` verbatim, attributed to
`model.requested` on a `local endpoint, unattested`, then add labelled triage
of each finding: agree, disagree with the reason, or defer. The runner has
already checked the answer against the shared schema; it has not checked that
any finding is true.

On exit 3, report the `GLIMMER_RUN: refused (...)` line verbatim and claim no
review. `review-malformed` means the model answered outside the schema: say so
and do not paraphrase its answer into one. See `docs/scripts/glimmer-run.md`.
