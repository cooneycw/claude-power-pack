---
description: Have the self-hosted Glimmer model review the branch's committed diff read-only in the shared findings schema
allowed-tools: Bash(python3 scripts/glimmer-run.py code-review:*), Bash(gh issue view:*), Read
---

# Review through Glimmer

Have Glimmer, the model the owner hosts, review the branch's committed diff
read-only through `glimmer-run.py`, in the `/codex:code_review` contract: a
`## Findings` section whose findings each carry `Kind`, `File`, `Issue` and
`Suggestion`, and a `## Red cases` section. The review is ADVISORY: it writes no counter-model
receipt and is not evidence for a merge gate. Recording one is #2258.

**Until #2259 this runs from a CPP checkout only.** The runner is not installed
under `~/.claude/scripts/`. Run it from the root of the Claude Power Pack
checkout and point `--root` at the repository under review.

Commit first: the runner refuses a dirty checkout and reviews only committed
content in a private read-only snapshot. Resolve the base (default
`origin/main`) and the linked issue from the user's instructions.

The issue belongs to the repository under review, not to the CPP checkout you
are standing in. Name that repository explicitly; ask the user for `OWNER/NAME`
if their instructions do not give it:

```bash
gh issue view ISSUE --repo OWNER/NAME --json title,body --jq '.title + "\n\n" + .body'
```

If that fails, stop and report it; never review without task context. Do not
write the issue text to a file: pass what the command printed to the runner on
stdin, as a quoted here-document, so nothing is left in a shared directory.
Choose a new output path outside the repository; the packet is written at mode
0600:

```bash
python3 scripts/glimmer-run.py code-review --root REPOSITORY --base BASE --output /tmp/glimmer-review-UNIQUE.json <<'CONTEXT'
ISSUE TITLE AND BODY
CONTEXT
```

A large diff needs `--timeout` above the default 900 seconds.

The endpoint comes from `GLIMMER_BASE_URL`, never the session's
`ANTHROPIC_BASE_URL`, and must be loopback. Do not pass `--allow-non-loopback`
unless the user asks for it by name.

On exit 0, relay the packet's `answer` verbatim, attributed to
`model.requested` on the packet's own `network` label (never write "local"
yourself; if `endpoint.non_loopback_override` is true, say the prompt and the
source went to a non-loopback address). Then add labelled triage of each
finding: agree, disagree with the reason, or defer. The runner has checked the
answer's shape; it has not checked that any finding is true.

On exit 3, report the `GLIMMER_RUN: refused (...)` line verbatim and claim no
review. `review-malformed`, `review-missing-field` and
`review-missing-red-cases` mean the model answered outside the contract: say
so and do not paraphrase its answer into one. See `docs/scripts/glimmer-run.md`.
