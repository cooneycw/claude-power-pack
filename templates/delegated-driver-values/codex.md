<!-- Slot values for `/codex:auto` (issue #1011).

     The shared lifecycle lives in templates/delegated-driver-core.md; this file
     supplies only what is genuinely Codex-specific inside it. Render with
     `python3 scripts/delegated-core-vendor.py --write`.

     A slot's value is the EXACT lines between its marker and the next one -
     nothing is stripped, so a trailing blank line here is a trailing blank line
     in the rendered document. A marker immediately followed by the next marker
     is an EMPTY value: a block slot's line is removed entirely, an inline slot
     renders as nothing.
-->
<!-- slot: DRIVER -->
codex
<!-- slot: DRIVER_TITLE -->
Codex
<!-- slot: PROMPT_TARGET -->
Codex
<!-- slot: MODEL_WROTE -->
Codex wrote
<!-- slot: HARNESS_CMD -->
the managed Codex runner
<!-- slot: STEP4_STEPLINE -->
Step 4/8: Execute Codex (delegate implementation to Codex CLI)
<!-- slot: VERIFY_EXTRA_BASH -->
<!-- slot: VERIFY_EXTRA -->
<!-- slot: CAPABILITY_WEB_BULLET -->
- Does closing it require consulting a **live source** - current terms, an
  upstream changelog, a present-day API or price? That is `web`, and this driver
  has none.
<!-- slot: STEP2_CALIBRATION -->
<!-- slot: STEP3_EXTRA -->
<!-- slot: STEP5_EMPHASIS -->
<!-- slot: STEP5_REVIEW_EXTRA -->
<!-- slot: STEP5_CRITICAL -->
If review finds CRITICAL issues that Codex cannot fix via re-prompt (e.g., fundamentally wrong approach), STOP and report. Offer to either re-prompt Codex or hand off to manual implementation.
<!-- slot: STEP5_RECEIPT -->
4. **Record the review as a counter-model receipt (issue #1383).** This review
   IS the cross-model review for this lane - Codex implemented, this Claude
   session reviewed - and the finish gate refuses a PR
   whose branch carries no receipt. Select independent per-role evidence (schema 5): the
   implementer is derived from the Step 4 exec stream and the rollout its thread
   names, the reviewer from this session's transcript. Never record it as a skip
   and never as a `/codex:code_review` run. Only in a repository that already keeps
   receipts - writing one elsewhere would enrol it:

   ```bash
   CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
   [ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py"
   if [ -d docs/measurements/counter-model ] && [ -f "$CM_RECEIPT" ]; then
       python3 "$CM_RECEIPT" write --dir docs/measurements/counter-model \
           --issue "$ISSUE_NUM" --branch "$(git branch --show-current)" --status ran \
           --implementer-exec-log "$CODEX_OUTPUT" \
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
3. **Re-execute Codex** through the Step 4 runner. Write the fix prompt to a
   file outside the checkout. Pass the issue number and retry number after
   the worktree and prompt file.

   ```bash
   ~/.claude/scripts/codex-auto-run.sh /path/to/worktree /path/to/fix-prompt.md 42 1
   ```

   The runner uses the session's sandbox setting, checks the worktree after
   the child returns, and keeps retry stderr beside the retry JSONL. Follow
   Step 4's exit handling and pass the final reported path and child exit code
   as literal values to the payload checker.
<!-- slot: FIX_POST_CHILD -->
<!-- slot: FIX_PAYLOAD_CHECK -->
   ```bash
   ~/.claude/scripts/delegated-run-check.sh /tmp/codex-fix-42-1.jsonl 0 --lane codex --expect-tools
   ```
<!-- slot: STEP6_ESCALATION -->
<!-- slot: IMPLEMENTER_TRAILER -->
   - Note Codex as implementer in the commit body
<!-- slot: PR_DELEGATION_NOTE -->
     - Note that implementation was delegated to Codex CLI
<!-- slot: IMPLEMENTER_SUMMARY -->
  Implementer: Codex CLI (managed runner)
<!-- slot: FINAL_SUMMARY_EXTRA -->
<!-- slot: RESUME_EXEC_LINE -->
    /codex:exec "<prompt>"   (if step 4 failed)
<!-- slot: ERROR_ROWS -->
- **Codex not installed:** Stop at step 4, suggest `npm install -g @openai/codex`
- **Codex execution fails:** Stop at step 4, show last 20 lines of JSONL output
- **Codex makes no changes:** Stop at step 4, suggest reviewing the prompt
- **Review finds critical issues:** Stop at step 5, offer to re-prompt or hand off
- **Quality gates fail after retries:** Stop at step 6, show error output
- **Push/PR fails:** Stop at step 7, suggest manual resolution
