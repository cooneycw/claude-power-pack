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
   CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
   [ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py"
   if [ -d docs/measurements/counter-model ] && [ -f "$CM_RECEIPT" ]; then
       python3 "$CM_RECEIPT" write --dir docs/measurements/counter-model \
           --issue "$ISSUE_NUM" --branch "$(git branch --show-current)" --status ran \
           --implementer-gateway-log "$COPILOT_OUTPUT" \
           --reviewer-session-id "$CLAUDE_CODE_SESSION_ID" \
           --scope full --review-base origin/main \
           --network unverified --local-credentials unknown \
           --accepted <findings fixed> --rejected <n> --deferred <n>
       git add docs/measurements/counter-model/*.json
   fi
   ```

   A refusal (non-zero, no file) means an identity could not be derived - say
   so in the PR body; do not hand-write a receipt to get past the gate.
   On the approver's ruling only, a valid finding left unfixed may be an [accepted limitation](../../../docs/agents/issue-contract.md#supported-scope-and-proportional-prevention).
<!-- slot: FIX_REEXEC -->
3. **Re-execute Copilot** through `copilot-run.py exec` with the fix prompt on
   stdin and a new unique output path outside the checkout:

   ```bash
   python3 ~/.claude/scripts/copilot-run.py exec --model MODEL --cwd /path/to/worktree --output /tmp/copilot-fix-42-1.packet < /path/to/fix-prompt.md
   ```

   Follow Step 4's exit handling and verify exit zero, retained packet
   `identity`, and `tools`.
<!-- slot: FIX_POST_CHILD -->
<!-- slot: FIX_PAYLOAD_CHECK -->
   ```bash
   python3 ~/.claude/scripts/copilot-run.py validate --input /tmp/copilot-fix-42-1.packet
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
