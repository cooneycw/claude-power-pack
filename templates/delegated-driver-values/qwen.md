<!-- Slot values for `/qwen:auto` (issue #1011).

     The shared lifecycle lives in templates/delegated-driver-core.md; this file
     supplies only what is genuinely Qwen-specific inside it. Render with
     `python3 scripts/delegated-core-vendor.py --write`.

     A slot's value is the EXACT lines between its marker and the next one -
     nothing is stripped, so a trailing blank line here is a trailing blank line
     in the rendered document. A marker immediately followed by the next marker
     is an EMPTY value: a block slot's line is removed entirely, an inline slot
     renders as nothing.
-->
<!-- slot: DRIVER -->
qwen
<!-- slot: DRIVER_TITLE -->
Qwen
<!-- slot: PROMPT_TARGET -->
the Qwen model
<!-- slot: MODEL_WROTE -->
the local Qwen model wrote
<!-- slot: HARNESS_CMD -->
the `qwen` harness
<!-- slot: STEP4_STEPLINE -->
Step 4/8: Execute Qwen (delegate implementation to local Qwen via Qwen Code CLI)
<!-- slot: VERIFY_EXTRA_BASH -->
<!-- slot: VERIFY_EXTRA -->
<!-- slot: CAPABILITY_WEB_BULLET -->
- Does closing it require consulting a **live source** - current terms, an
  upstream changelog, a present-day API or price? That is `web`, and this lane
  provides no retrieval tool.
<!-- slot: STEP2_CALIBRATION -->
   **Local-model calibration:** a locally hosted ~35B-A3B model is markedly weaker
   than a frontier cloud model. Compensate in the prompt:
   - Be more explicit and concrete than you would be for Codex - name the exact
     files to modify, the function signatures involved, and the expected behavior.
   - Prefer smaller, sharply scoped changes. If the issue is broad, decompose it
     and consider warning the user that `/flow:auto` or `/codex:auto` may fit better.
   - Repeat the most important constraint at the END of the prompt as well as
     the beginning; small models weight prompt endings heavily.

<!-- slot: STEP3_EXTRA -->
<!-- slot: STEP5_EMPHASIS -->
**This step carries more weight than in `/codex:auto`** - a local 35B-A3B model
produces plausible-but-wrong code at a higher rate than a frontier model.
Review the diff line by line, not just structurally.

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
    REVIEW_STATE_DIR="$(mktemp -d "${_cm_tmp_real%/}/qwen-review-XXXXXX")"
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
   - Hallucination: Does it call functions, imports, or APIs that do not exist
     in this codebase? (The most common local-model failure mode.)
<!-- slot: STEP5_CRITICAL -->
If review finds CRITICAL issues that a re-prompt cannot fix (fundamentally
wrong approach), STOP and report. Offer to re-prompt Qwen, escalate to
`/codex:auto`, or hand off to manual implementation.
<!-- slot: STEP5_RECEIPT -->
4. **Record the review as a counter-model receipt (issues #1383, #1454, #2138).** This
   review IS the cross-model review for this lane - Qwen Code implemented, this
   Claude session reviewed - and the finish gate refuses a PR whose branch
   carries no receipt. Select independent per-role evidence (schema 5): the writer derives
   the implementer from the Step 4 Qwen Code stream and its own transcript (`~/.qwen/projects/<slug>/chats/<session_id>.jsonl`), and the reviewer
   from this session's transcript. It refuses rather than guesses on mismatched
   stream, record, or schema. Never record as a skip or `/codex:code_review` run.
   Only in an enrolled repository. Carry forward `ISSUE_NUM`, `QWEN_OUTPUT`,
   `PASSES` (explicit cumulative review pass count), `REVIEW_ENROLLED`, and
   `REVIEW_STATE_DIR` (from the pre-review capture above):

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
           --implementer-exec-log "$QWEN_OUTPUT" \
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
<!-- slot: FIX_REEXEC -->
3. **Age the Step-4 verdict before re-delegating (issue #921).** The pass
   Step 4 recorded is a reading with a timestamp, and by now it is usually past
   its 120s window. Ask whether it is still current - this probes nothing:
   ```bash
   ~/.claude/scripts/lane-serveability-check.sh --check-age 1789000000 --recorded serving --lane qwen
   ```
   (substituting the literal `LANE_SERVE_AT` / `LANE_SERVE_STATUS` from Step 4,
   or from the latest re-probe below).
   - `fresh` -> re-execute.
   - `stale` or `unknown` -> probe ONCE, immediately before the re-execute, then
     act on it exactly as Step 4 does (set the endpoint and model variables as
     Step 4 does, in the same call - they do not survive from Step 4's shell):
     ```bash
     ~/.claude/scripts/lane-serveability-check.sh --endpoint "$QWEN_ENDPOINT" --model "$QWEN_MODEL" --lane qwen
     ```
     - `serving` -> re-execute, and carry this probe's `LANE_SERVE_AT` forward.
     - `dead` or `unreachable` -> **STOP** the fix loop, report
       `LANE_SERVE_DETAIL` verbatim, and say the **qwen lane is down** - the
       re-execute would have failed the same way, minutes in.
     - `unknown` -> **STOP** the fix loop and say the lane is **unverified**: the
       probe could not run (no `curl`), so it observed nothing and is not an
       outage diagnosis. Report `LANE_SERVE_DETAIL`; do not re-execute unchecked.

   **Never probe on a timer, and never probe without a delegated call right
   behind it** (owner ruling on #921: treat the serving host as NOT pinning its
   model, whatever it was once configured to do). On an unpinned host every probe
   of a cold model IS a full weight load - the operation that was observed being
   killed. A probe placed directly before a re-execute performs
   the load that re-execute would perform anyway: if it passes the model is
   resident for the call, if it fails the call is not spent. A probe anywhere
   else is an extra load on the exact resource that was exhausted.
   Then **Re-execute** with the same invocation as Step 4 (same sandbox, same
   provider flags), REDIRECTING to `/tmp/qwen-fix-${ISSUE_NUM}-${RETRY}.jsonl`
   - never piping through `tee` - with the exit capture in the SAME block, then
   checking the payload (issue #798):
   ```bash
   QWEN_FIX_OUTPUT="/tmp/qwen-fix-${ISSUE_NUM}-${RETRY}.jsonl"
   # ... same qwen invocation as Step 4 ... > "$QWEN_FIX_OUTPUT" 2> "${QWEN_FIX_OUTPUT}.stderr"
   QWEN_FIX_EXIT=$?
   echo "qwen fix attempt exited $QWEN_FIX_EXIT; output: $QWEN_FIX_OUTPUT"
   ```
<!-- slot: FIX_POST_CHILD -->
   Child returned; parent checks before reading the fix payload.

   ```bash
   ~/.claude/scripts/flow-worktree-guard.sh --strict
   case $? in
       0) ;;
       3) echo "STOP: leaked edits; inspect and attribute before reverting main"; exit 3 ;;
       4|5) echo "Report the guard verdict above; no clean-main claim" ;;
       *) echo "STOP: worktree guard failed"; exit 1 ;;
   esac
   ```
<!-- slot: FIX_PAYLOAD_CHECK -->
   ```bash
   ~/.claude/scripts/delegated-run-check.sh /tmp/qwen-fix-42-1.jsonl 0 --lane qwen --expect-tools
   ```
<!-- slot: STEP6_ESCALATION -->
 Offer escalation: re-run the remaining fix loop under `/codex:auto` (frontier model) or fix manually.
<!-- slot: IMPLEMENTER_TRAILER -->
   - Note the Qwen model tag as implementer in the commit body
     (e.g., `Implemented-By: qwen4-code:latest via Qwen Code CLI (headless)`)
<!-- slot: PR_DELEGATION_NOTE -->
     - Note that implementation was delegated to a local Qwen model
<!-- slot: IMPLEMENTER_SUMMARY -->
  Implementer: {QWEN_MODEL} via Qwen Code CLI headless (local, zero API cost)
<!-- slot: FINAL_SUMMARY_EXTRA -->
<!-- slot: RESUME_EXEC_LINE -->
    /qwen:exec "<prompt>"    (if step 4 failed)
<!-- slot: ERROR_ROWS -->
- **Qwen Code CLI not installed:** Stop at step 4; it is required as the harness (no cloud API key is used)
- **Ollama unreachable / model missing:** Stop at step 4; run `/qwen:status` to diagnose
- **Execution fails or stalls:** Stop at step 4, show last 20 lines of JSONL output
- **Model makes no changes:** Stop at step 4; tighten the prompt or escalate to `/codex:auto`
- **Review finds critical issues:** Stop at step 5; offer re-prompt, escalation, or manual hand-off
- **Quality gates fail after retries:** Stop at step 6; offer escalation to `/codex:auto`
