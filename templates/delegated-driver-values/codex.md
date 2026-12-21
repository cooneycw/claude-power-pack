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
**Pre-review tree capture (enrolled repos):** Immediately after committing the
Step 5.1 implementation checkpoint and **BEFORE** running the standalone
`git rev-parse HEAD` probe, inspecting the diff, or writing `## Findings`,
capture the before-review tree observation outside the checkout in its own
command (after any fix commit, keep `REVIEW_ENROLLED`, remove the superseded
`REVIEW_STATE_DIR`, and repeat both before- and after-review observations):

```bash
set -euo pipefail
CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
[ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}"
for _cm_comp in docs docs/measurements docs/measurements/counter-model; do
    if [ -L "$_cm_comp" ]; then
        echo "ERROR: unsafe symlink at receipt directory component: $_cm_comp" >&2
        exit 1
    fi
    if [ -d "$_cm_comp" ] && [ ! -x "$_cm_comp" ]; then
        echo "ERROR: unsearchable receipt directory component: $_cm_comp" >&2
        exit 1
    fi
done
if [ -d docs/measurements/counter-model ]; then
    if [ -z "$CM_RECEIPT" ] || [ ! -f "$CM_RECEIPT" ]; then
        echo "ERROR: counter-model-receipt.py missing in enrolled repo" >&2
        exit 1
    fi
    _cm_repo_real="$(cd "$(git rev-parse --show-toplevel)" && pwd -P)"
    _cm_tmp_parent="${TMPDIR:-/tmp}"
    _cm_tmp_real="$(cd "$_cm_tmp_parent" 2>/dev/null && pwd -P)" || {
        echo "ERROR: TMPDIR does not resolve to an existing directory" >&2
        exit 1
    }
    case "$_cm_tmp_real/" in
        "$_cm_repo_real/"*)
            echo "ERROR: TMPDIR resolves inside the checkout; set TMPDIR outside the repository" >&2
            exit 1
            ;;
    esac
    REVIEW_STATE_DIR="$(mktemp -d "${_cm_tmp_real%/}/codex-review-XXXXXX")"
    python3 "$CM_RECEIPT" review-tree --output "${REVIEW_STATE_DIR}/review-before.json"
    printf 'REVIEW_ENROLLED=1\n'
    printf 'REVIEW_STATE_DIR=%s\n' "$REVIEW_STATE_DIR"
else
    if [ "${REVIEW_ENROLLED:-0}" = "1" ]; then
        echo "ERROR: docs/measurements/counter-model disappeared after earlier enrolment" >&2
        exit 1
    fi
    _cm_git_dir="$(git rev-parse --absolute-git-dir)"
    for _cm_prior_ref in "$(git merge-base origin/main HEAD 2>/dev/null || true)" "$(cat "$_cm_git_dir/delegated-pre-exec-head" 2>/dev/null || true)"; do
        if [ -n "$_cm_prior_ref" ] && [ -n "$(git ls-tree -d --name-only "$_cm_prior_ref" -- docs/measurements/counter-model 2>/dev/null)" ]; then
            echo "ERROR: docs/measurements/counter-model disappeared after earlier enrolment" >&2
            exit 1
        fi
    done
    printf 'REVIEW_ENROLLED=0\n'
fi
```
<!-- slot: STEP5_REVIEW_EXTRA -->
<!-- slot: STEP5_CRITICAL -->
If review finds CRITICAL issues that Codex cannot fix via re-prompt (e.g., fundamentally wrong approach), STOP and report. Offer to either re-prompt Codex or hand off to manual implementation.
<!-- slot: STEP5_RECEIPT -->
4. **Record the review as a counter-model receipt (issues #1383, #2138).** This review
   IS the cross-model review for this lane - Codex implemented, this Claude
   session reviewed - and the finish gate refuses a PR
   whose branch carries no receipt. Select independent per-role evidence (schema 5): the
   implementer is derived from the Step 4 exec stream and the rollout its thread
   names, the reviewer from this session's transcript. Never record it as a skip
   and never as a `/codex:code_review` run. Only in a repository that already keeps
   receipts - writing one elsewhere would enrol it. Carry forward `ISSUE_NUM`,
   `CODEX_OUTPUT`, `PASSES` (explicit cumulative review pass count),
   `REVIEW_ENROLLED`, and `REVIEW_STATE_DIR` (from the pre-review capture above):

   ```bash
   set -euo pipefail
   CM_RECEIPT=~/.claude/scripts/counter-model-receipt.py
   [ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}"
   for _cm_comp in docs docs/measurements docs/measurements/counter-model; do
       if [ -L "$_cm_comp" ]; then
           echo "ERROR: unsafe symlink at receipt directory component: $_cm_comp" >&2
           exit 1
       fi
       if [ -d "$_cm_comp" ] && [ ! -x "$_cm_comp" ]; then
           echo "ERROR: unsearchable receipt directory component: $_cm_comp" >&2
           exit 1
       fi
   done
   if [ -d docs/measurements/counter-model ] || [ -n "${REVIEW_STATE_DIR:-}" ] || [ "${REVIEW_ENROLLED:-0}" = "1" ]; then
       if [ ! -d docs/measurements/counter-model ]; then
           echo "ERROR: docs/measurements/counter-model disappeared after pre-review capture" >&2
           exit 1
       fi
       if [ -z "$CM_RECEIPT" ] || [ ! -f "$CM_RECEIPT" ]; then
           echo "ERROR: counter-model-receipt.py missing in enrolled repo" >&2
           exit 1
       fi
       : "${PASSES:?set PASSES to the cumulative review pass count}"
       case "$PASSES" in
           ''|*[!0-9]*|0)
               echo "ERROR: PASSES must be a positive integer" >&2
               exit 1
               ;;
       esac
       if [ -z "${REVIEW_STATE_DIR:-}" ] || [ -L "$REVIEW_STATE_DIR" ] || [ ! -d "$REVIEW_STATE_DIR" ] || [ ! -O "$REVIEW_STATE_DIR" ]; then
           echo "ERROR: missing or unsafe REVIEW_STATE_DIR from pre-review capture" >&2
           exit 1
       fi
       _cm_repo_real="$(cd "$(git rev-parse --show-toplevel)" && pwd -P)"
       _cm_state_real="$(cd "$REVIEW_STATE_DIR" 2>/dev/null && pwd -P)" || {
           echo "ERROR: REVIEW_STATE_DIR cannot be resolved" >&2
           exit 1
       }
       case "$_cm_state_real/" in
           "$_cm_repo_real/"*)
               echo "ERROR: REVIEW_STATE_DIR resolves inside the checkout" >&2
               exit 1
               ;;
       esac
       set +f
       shopt -u failglob 2>/dev/null || true
       unset GLOBIGNORE
       for _cm_entry in docs/measurements/counter-model/*.json docs/measurements/counter-model/.*.json docs/measurements/counter-model/.json; do
           [ -e "$_cm_entry" ] || [ -L "$_cm_entry" ] || continue
           if [ -L "$_cm_entry" ] || [ ! -f "$_cm_entry" ]; then
               echo "ERROR: unsafe receipt entry: $_cm_entry" >&2
               exit 1
           fi
       done
       REVIEW_TREE_BEFORE="${REVIEW_STATE_DIR}/review-before.json"
       REVIEW_TREE_OBS="${REVIEW_STATE_DIR}/review-tree.json"
       WRITE_OUT="${REVIEW_STATE_DIR}/write-receipt.out"
       if [ -L "$REVIEW_TREE_BEFORE" ] || [ ! -f "$REVIEW_TREE_BEFORE" ]; then
           echo "ERROR: missing or unsafe review-before.json" >&2
           exit 1
       fi
       if [ -L "$REVIEW_TREE_OBS" ] || [ -e "$REVIEW_TREE_OBS" ] || [ -L "$WRITE_OUT" ] || [ -e "$WRITE_OUT" ]; then
           echo "ERROR: stale or unsafe output path in REVIEW_STATE_DIR" >&2
           exit 1
       fi
       python3 "$CM_RECEIPT" review-tree --before "$REVIEW_TREE_BEFORE" \
           --output "$REVIEW_TREE_OBS" --scope full --network unverified
       python3 "$CM_RECEIPT" write --dir docs/measurements/counter-model \
           --issue "$ISSUE_NUM" --branch "$(git branch --show-current)" --status ran \
           --head "$(git rev-parse HEAD)" \
           --implementer-exec-log "$CODEX_OUTPUT" \
           --reviewer-session-id "$CLAUDE_CODE_SESSION_ID" \
           --review-tree "$REVIEW_TREE_OBS" \
           --scope full --review-base origin/main \
           --network unverified --review-limitation network-unprobed \
           --local-credentials unknown --required \
           --passes "${PASSES:-1}" --accepted <findings fixed> --rejected <n> --deferred <n> \
           > "$WRITE_OUT"
       NEW_RECEIPT="$(sed -n 's/^COUNTER_MODEL_RECEIPT: //p' "$WRITE_OUT")"
       case "$NEW_RECEIPT" in
           docs/measurements/counter-model/*.json)
               [ "${NEW_RECEIPT#docs/measurements/counter-model/}" = "${NEW_RECEIPT##*/}" ]
               ;;
           *)
               echo "ERROR: unexpected receipt path: $NEW_RECEIPT" >&2
               exit 1
               ;;
       esac
       if [ -L "$NEW_RECEIPT" ] || [ ! -f "$NEW_RECEIPT" ]; then
           echo "ERROR: receipt writer did not emit a valid receipt file" >&2
           exit 1
       fi
       _cm_cleanup_receipt=1
       trap '[ "$_cm_cleanup_receipt" -eq 1 ] && [ -n "${NEW_RECEIPT:-}" ] && [ ! -L "$NEW_RECEIPT" ] && rm -f -- "$NEW_RECEIPT"' EXIT
       python3 "$CM_RECEIPT" validate --file "$NEW_RECEIPT" --required
       python3 "$CM_RECEIPT" validate --dir docs/measurements/counter-model
       git add -- "$NEW_RECEIPT"
       _cm_cleanup_receipt=0
       rm -f -- "$REVIEW_TREE_BEFORE" "$REVIEW_TREE_OBS" "$WRITE_OUT"
       rmdir -- "$REVIEW_STATE_DIR" 2>/dev/null || true
   else
       _cm_git_dir="$(git rev-parse --absolute-git-dir)"
       for _cm_prior_ref in "$(git merge-base origin/main HEAD 2>/dev/null || true)" "$(cat "$_cm_git_dir/delegated-pre-exec-head" 2>/dev/null || true)"; do
           if [ -n "$_cm_prior_ref" ] && [ -n "$(git ls-tree -d --name-only "$_cm_prior_ref" -- docs/measurements/counter-model 2>/dev/null)" ]; then
               echo "ERROR: docs/measurements/counter-model disappeared after earlier enrolment" >&2
               exit 1
           fi
       done
   fi
   ```

   A refusal (non-zero, no file) means an identity could not be derived - say
   so in the PR body; do not hand-write a receipt to get past the gate.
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
