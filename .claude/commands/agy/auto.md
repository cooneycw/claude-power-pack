---
description: Full issue lifecycle driven by Antigravity (agy) with plan record, non-skippable approval gate, receipt, quality gates, and PR
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(python3 ~/.claude/scripts/flow-plan-record.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(~/.claude/scripts/flow-driver-capability.sh:*), Bash(~/.claude/scripts/flow-worktree-claim.sh:*), Bash(~/.claude/scripts/flow-finish-gate.sh:*), Bash(gh:*), Bash(git:*), Read
---

# Antigravity Auto: Full Issue Lifecycle

Drive the full `/flow:auto` issue lifecycle with Antigravity (`agy`): worktree,
plan record, non-skippable approval gate, implementation, counter-model review
and receipt, quality gates, and PR creation.

Precondition: an existing git repository and a filed GitHub issue (`ISSUE`). For
greenfield or ad-hoc tasks with no issue, use `/agy:exec`.

## Capability Contract

Consult the canonical driver capability declaration before building any plan:

```bash
~/.claude/scripts/flow-driver-capability.sh show agy
```

Measured `agy 1.5.30` capabilities (`#2057`): `scope=general`, `web=yes`,
`container=yes`, `meta=yes`, `cannot=-`. Antigravity has no execution fence on
research, web lookup, containers, or orchestration docs.

## Lifecycle

### Step 1: Preflight, Issue Read, Worktree, and Plan Start

1. Check readiness with `python3 ~/.claude/scripts/agy-run.py status --json`.
   If exit `3` (`not_ready`), stop and report the exact CLI, login, or `#1886`
   adapter failure.
2. Read the issue (`gh issue view <ISSUE>`) and claim/create an isolated
   worktree off `origin/main` (`~/.claude/scripts/flow-worktree-claim.sh` or
   `git worktree add`).
3. Start the append-only plan record inside the worktree:
   `python3 ~/.claude/scripts/flow-plan-record.py start <ISSUE>`.

### Step 2: Plan Report

Inspect the relevant files and present a concise plan listing:

- Necessity verdict (ELi5 check) and Section B evidence
- Exact files to create or modify (Section C)
- Every lane row from `.claude/lanes.md`
- Verification commands and negative controls

### Step 3: Approve (Non-Skippable Stop)

**STOP here and wait for explicit operator approval before AGY writes any code.**
This pause has no bypass (`#784`): if `--yes` or `--auto-approve` is passed,
recognize the flag only to state that the approval gate cannot be skipped.

After explicit approval, stamp the baseline before editing code:

```bash
python3 ~/.claude/scripts/flow-plan-record.py approve <ISSUE> --plan <PLAN_FILE>
```

Never edit `docs/flow-runs/issue-<ISSUE>.md` after approval (`PLAN_RECORD_STABILITY: unchanged`).

### Step 4: Implement via Antigravity

Execute the approved plan inside the worktree:

- **One-shot headless lane:** run `python3 ~/.claude/scripts/agy-run.py exec --cwd <WORKTREE> --output <PACKET> --stream-output <STREAM>` with the approved plan prompt on stdin. Check exit `0`, inspect `tool_errors` and `git status --short` / `git diff --stat`, and retry at most twice with concrete error context if checks fail.
- **Native AGY session lane:** when running directly inside a native Antigravity CLI session, preserve the conversation ID (`ANTIGRAVITY_CONVERSATION_ID`) so `#1886`'s `AgyAdapter` can attest the served model from `<brain>/<conversation-id>/.system_generated/logs/transcript_full.jsonl`.

### Step 5: Counter-Model Review, Receipt, Compliance, and Finish Gate

1. Run an independent counter-model review on the committed branch (for example
   `/codex:code_review origin/main` or a different model class).
2. Record the `schema: 5` counter-model receipt via `counter-model-receipt.py write`:
   - For native AGY implementation evidence, pass `--implementer-agy-conversation-id <ID>`
     (or `--implementer-agy-transcript <PATH>`) so `#1886`'s `AgyAdapter` binds
     the served model from native transcripts.
   - Note: headless `agy -p --output-format stream-json` carries no served-model
     identity (`provenance: unattested`) and cannot supply receipt evidence.
3. Verify plan compliance (`python3 ~/.claude/scripts/flow-plan-record.py finish <ISSUE>`)
   and run the full finish gate (`umask 022 && ./scripts/flow-finish-gate.sh`).

### Step 6: Push and Open PR

Once `FLOW_FINISH_GATE: ok` succeeds, push with `git push -u origin <branch>`
and open the PR with `gh pr create` (`Closes #<ISSUE>`). Never auto-merge
without explicit operator authorization.
