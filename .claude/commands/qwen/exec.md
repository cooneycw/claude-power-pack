---
description: One-shot local Qwen execution in current directory via qwen-run.py with env scrubbing and JSONL monitoring
allowed-tools: Bash(python3 ~/.claude/scripts/qwen-run.py:*), Bash(python3 scripts/qwen-run.py:*), Bash(python3:*), Bash(qwen:*), Bash(ollama:*), Bash(git:*), Bash(ls:*), Bash(cat:*), Bash(grep:*), Bash(curl:*), Bash(head:*), Bash(tail:*), Bash(wc:*), Bash(test:*), Bash(pwd), Bash(~/.claude/scripts/delegated-run-check.sh:*)
---

# Qwen Exec: One-Shot Local Qwen Execution

Run the local Qwen model (via `scripts/qwen-run.py exec` driving the Qwen Code
CLI harness) in the current directory with scrubbed environment, bounded stdin
prompt transport, process-group timeout cleanup, and structured artifact
handling. For quick tasks without the full issue lifecycle. Zero API cost - the
model runs on local hardware through Ollama.

This is also the greenfield command: it needs no repo or issue and works in a
brand-new empty directory. `/qwen:auto` is narrower and requires both an
existing git checkout and a filed issue.

## Arguments

- `PROMPT` (required): The task prompt (e.g., `"Add input validation to the login form"`)

## Environment

- `QWEN_MODEL` (optional): Ollama model tag. Default: `qwen4-code:latest`.
- `QWEN_OLLAMA_URL` (optional): base URL of the Ollama server for remote
  serving machines (e.g., `http://<tailscale-ip>:11434`). Default:
  `http://127.0.0.1:11434`. Value is withheld from diagnostics. See `/qwen:help`.
- `QWEN_FORCE_SANDBOX` (optional): `1` forces `--sandbox`, `0` disables it;
  unset auto-enables `--sandbox` for loopback endpoints and skips it for remote
  endpoints (issue #749).

## Instructions

When the user invokes `/qwen:exec <PROMPT>`, perform these steps:

### Step 1: Verify Availability

Run the structured check (`qwen-run.py status`) or verify the harness, Ollama
endpoint, and served `/api/tags` model list directly without echoing
`QWEN_OLLAMA_URL`:

```bash
if ! command -v qwen &>/dev/null; then
    echo "ERROR: Qwen Code CLI not found (required as the local-model harness)."
    echo "Install with: npm install -g @qwen-code/qwen-code"
    exit 1
fi

QWEN_MODEL="${QWEN_MODEL:-qwen4-code:latest}"
QWEN_ENDPOINT="${QWEN_OLLAMA_URL:-http://127.0.0.1:11434}"

if ! curl -sf --max-time 5 "$QWEN_ENDPOINT/api/version" > /dev/null; then
    echo "ERROR: Ollama is not reachable at configured QWEN_OLLAMA_URL (value withheld). Run /qwen:status to diagnose."
    echo "Remote serving machine: set QWEN_OLLAMA_URL=http://<serving-ip>:11434"
    exit 1
fi

if TAGS=$(curl -sf --max-time 5 "$QWEN_ENDPOINT/api/tags" 2>/dev/null) \
   && OUT=$(printf %s "$TAGS" | python3 -c 'import json,sys;d=json.load(sys.stdin);ms=d.get("models") if isinstance(d,dict) else None;ns=[m["name"] for m in ms] if isinstance(ms,list) and all(isinstance(m,dict) and isinstance(m.get("name"),str) and m["name"] for m in ms) else sys.exit(1);t=sys.argv[1];q=[n for n in ns if "qwen" in n.lower()];print("PRESENT" if t in ns else "MISSING "+(", ".join(q or ns) or "(none)"))' "$QWEN_MODEL" 2>/dev/null); then
    if [ "$OUT" = PRESENT ]; then
        echo "[x] Model present: $QWEN_MODEL"
    else
        echo "ERROR: [ ] Model '$QWEN_MODEL' missing; served: ${OUT#MISSING } (set QWEN_MODEL=<one of these>; see /qwen:help)"
        exit 1
    fi
else
    echo "ERROR: [?] Model '$QWEN_MODEL' unknown (the model list could not be read from configured QWEN_OLLAMA_URL (value withheld))"
    exit 1
fi

echo "Harness: qwen $(qwen --version 2>/dev/null)"
echo "Model:   $QWEN_MODEL via configured QWEN_OLLAMA_URL (value withheld)"
echo "Working directory: $(pwd)"
```

### Step 2: Execute via Managed Runner

Run headless through `scripts/qwen-run.py exec`, which:

- Scrubs the child environment to an explicit allowlist (`PATH`, `HOME`, `LANG`, `TERM`, `XDG_*`).
- Re-checks Ollama `/api/version` and `/api/tags` before launch (withholding `QWEN_OLLAMA_URL`).
- Passes the prompt over bounded stdin (`--input-format text`, avoiding `MAX_ARG_STRLEN`).
- Launches `qwen` in its own process group (`--approval-mode yolo`, automatic loopback `--sandbox` / remote skip per issue #749) and cleans up the whole process group with `SIGTERM`/`SIGKILL` on exit or timeout.
- Enforces bounded stdout/stderr caps, closed non-echoing stderr diagnostics, and private `0600` (`O_NOFOLLOW | O_EXCL`) packet + redacted JSONL stream output.

Keep the invocation and `QWEN_EXIT=$?` capture in ONE fenced block with no pipe
(issue #798 - a pipeline masks the runner's exit code):

```bash
QWEN_RUNNER=""
for cand in \
    "$HOME/.claude/scripts/qwen-run.py" \
    "${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/qwen-run.py}}" \
    "${CPP_DIR:+${CPP_DIR}/scripts/qwen-run.py}" \
    "scripts/qwen-run.py"; do
    [ -n "$cand" ] && [ -f "$cand" ] && { QWEN_RUNNER="$cand"; break; }
done
if [ -z "$QWEN_RUNNER" ]; then
    echo "ERROR: qwen-run.py not found (install helpers with /flow:repair or set CPP_DIR)"
    exit 3
fi

TIMESTAMP=$(date +%Y%m%d-%H%M%S)
PACKET_FILE="/tmp/qwen-exec-${TIMESTAMP}.json"
OUTPUT_FILE="/tmp/qwen-exec-${TIMESTAMP}.jsonl"

printf '%s\n' "$PROMPT" | python3 "$QWEN_RUNNER" exec \
    --cwd . \
    --output "$PACKET_FILE" \
    --stream-output "$OUTPUT_FILE" \
    --timeout 1800
QWEN_EXIT=$?
echo "qwen-run exec exited $QWEN_EXIT; packet: $PACKET_FILE; stream: $OUTPUT_FILE"
```

(The runner supplies a placeholder `--openai-api-key ollama`; Ollama ignores it
and no cloud API key is involved. Exit 0 means the stream and packet validated;
exit 3 means unavailable, timed out, or refused with no packet written.)

### Step 3: Monitor and Report

Inspect `$PACKET_FILE` (structured `qwen-run-exec/1` summary with `answer`,
`tools`, `tool_attempts`, `tool_errors`) and `$OUTPUT_FILE` (redacted JSONL
stream). Report file changes, agent messages, and errors. Expect ~15-20 tok/s
generation; a substantial task can take several minutes per turn, and a
thinking-enabled model spends minutes reasoning before its first edit.

### Step 4: Verdict and Summary

**The exit code is necessary and never sufficient (issue #798).** Hand the
captured JSONL stream and literal exit code to the audited helper as an
independent check. Invoke it BARE with LITERAL values (substitute the path and
exit code printed above - no shell variables):

```bash
~/.claude/scripts/delegated-run-check.sh /tmp/qwen-exec-20260907-120000.jsonl 0 --lane qwen
```

(Exit 127 - fall back to `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/delegated-run-check.sh}`,
else the CPP-checkout copy, and tell the user to run **`/flow:repair`**. If no
copy exists, treat the run as UNASSESSABLE and stop.)

On `QWEN_EXIT != 0` or `DELEGATED_RUN_STATUS: failure`, report the refusal or
`DELEGATED_RUN_SIGNAL` / `DELEGATED_RUN_DETAIL` lines verbatim and **STOP** - do
not present a diff as though the run had produced it. `no-tool-use` alone does
not fail an `exec` run.

**And on `success`, read `DELEGATED_RUN_TOOL_ERRORS` (and `tool_errors` in the
packet) before trusting the result (issue #836).** A non-zero count is not fatal
on its own, but it tells you to inspect the stream and verify the postcondition
before reporting the work as done.

```bash
echo ""
echo "=== Changes ==="
git diff --stat 2>/dev/null || echo "(not a git repo or no changes)"
echo ""
echo "=== Diff ==="
git diff 2>/dev/null || echo "(no diff available)"
```

Report:

```
Qwen Exec Complete

  Prompt:    "{prompt summary}"
  Model:     {QWEN_MODEL} (local via Ollama; URL withheld)
  Changes:   {N} files modified (+{added} -{removed})
  Packet:    {packet_file}
  Stream:    {output_file}

Review the changes above. Use git add/commit to keep them,
or git checkout -- . to discard.
```

## Notes

- Runs in the CURRENT directory (not a worktree) - changes are applied directly.
- Loopback Ollama endpoints enable `--sandbox`; remote `QWEN_OLLAMA_URL` skips
  `--sandbox` (issue #749; override with `QWEN_FORCE_SANDBOX=1|0`).
- Artifacts are written `0600` (`O_NOFOLLOW | O_EXCL`) with raw endpoint URLs
  withheld; no automatic commit - review and commit manually.
- For full issue lifecycle with review and quality gates, use `/qwen:auto`.
- For read-only second opinions, use `/qwen:ask` or `/qwen:code_review`.
- `--receipt` is refused by name until a Qwen runtime-evidence adapter lands (#1929).
