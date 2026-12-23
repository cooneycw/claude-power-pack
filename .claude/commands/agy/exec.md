---
description: One-shot Antigravity (agy) execution in the current directory with bounded stream monitoring
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(AGY_RUNNER=*:*), Bash(git diff:*), Bash(git status:*), Read
---

# Antigravity Exec: One-Shot Execution

Run an Antigravity CLI (`agy`) version in the measured version set in
`lib/agy_run.py` (see `agy-run.py status`) one-shot in the current directory
through `agy-run.py exec`, with allowlisted environment scrubbing, pre-flight
version and login checks, bounded stdin prompt transport, process-group cleanup,
and structured stream monitoring.

This is also the greenfield command: it needs no git repository or GitHub issue
and works in a brand-new empty directory. For the full issue lifecycle with
worktree, approval gate, receipt, quality gates, and PR, use `/agy:auto`.

## Arguments

- `PROMPT` (required): the task prompt for Antigravity. Ask if missing.

## Instructions

### Step 1: Resolve Runner and Execute

Create a private collision-safe output directory outside the workspace for the
packet (`0600`) and optional redacted JSONL stream (`0600`), pass the prompt on
stdin, and preserve the runner's exit code as the block's final status:

```bash
AGY_RUNNER=""
for cand in "$HOME/.claude/scripts/agy-run.py" "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/agy-run.py}" "scripts/agy-run.py"; do
    [ -n "$cand" ] && [ -f "$cand" ] && { AGY_RUNNER="$cand"; break; }
done
if [ -z "$AGY_RUNNER" ]; then
    echo "AGY_RUN: refused (agy-run.py not installed; run /flow:repair)" >&2
    exit 3
fi

OUT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agy-exec-XXXXXX")" || exit 3
chmod 700 "$OUT_DIR" || exit 3
PACKET="$OUT_DIR/packet.json"
STREAM="$OUT_DIR/stream.jsonl"

printf '%s' "$PROMPT" | python3 "$AGY_RUNNER" exec \
    --cwd "$(pwd)" \
    --output "$PACKET" \
    --stream-output "$STREAM"
AGY_EXIT=$?
echo "agy-run exec exited $AGY_EXIT; packet=$PACKET; stream=$STREAM"
(exit "$AGY_EXIT")
```

### Step 2: Inspect Packet and Report

- On exit `3`, report the `AGY_RUN: refused (...)` line from stderr verbatim
  and **STOP** - claim no completed execution.
- On exit `0`, read `$PACKET` (`schema: agy-run-exec/1`) and report:
  - **Answer:** `answer` attributed to **Antigravity (model unattested)**
  - **Posture:** `network` (`unrestricted (exec)`), `requested_mode`,
    `observed_permission_mode`, `web_tools_used`
  - **Tool summary:** `tool_attempts`, `tool_errors` (inspect any non-zero
    `tool_errors` before trusting the result), and redacted stream path `$STREAM`
  - **Workspace changes:** if inside a git repo, show `git status --short` and
    `git diff --stat` (no automatic commit).

## Notes

- Runs in the current directory (`--cwd`) with `--mode auto` - changes apply
  directly; review before committing.
- `agy-run.py` builds an allowlisted child env (`PATH`, `HOME`, `LANG`, `TERM`,
  `XDG_*`) plus `AGY_CLI_DISABLE_AUTO_UPDATE=true` and refuses `--receipt` on
  headless `agy -p` streams (no served model identity).
- Process-group cleanup (`SIGTERM` then `SIGKILL`) reaps surviving child
  processes on timeout, interrupt, or leader exit.
- See `docs/scripts/agy-run.md` for full runner details.
