---
description: Review a committed source snapshot through Copilot with gateway-log model evidence
allowed-tools: Bash(python3 ~/.claude/scripts/copilot-run.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Read
---

# Review through Copilot

Run a read-only Claude Code child on the user's session gateway and retain
evidence for a counter-model receipt. Use the paired `copilot-run.py` and
`counter-model-receipt.py` from one CPP installation. This command shares the
session's gateway request allowance and uses its staged gateway URL/key only.
Never print credentials, put them in arguments, or pass a GitHub/Copilot token.

Run both helpers with the tool's working directory set to the source repository.
Resolve the requested model and review base from the user's instructions or
the session's recorded selection. Ask for missing information. Commit the
implementation checkpoint first. Choose a new output path outside the source
repository, then pass the review instructions on stdin:

```bash
python3 ~/.claude/scripts/copilot-run.py code-review --model MODEL --root REPOSITORY --base BASE --output /tmp/copilot-review-UNIQUE.packet
```

The helper captures before/after source observations and the canonical patch,
materializes a private read-only committed snapshot, and fixes the child tool
set to Read/Grep/Glob. Edit/Write/NotebookEdit/Bash/WebFetch are denied by the
invocation. The child starts from an empty environment with an explicit
allowlist and retry cap zero. Ambient hooks, MCP, settings and slash commands
are disabled. Untracked changes, tracked edits, symlinks and submodules cannot
supply receipt-bound review content. The child cannot run a Bash HEAD probe;
the receipt binds the launcher's observed snapshot instead.

Require exit zero. Read the packet's answer, attributed to its gateway-derived
`identity`. Address actionable findings and obtain a fresh review after code
changes. Keep the packet until the receipt writer has consumed it.

Write the receipt with the real implementer's runtime evidence selector,
the exact reviewed checkpoint, and the same base:

```bash
python3 ~/.claude/scripts/counter-model-receipt.py write --issue ISSUE --branch BRANCH --status ran --head HEAD --review-base BASE --reviewer-gateway-log /tmp/copilot-review-UNIQUE.packet --scope full --network unverified --local-credentials unknown --review-limitation network-unprobed --required
```

Add exactly one implementer selector: `--implementer-session-id` for Claude,
`--implementer-thread-id` or `--implementer-rollout` for Codex, or another
supported measured-evidence selector. Never supply a typed implementing model.
Supply actual pass and finding counts using the writer's supported fields.
The writer requires a different upstream reviewing model, re-fetches the
sealed gateway record with the session's own key, verifies the source snapshot,
and refuses changed source, missing evidence or mismatched request identities.
Validation of an already retained receipt checks structure without a live
re-authentication claim. Full snapshot scope does not establish network fencing
or credential-read isolation; record the stated unprobed limitation.

If either helper fails, report unavailable and claim no receipt. Do not use
the transcript's model echo as a fallback, invent a Bash probe, or label a
partial review full. The exact gateway schema is pending committed producer
fixture qualification under CPP #2036. Owner approval of the model-proof
interface is recorded under Kyle #3009; local fake-gateway tests alone do not
qualify a deployed service.
