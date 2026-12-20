---
description: Full issue lifecycle driven by Antigravity (agy) with plan record, non-skippable approval gate, receipt, quality gates, and PR
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(python3 ~/.claude/scripts/flow-plan-record.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(~/.claude/scripts/flow-driver-capability.sh:*), Bash(~/.claude/scripts/flow-worktree-claim.sh:*), Bash(~/.claude/scripts/flow-finish-gate.sh:*), Bash(gh:*), Bash(git:*), Read
---

# Antigravity Auto: Full Issue Lifecycle

Drive `/flow:auto` with Antigravity (`agy`): worktree, plan record, non-skippable approval, implementation, `schema: 5` receipt, quality gates, PR, closeout. Precondition: git repo + open GitHub `ISSUE` (else `/agy:exec`).

## Capability Contract

```bash
~/.claude/scripts/flow-driver-capability.sh show agy
```

Measured `agy 1.5.30` (`#2057`): `scope=general`, `web=yes`, `container=yes`, `meta=yes`, `cannot=-` (no execution fence on research, web, containers, or docs).

## Lifecycle

### Step 1: Preflight, Evidence Route, Worktree, and Plan Start

1. Run `python3 ~/.claude/scripts/agy-run.py status --json`; exit `3` (`not_ready`) stops and reports the CLI, login, or `#1886` adapter failure.
2. **Confirm receipt-evidence route BEFORE coding:**
   - **Native AGY session (receipt-grade `#1886` `AgyAdapter`):** confirm `ANTIGRAVITY_CONVERSATION_ID` resolves to `<brain>/<conversation-id>/.system_generated/logs/transcript_full.jsonl` (or `transcript.jsonl`).
   - **Headless `agy-run.py exec` (advisory only):** headless `agy -p` carries `provenance: unattested` and **cannot** feed `counter-model-receipt.py write --required` unless a receipt-grade session supplies evidence or a skip policy applies.
3. Read issue (`gh issue view <ISSUE>`), create/claim worktree off `origin/main` (`~/.claude/scripts/flow-worktree-claim.sh` or `git worktree add`), and `cd -- "<WORKTREE>"`.
4. Inside the claimed worktree, start the append-only plan record: `python3 ~/.claude/scripts/flow-plan-record.py start <ISSUE>`.

### Step 2: Plan Report

Present a concise plan listing:

- Necessity verdict (ELI5), Section B evidence, receipt-evidence route
- Section C files to create/modify
- Every `.claude/lanes.md` row
- Verification commands and negative controls

### Step 3: Approve (Non-Skippable Stop)

**STOP for explicit operator approval before writing code.** Approval cannot be skipped (`#784`): refuse `--yes`/`--auto-approve`.

Stamp baseline before editing:

```bash
python3 ~/.claude/scripts/flow-plan-record.py approve <ISSUE> --plan <PLAN_FILE>
```

Never edit `docs/flow-runs/issue-<ISSUE>.md` after approval (`PLAN_RECORD_STABILITY: unchanged`).

### Step 4: Implement via Antigravity

- **Native AGY session (receipt-grade):** implement and commit, preserving `ANTIGRAVITY_CONVERSATION_ID` for Step 5.
- **Advisory headless lane:** run `python3 ~/.claude/scripts/agy-run.py exec --cwd <WORKTREE> --output <PACKET> --stream-output <STREAM>`, check exit `0`, inspect `tool_errors` and `git status --short` / `git diff --stat`, max 2 retries.

### Step 5: Counter-Model Review, Receipt, Compliance, and Finish Gate

Fail closed if any gate, review-tree, receipt, validation, or enrolment check fails:

0. **Run pre-review gates (#2146) inside the claimed worktree** before Pass 1 and code-fix re-reviews (skip plan-record-only edits; push first if gate needs pushed head, #1706):
   ```bash
   cd -- "<WORKTREE>" && ~/.claude/scripts/flow-finish-gate.sh --pre-review
   ```
   Require one anchored `FLOW_FINISH_GATE:` verdict line matching exit (`ok`/0, `warn`/3; warn-and-proceed on `skipped`/4 if no gates). On `fail`/1, exit mismatch, conflicting/interrupted output, or no `FLOW_FINISH_GATE:` verdict line (gate did not run): **STOP**.
1. **Snapshot review tree before independent review (in worktree):**
   ```bash
   GIT_DIR="$(git rev-parse --git-dir)" || exit 1
   RT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agy-review-tree-XXXXXX")" || exit 1
   chmod 700 "$RT_DIR" || exit 1
   printf '%s\n' "$RT_DIR" > "$GIT_DIR/agy-review-tree-dir" || exit 1
   python3 ~/.claude/scripts/counter-model-receipt.py review-tree \
       --output "$RT_DIR/before.json" || exit $?
   ```
   (Retain before/after review-tree files if using `/codex:code_review`.)
2. **Run independent counter-model review** on the committed branch (e.g. `/codex:code_review origin/main`), retaining session/rollout/transcript evidence and exact `git rev-parse HEAD` verification.
3. **Snapshot review tree after review (fresh shell inside the worktree):**
   ```bash
   GIT_DIR="$(git rev-parse --git-dir)" || exit 1
   RT_DIR="$(cat "$GIT_DIR/agy-review-tree-dir" 2>/dev/null || true)"
   [ -n "$RT_DIR" ] && [ -f "$RT_DIR/before.json" ] || { echo "ERROR: missing review-tree before snapshot" >&2; exit 1; }
   python3 ~/.claude/scripts/counter-model-receipt.py review-tree \
       --before "$RT_DIR/before.json" --scope full --network unverified \
       --output "$RT_DIR/after.json" || exit $?
   ```
4. **Write, validate, check enrolment, and commit ONLY the newly generated `schema: 5` receipt (fresh shell):**
   ```bash
   GIT_DIR="$(git rev-parse --git-dir)" || exit 1
   RT_DIR="$(cat "$GIT_DIR/agy-review-tree-dir" 2>/dev/null || true)"
   [ -n "$RT_DIR" ] && [ -f "$RT_DIR/after.json" ] || { echo "ERROR: missing review-tree after snapshot" >&2; exit 1; }
   HEAD_SHA="$(git rev-parse HEAD)" || exit $?
   BRANCH="$(git rev-parse --abbrev-ref HEAD)" || exit $?
   WRITE_OUT="$(python3 ~/.claude/scripts/counter-model-receipt.py write --required \
       --issue <ISSUE> --branch "$BRANCH" --status ran --scope full \
       --network unverified --review-limitation network-unprobed \
       --review-base origin/main --head "$HEAD_SHA" \
       --implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID" \
       --reviewer-rollout "<REVIEWER_ROLLOUT_PATH>" \
       --review-tree "$RT_DIR/after.json")" || exit $?
   RECEIPT_PATH="$(printf '%s\n' "$WRITE_OUT" | sed -n 's/^COUNTER_MODEL_RECEIPT: //p' | tail -1)"
   [ -n "$RECEIPT_PATH" ] && [ -f "$RECEIPT_PATH" ] || exit 1
   python3 ~/.claude/scripts/counter-model-receipt.py validate || exit $?
   ENROL_RC=0
   python3 ~/.claude/scripts/counter-model-receipt.py enrolment --branch "$BRANCH" || ENROL_RC=$?
   if [ "$ENROL_RC" -ne 10 ] && [ "$ENROL_RC" -ne 11 ]; then
       echo "ERROR: counter-model enrolment failed (exit $ENROL_RC)" >&2
       exit 1
   fi
   git add -- "$RECEIPT_PATH" || exit $?
   git commit --only -m "chore(receipt): record counter-model review receipt (Refs #<ISSUE>)" -- "$RECEIPT_PATH" || exit $?
   ```
   (Pass `--implementer-agy-transcript <PATH>` when supplying an explicit native
   transcript file instead of `--implementer-agy-conversation-id`.)
5. **Check standalone plan compliance BEFORE the finish gate:**
   ```bash
   python3 ~/.claude/scripts/flow-plan-record.py compliance <ISSUE>
   ```
6. **Run the full finish gate:**
   ```bash
   umask 022 && ./scripts/flow-finish-gate.sh
   ```

### Step 6: Push, Open PR, and Close Plan Record

Once `FLOW_FINISH_GATE: ok` succeeds:

1. Push (`git push -u origin <branch>`) and open the PR (`gh pr create`, `Closes #<ISSUE>`). Never auto-merge without explicit authorization.
2. Close the plan record AFTER the PR exists (for `head-check`):
   ```bash
   python3 ~/.claude/scripts/flow-plan-record.py finish <ISSUE>
   ```

### Final Summary

<!-- closing-report-surface -->

Follow [the closing-report contract](../../../docs/agents/closing-report-contract.md) with three sections in order:

1. `## TO-DO (owner)` - FIRST and always present (`Nothing blocking.` when none; decisions only, not FYIs).
2. `## In plain language` - what was wrong, why it mattered, what improved (`/flow:eli5` Section A floor).
3. `## Evidence` - status lines, red-case results, gate output, review dispositions, and CI.
