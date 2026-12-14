---
description: Full issue lifecycle driven by Antigravity (agy) with plan record, non-skippable approval gate, receipt, quality gates, and PR
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(python3 ~/.claude/scripts/flow-plan-record.py:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(~/.claude/scripts/flow-driver-capability.sh:*), Bash(~/.claude/scripts/flow-worktree-claim.sh:*), Bash(~/.claude/scripts/flow-finish-gate.sh:*), Bash(gh:*), Bash(git:*), Read
---

# Antigravity Auto: Full Issue Lifecycle

Drive the full `/flow:auto` issue lifecycle with Antigravity (`agy`): worktree,
plan record, non-skippable approval gate, implementation, counter-model review
and `schema: 5` receipt, quality gates, PR creation, and plan-record closeout.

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

### Step 1: Preflight, Evidence Route, Issue Read, Worktree, and Plan Start

1. Check readiness with `python3 ~/.claude/scripts/agy-run.py status --json`.
   If exit `3` (`not_ready`), stop and report the exact CLI, login, or `#1886`
   adapter failure.
2. **Establish the viable receipt-evidence route BEFORE writing code:**
   - **Native AGY session lane (required for receipt-grade `#1886` `AgyAdapter`):**
     run inside a native Antigravity CLI session and confirm `ANTIGRAVITY_CONVERSATION_ID`
     resolves to `<brain>/<conversation-id>/.system_generated/logs/transcript_full.jsonl`
     (falling back to `transcript.jsonl`).
   - **Headless `agy-run.py exec` lane (advisory only):** headless `agy -p`
     streams carry `provenance: unattested` (no served model) and **cannot**
     supply implementer evidence for `counter-model-receipt.py write --required`.
     Do not start a receipt-requiring `/agy:auto` run on the headless lane unless
     a receipt-grade implementer session supplies the evidence or an explicit
     skip policy applies.
3. Read the issue (`gh issue view <ISSUE>`) and claim/create an isolated
   worktree off `origin/main` (`~/.claude/scripts/flow-worktree-claim.sh` or
   `git worktree add`).
4. Start the append-only plan record inside the worktree:
   `python3 ~/.claude/scripts/flow-plan-record.py start <ISSUE>`.

### Step 2: Plan Report

Inspect the relevant files and present a concise plan listing:

- Necessity verdict (ELi5 check), Section B evidence, and confirmed receipt-evidence route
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

Execute the approved plan inside the worktree using the evidence route confirmed
in Step 1:

- **Native AGY session lane (receipt-grade):** implement and commit directly in
  the native AGY session, preserving `ANTIGRAVITY_CONVERSATION_ID` for Step 5.
- **Advisory headless lane:** run `python3 ~/.claude/scripts/agy-run.py exec --cwd <WORKTREE> --output <PACKET> --stream-output <STREAM>`, check exit `0`, inspect `tool_errors` and `git status --short` / `git diff --stat`, and retry at most twice on gate failure.

### Step 5: Counter-Model Review, Receipt, Compliance, and Finish Gate

Fail closed if any review-tree snapshot, receipt write, validation, or
enrolment check fails:

1. **Snapshot review tree before independent review (run inside the worktree):**
   ```bash
   GIT_DIR="$(git rev-parse --git-dir)" || exit 1
   RT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agy-review-tree-XXXXXX")" || exit 1
   chmod 700 "$RT_DIR" || exit 1
   printf '%s\n' "$RT_DIR" > "$GIT_DIR/agy-review-tree-dir" || exit 1
   python3 ~/.claude/scripts/counter-model-receipt.py review-tree \
       --output "$RT_DIR/before.json" || exit $?
   ```
   (If using `/codex:code_review`, retain the before/after review-tree files it emits.)
2. **Run independent counter-model review** on the committed branch (a different
   model family, e.g. `/codex:code_review origin/main`), retaining the reviewer's
   session/rollout/transcript evidence and ensuring the reviewer verifies exact
   `git rev-parse HEAD`.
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

1. Push with `git push -u origin <branch>` and open the PR with `gh pr create`
   (`Closes #<ISSUE>`). Never auto-merge without explicit operator authorization.
2. Close the plan record AFTER the PR exists (so `head-check` resolves the open
   PR's HEAD):
   ```bash
   python3 ~/.claude/scripts/flow-plan-record.py finish <ISSUE>
   ```
