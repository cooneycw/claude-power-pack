<!-- Slot values for `/copilot:auto` (issue #2065).

     The shared lifecycle lives in templates/delegated-driver-core.md; this file
     supplies only what is genuinely Copilot-specific inside it. Render with
     `python3 scripts/delegated-core-vendor.py --write`.

     A slot's value is the EXACT lines between its marker and the next one -
     nothing is stripped, so a trailing blank line here is a trailing blank line
     in the rendered document. A marker immediately followed by the next marker
     is an EMPTY value: a block slot's line is removed entirely, an inline slot
     renders as nothing.
-->
<!-- slot: DRIVER -->
copilot
<!-- slot: DRIVER_TITLE -->
Copilot
<!-- slot: PROMPT_TARGET -->
Copilot
<!-- slot: MODEL_WROTE -->
Copilot wrote
<!-- slot: HARNESS_CMD -->
the env-scrubbed `copilot-run.py exec` runner
<!-- slot: STEP4_STEPLINE -->
Step 4/8: Execute Copilot (delegate implementation via copilot-run.py exec)
<!-- slot: VERIFY_EXTRA_BASH -->
<!-- slot: VERIFY_EXTRA -->
<!-- slot: CAPABILITY_WEB_BULLET -->
- Does closing it require consulting a **live source** - current terms, an
  upstream changelog, a present-day API or price? That is `web`, and
  `copilot-run.py exec` denies `WebFetch` and `WebSearch`.
<!-- slot: STEP2_CALIBRATION -->
<!-- slot: STEP3_EXTRA -->
<!-- slot: STEP5_EMPHASIS -->
**Pre-review tree capture (enrolled repos):** Immediately after committing the
Step 5.1 implementation checkpoint and **BEFORE** inspecting the diff or
writing `## Findings`, capture the before-review tree observation in its own
command so the after-review check brackets the actual review:

```bash
set -euo pipefail
ISSUE_NUM=42
COPILOT_STATE_DIR="${TMPDIR:-/tmp}/copilot-auto-issue-${ISSUE_NUM}"
CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
[ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:-}/scripts/counter-model-receipt.py"
if [ -d docs/measurements/counter-model ]; then
    if [ ! -f "$CM_RECEIPT" ]; then
        echo "ERROR: counter-model-receipt.py missing in enrolled repo" >&2
        exit 1
    fi
    mkdir -p -m 700 "$COPILOT_STATE_DIR"
    python3 "$CM_RECEIPT" review-tree --output "${COPILOT_STATE_DIR}/review-before.json"
fi
```
<!-- slot: STEP5_REVIEW_EXTRA -->
<!-- slot: STEP5_CRITICAL -->
If review finds CRITICAL issues that Copilot cannot fix via re-prompt (e.g., fundamentally wrong approach), STOP and report. Offer to either re-prompt Copilot or hand off to manual implementation.
<!-- slot: STEP5_RECEIPT -->
4. **Record the review as a counter-model receipt (issue #1383, #2065).** This review
   IS the cross-model review for this lane when the Copilot gateway's sealed
   upstream model differs from the reviewing session's model - and the finish
   gate refuses a PR whose branch carries no receipt. Only in a repository that
   already keeps receipts - writing one elsewhere would enrol it:

   ```bash
   set -euo pipefail
   ISSUE_NUM=42
   COPILOT_STATE_DIR="${TMPDIR:-/tmp}/copilot-auto-issue-${ISSUE_NUM}"
   CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
   [ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:-}/scripts/counter-model-receipt.py"
   if [ -d docs/measurements/counter-model ]; then
       if [ ! -f "$CM_RECEIPT" ]; then
           echo "ERROR: counter-model-receipt.py missing in enrolled repo" >&2
           exit 1
       fi
       COPILOT_OUTPUT="$(cat "${COPILOT_STATE_DIR}/latest-exec.path")"
       REVIEW_TREE_BEFORE="${COPILOT_STATE_DIR}/review-before.json"
       REVIEW_TREE_OBS="${COPILOT_STATE_DIR}/review-tree.json"
       python3 "$CM_RECEIPT" review-tree --before "$REVIEW_TREE_BEFORE" \
           --output "$REVIEW_TREE_OBS" --scope full --network unverified
       python3 "$CM_RECEIPT" write --dir docs/measurements/counter-model \
           --issue "$ISSUE_NUM" --branch "$(git branch --show-current)" --status ran \
           --head "$(git rev-parse HEAD)" \
           --implementer-gateway-log "$COPILOT_OUTPUT" \
           --reviewer-session-id "$CLAUDE_CODE_SESSION_ID" \
           --review-tree "$REVIEW_TREE_OBS" \
           --scope full --review-base origin/main \
           --network unverified --review-limitation network-unprobed \
           --local-credentials unknown --required \
           --accepted <findings fixed> --rejected <n> --deferred <n> \
           > "${COPILOT_STATE_DIR}/write-receipt.out"
       NEW_RECEIPT="$(sed -n 's/^COUNTER_MODEL_RECEIPT: //p' "${COPILOT_STATE_DIR}/write-receipt.out")"
       [ -n "$NEW_RECEIPT" ]
       python3 "$CM_RECEIPT" validate --file "$NEW_RECEIPT" --required
       python3 "$CM_RECEIPT" validate --dir docs/measurements/counter-model
       git add "$NEW_RECEIPT"
   fi
   ```

   A refusal (non-zero, no file) means an identity could not be derived - say
   so in the PR body; do not hand-write a receipt to get past the gate.
   On the approver's ruling only, a valid finding left unfixed may be an [accepted limitation](../../../docs/agents/issue-contract.md#supported-scope-and-proportional-prevention).
<!-- slot: FIX_REEXEC -->
3. **Re-execute Copilot** through `copilot-run.py exec` with the fix prompt on
   stdin and a new unique output path outside the checkout:

   ```bash
   set -euo pipefail
   ISSUE_NUM=42
   RETRY_NUM=1
   COPILOT_STATE_DIR="${TMPDIR:-/tmp}/copilot-auto-issue-${ISSUE_NUM}"
   mkdir -p -m 700 "$COPILOT_STATE_DIR"
   COPILOT_OUTPUT="${COPILOT_STATE_DIR}/fix-${RETRY_NUM}-$(date -u +%Y%m%dT%H%M%SZ)-$$.packet"
   python3 ~/.claude/scripts/copilot-run.py exec --model MODEL --cwd /path/to/worktree --output "$COPILOT_OUTPUT" < /path/to/fix-prompt.md
   printf '%s\n' "$COPILOT_OUTPUT" > "${COPILOT_STATE_DIR}/latest-exec.path"
   ```

   Follow Step 4's exit handling and verify exit zero, retained packet
   `identity`, and `tools`.
<!-- slot: FIX_POST_CHILD -->
<!-- slot: FIX_PAYLOAD_CHECK -->
   ```bash
   set -euo pipefail
   ISSUE_NUM=42
   COPILOT_OUTPUT="$(cat "${TMPDIR:-/tmp}/copilot-auto-issue-${ISSUE_NUM}/latest-exec.path")"
   python3 ~/.claude/scripts/copilot-run.py validate --input "$COPILOT_OUTPUT"
   ```
<!-- slot: STEP6_ESCALATION -->
<!-- slot: IMPLEMENTER_TRAILER -->
   - Note Copilot gateway model (`identity`) as implementer in the commit body
<!-- slot: PR_DELEGATION_NOTE -->
     - Note that implementation was delegated via `copilot-run.py exec`
<!-- slot: IMPLEMENTER_SUMMARY -->
  Implementer: Copilot gateway (`copilot-run.py exec`)
<!-- slot: FINAL_SUMMARY_EXTRA -->
<!-- slot: RESUME_EXEC_LINE -->
    /copilot:exec "<prompt>"   (if step 4 failed)
<!-- slot: ERROR_ROWS -->
- **Gateway not ready or quota exhausted:** Stop at step 4, run `/copilot:status`
- **Copilot execution fails (exit 3):** Stop at step 4, inspect closed refusal reason
- **Copilot makes no changes:** Stop at step 4, suggest reviewing the prompt
- **Review finds critical issues:** Stop at step 5, offer to re-prompt or hand off
- **Quality gates fail after retries:** Stop at step 6, show error output
- **Push/PR fails:** Stop at step 7, suggest manual resolution
