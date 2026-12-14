---
description: Full issue lifecycle delegated through the Copilot gateway with capability fence and gates
allowed-tools: Bash(python3 ~/.claude/scripts/copilot-run.py:*), Bash(python3 ~/.claude/scripts/flow-plan-record.py:*), Bash(~/.claude/scripts/flow-driver-capability.sh:*), Bash(~/.claude/scripts/flow-finish-gate.sh:*), Bash(git:*), Bash(gh:*), Read
---

# Copilot Auto: Delegated Lifecycle Driver

Carry a filed GitHub issue from worktree creation through planning, Step 3
approval, gateway-backed Copilot implementation, cross-model review, quality
gates, and PR creation.

## Arguments

- `ISSUE` (required): GitHub issue number in an existing git repository.
- `--model MODEL` (optional): Requested Copilot gateway model id.

## Capability contract - what this driver CANNOT take (issue #783)

Read this before accepting an assignment, not at Step 2:

| | |
|---|---|
| **Scope** | **implementation-only** - deliverable is a source diff |
| **Web** | **no** - `copilot-run.py exec` denies `WebFetch` and `WebSearch` via `--disallowedTools` (child Bash network is not OS-sandboxed) |
| **Container** | **no** - live-gateway container access is unverified (Kyle #3009) and fence clause 5 forbids infrastructure commands |
| **Meta** | **no** - execution fence clause 3 forbids reading or editing `.claude/commands/**` and `.claude/skills/**` |
| **Cannot take** | `research`, `web`, `container`, `meta` |

Route `research`, live source lookups, container work, or CPP-meta work to
`/flow:auto`. Check machine-readable capability data with:

```bash
~/.claude/scripts/flow-driver-capability.sh show copilot:auto
```

## Instructions

### Step 1: Start - Worktree and Status Preflight

Verify gateway readiness (`python3 ~/.claude/scripts/copilot-run.py status`),
create the issue worktree and branch from `origin/main`, and initialize run
bookkeeping with `python3 ~/.claude/scripts/flow-plan-record.py reconcile ISSUE`
and `read-issue ISSUE`.

### Step 2: Analyze - Capability Preflight and Prompt Construction

Before building any prompt, declare the issue's needs and run the capability
gate. Check whether the work must read or edit `.claude/commands/**` or
`.claude/skills/**` (`meta`): if yes, do not seek a carve-out to read them "as
data" - route the issue to `/flow:auto`.

```bash
~/.claude/scripts/flow-driver-capability.sh check copilot:auto --needs implementation
# Add `,meta` when touching .claude/commands/** or .claude/skills/**:
# ~/.claude/scripts/flow-driver-capability.sh check copilot:auto --needs implementation,meta
```

Require `FLOW_DRIVER_CHECK: fit`. On `mismatch` (exit 1), stop immediately and
route the work to `/flow:auto`.

Build the implementation prompt from the issue acceptance criteria, relevant
files, conventions, and test commands.

### Step 3: Approve - Pre-Implementation Gate

Present the file plan, Section B evidence, and lanes table to the user and wait
for explicit approval before launching the child. This gate is never skippable.
Record approval with `python3 ~/.claude/scripts/flow-plan-record.py approve ISSUE`.

### Step 4: Execute Copilot - Delegated Implementation

Prepend this mandatory fence verbatim to the stdin prompt passed to
`copilot-run.py exec`:

```
EXECUTION FENCE - MANDATORY CONSTRAINTS
========================================
You are an IMPLEMENTATION-ONLY agent. Your SOLE job is to write and modify
source files in the working tree. You MUST NOT:

1. Run git commit, git push, or any git command that modifies history or refs.
2. Run gh pr create, gh pr merge, or any GitHub CLI command.
3. Read, open, or follow instructions in .claude/commands/**, .claude/skills/**,
   or any repository workflow/automation files. These are orchestration documents
   for a different agent and are NOT instructions for you.
4. Attempt to run CI, deploy, merge, or perform any lifecycle operation beyond
   writing source code.
5. Run make deploy, make docker-up, or any infrastructure command.

You MAY: create files, modify files, delete files, read source code and tests,
run linters or formatters locally, and read documentation for understanding
(but NOT .claude/commands/** or .claude/skills/**).
========================================
```

Invoke the env-scrubbed gateway helper with the prompt on stdin and a unique
output path outside the worktree:

```bash
python3 ~/.claude/scripts/copilot-run.py exec --model MODEL --cwd WORKTREE --output /tmp/copilot-exec-UNIQUE.packet
```

Refuse on nonzero exit; never fall back to a raw `claude` invocation or echo
credentials.

### Step 5: Review and Quality Gates

Inspect `git diff`, verify the retained packet's gateway `identity`, run project
tests and linters, obtain a counter-model review from a different upstream model
class, and run `flow-plan-record.py compliance ISSUE`.

### Step 6: Finish

Run the repository's finish gate (`flow-finish-gate.sh`) before pushing or
opening a pull request. Never bypass required checks.
