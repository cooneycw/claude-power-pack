<!-- Slot values for `/gemma:auto` (issue #1011).

     The shared lifecycle lives in templates/delegated-driver-core.md; this file
     supplies only what is genuinely Gemma-specific inside it. Render with
     `python3 scripts/delegated-core-vendor.py --write`.

     A slot's value is the EXACT lines between its marker and the next one -
     nothing is stripped, so a trailing blank line here is a trailing blank line
     in the rendered document. A marker immediately followed by the next marker
     is an EMPTY value: a block slot's line is removed entirely, an inline slot
     renders as nothing.
-->
<!-- slot: DRIVER -->
gemma
<!-- slot: DRIVER_TITLE -->
Gemma
<!-- slot: PROMPT_TARGET -->
the Gemma model
<!-- slot: MODEL_WROTE -->
the local Gemma model wrote
<!-- slot: HARNESS_CMD -->
`opencode run`
<!-- slot: STEP4_STEPLINE -->
Step 4/8: Execute Gemma (delegate implementation to local Gemma via OpenCode)
<!-- slot: VERIFY_EXTRA_BASH -->
WORKTREE_ROOT=$(git rev-parse --show-toplevel)
<!-- slot: VERIFY_EXTRA -->
Capture `WORKTREE_ROOT` here: Step 4 passes it to `opencode --dir` explicitly
rather than trusting the inherited shell cwd, which drifts across tool calls.

<!-- slot: CAPABILITY_WEB_BULLET -->
- Does closing it require consulting a **live source** - current terms, an
  upstream changelog, a present-day API or price? That is `web`, and the
  `gemma-implementer` profile denies the tools outright.
<!-- slot: STEP2_CALIBRATION -->
   **Local-model calibration:** a locally hosted ~31B model is markedly weaker
   than a frontier cloud model. Compensate in the prompt:
   - Be more explicit and concrete than you would be for Codex - name the exact
     files to modify, the function signatures involved, and the expected behavior.
   - Prefer smaller, sharply scoped changes. If the issue is broad, decompose it
     and consider warning the user that `/flow:auto` or `/codex:auto` may fit better.
   - Repeat the most important constraint at the END of the prompt as well as
     the beginning; small models weight prompt endings heavily.
   - Gemma 4 is a vision-capable instruct model with native function calling,
     but it is not a code-specialized tag the way `qwen3-coder` is. Prefer
     naming the edit sites over describing them.

<!-- slot: STEP3_EXTRA -->
**This is not OpenCode's `--auto`.** That flag, in Step 4, governs tool approval
INSIDE Gemma's own run, and it stays - it is unrelated to this gate. This gate is
an orchestrator-level stop before that run begins: passing `--auto` never
satisfies it, and nothing passed at invocation ever does.

<!-- slot: STEP5_EMPHASIS -->
**This step carries more weight than in `/codex:auto`** - a local 31B model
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
    REVIEW_STATE_DIR="$(mktemp -d "${_cm_tmp_real%/}/gemma-review-XXXXXX")"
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
wrong approach), STOP and report. Offer to re-prompt Gemma, escalate to
`/qwen:auto` or `/codex:auto`, or hand off to manual implementation.
<!-- slot: STEP5_RECEIPT -->
4. **Record the review as a counter-model receipt (issues #1383, #1454, #2138).** This
   review IS the cross-model review for this lane - OpenCode implemented, this
   Claude session reviewed - and the finish gate refuses a PR whose branch
   carries no receipt. Select independent per-role evidence (schema 5): the writer derives
   the implementer from the Step 4 OpenCode stream and its own database (`~/.local/share/opencode/opencode.db`, read-only), and the reviewer
   from this session's transcript. It refuses rather than guesses on mismatched
   stream, record, or schema. Never record as a skip or `/codex:code_review` run.
   Only in an enrolled repository. Carry forward `ISSUE_NUM`, `GEMMA_OUTPUT`,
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
           --implementer-exec-log "$GEMMA_OUTPUT" \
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
   ~/.claude/scripts/lane-serveability-check.sh --check-age 1789000000 --recorded serving --lane gemma
   ```
   (substituting the literal `LANE_SERVE_AT` / `LANE_SERVE_STATUS` from Step 4,
   or from the latest re-probe below).
   - `fresh` -> re-execute.
   - `stale` or `unknown` -> probe ONCE, immediately before the re-execute, then
     act on it exactly as Step 4 does (set the endpoint and model variables as
     Step 4 does, in the same call - they do not survive from Step 4's shell):
     ```bash
     ~/.claude/scripts/lane-serveability-check.sh --endpoint "$GEMMA_ENDPOINT" --model "$GEMMA_MODEL" --lane gemma
     ```
     - `serving` -> re-execute, and carry this probe's `LANE_SERVE_AT` forward.
     - `dead` or `unreachable` -> **STOP** the fix loop, report
       `LANE_SERVE_DETAIL` verbatim, and say the **gemma lane is down** - the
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
   Then **Re-execute** with the same invocation as Step 4 (same `--agent`, `--dir`,
   and provider flags), REDIRECTING to
   `/tmp/gemma-fix-${ISSUE_NUM}-${RETRY}.jsonl` - never piping through `tee` -
   with the exit capture in the SAME block, then checking the payload (issue
   #798):
   ```bash
   GEMMA_FIX_OUTPUT="/tmp/gemma-fix-${ISSUE_NUM}-${RETRY}.jsonl"
   # ... same opencode invocation as Step 4 ... > "$GEMMA_FIX_OUTPUT" 2> "${GEMMA_FIX_OUTPUT}.stderr"
   GEMMA_FIX_EXIT=$?
   echo "opencode fix attempt exited $GEMMA_FIX_EXIT; output: $GEMMA_FIX_OUTPUT"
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
   ~/.claude/scripts/delegated-run-check.sh /tmp/gemma-fix-42-1.jsonl 0 --lane gemma --expect-tools
   ```
<!-- slot: STEP6_ESCALATION -->
 Offer escalation: re-run the remaining fix loop under `/codex:auto` (frontier model) or fix manually.
<!-- slot: IMPLEMENTER_TRAILER -->
   - Note the Gemma model tag as implementer in the commit body
     (e.g., `Implemented-By: gemma4-code:latest via OpenCode (headless)`)
<!-- slot: PR_DELEGATION_NOTE -->
     - Note that implementation was delegated to a local Gemma model
<!-- slot: IMPLEMENTER_SUMMARY -->
  Implementer: {GEMMA_MODEL} via OpenCode headless (local GPU, zero API cost)
<!-- slot: FINAL_SUMMARY_EXTRA -->
  Denied ops:  {N} tool calls blocked by the gemma-implementer profile
<!-- slot: RESUME_EXEC_LINE -->
    /gemma:exec "<prompt>"   (if step 4 failed)
<!-- slot: ERROR_ROWS -->
- **OpenCode CLI not installed:** Stop at step 4; it is required as the harness (no cloud API key is used)
- **Agent profile missing:** Stop at step 4; the mechanical fence is mandatory, install it from `templates/opencode-gemma.json` or via `/cpp:init` Tier 7
- **Ollama unreachable / model missing:** Stop at step 4; run `/gemma:status` to diagnose. On the reference server this can mean another VM holds the GPU claim
- **Execution fails or stalls:** Stop at step 4, show last 20 lines of JSONL output
- **Model makes no changes:** Stop at step 4; if the stream has no `tool_use` events at all, suspect the `/v1` tool-call-drop bug before the prompt - `/gemma:status` Step 4 tests for it
- **Review finds critical issues:** Stop at step 5; offer re-prompt, escalation, or manual hand-off
- **Quality gates fail after retries:** Stop at step 6; offer escalation to `/codex:auto`
