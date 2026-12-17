---
description: Delegate a read-only question to Codex and relay its answer - read-only by default, network opt-in on explicit request
allowed-tools: Bash(codex:*), Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py:*), Bash(mktemp:*), Bash(cat:*), Bash(awk:*), Bash(rm:*), Bash(test:*), Bash(command -v codex), Read
---

# Codex Ask: Delegate a Read-Only Question to Codex

Send a question (or read-only analysis task) to OpenAI Codex through the
`codex` CLI and relay its answer back, clearly attributed. **Which model answers
is host configuration, not a property of this command** - see Options below, and
name the model you actually ran rather than one read from here. Codex runs **read-only**:
it may read files in the current directory to answer questions about the codebase,
but it cannot modify anything.

This is the question / second-opinion counterpart to the code-mutating Codex commands:

- **`/codex:ask`** (this) - ask Codex a question, get an answer. Read-only, no changes.
- **`/codex:exec`** - hand Codex a coding task in the current dir (writes files, `danger-full-access`).
- **`/codex:auto`** - full issue lifecycle delegated to Codex (worktree, PR, quality gates).
- **`/second-opinion:start`** - code review via *other* external LLMs through the MCP server.

## Arguments

- `QUESTION` (required): What to ask Codex. Take it from the slash-command arguments,
  or from whatever question the user phrased when they asked you to delegate to Codex.

## Instructions

When the user invokes `/codex:ask <QUESTION>` (or asks you to delegate/ask Codex):

### Step 1: Preflight

```bash
if ! command -v codex >/dev/null 2>&1; then
    echo "ERROR: Codex CLI not found. Install: npm install -g @openai/codex; then: codex login"
    exit 1
fi
codex --version
```

If the question is empty, ask the user what they want to delegate before running anything.
For a fuller readiness check (login, config, MCP registrations), run `/codex:status`.

### Step 2: Ask Codex

Allocate a private per-invocation directory (`$ASK_DIR`) under `${TMPDIR:-/tmp}`
so Codex's final answer (`answer.txt`), `--json` event stream (`stream.jsonl`),
stderr (`stderr.txt`), and exit code (`exit`) stay isolated and addressable across
separate shell calls.

```bash
ASK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/codex-ask.XXXXXX")
printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"

codex exec \
    --json \
    --sandbox read-only \
    --color never \
    --skip-git-repo-check \
    --output-last-message "$ASK_DIR/answer.txt" \
    "$QUESTION" < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt"

printf '%s\n' "$?" > "$ASK_DIR/exit"
```

Notes on the flags:
- `--json` (`> "$ASK_DIR/stream.jsonl"`) - writes the structured JSONL event stream
  (including `thread.started`) for Step 3 `rollout-model` attribution, keeping
  stderr warnings in `stderr.txt`.
- `--sandbox read-only` - Codex can read files / run read-only commands, never writes.
- `--output-last-message "$ASK_DIR/answer.txt"` - writes ONLY Codex's final answer.
- `--skip-git-repo-check` - lets it run anywhere, not just inside a git repo.
- `--color never` - avoids ANSI codes in captured text.

While it runs, `$ASK_DIR/stream.jsonl` records Codex's progress - surface anything
notable to the user.

### Step 3: Relay the answer

Pass `ASK_DIR` (set in the same shell or from Step 2 / background `CODEX_ASK_DIR=`):

```bash
if [ -z "${ASK_DIR:-}" ] || [ ! -d "$ASK_DIR" ]; then
    echo "ERROR: ASK_DIR is missing or not a directory" >&2
    exit 1
fi
CODEX_EXIT=""
[ -s "$ASK_DIR/exit" ] && CODEX_EXIT=$(cat "$ASK_DIR/exit")
case "$CODEX_EXIT" in ''|*[!0-9]*) CODEX_EXIT=1 ;; esac
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
CM_RECEIPT=""
for cand in "$HOME/.claude/scripts/counter-model-receipt.py" \
    "${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"; do
    if [ -n "$cand" ] && [ -f "$cand" ]; then
        CM_RECEIPT="$cand"
        break
    fi
done
THREAD_ID=$(awk '
    /"type"[[:space:]]*:[[:space:]]*"thread\.started"/ && match($0, /"thread_id"[[:space:]]*:[[:space:]]*"[^"]+"/) {
        s = substr($0, RSTART, RLENGTH); sub(/^.*"thread_id"[[:space:]]*:[[:space:]]*"/, "", s); sub(/"$/, "", s)
        id = s; n++
    }
    END { if (n == 1) print id }
' "$ASK_DIR/stream.jsonl")
MODEL=""
if [ -n "$CM_RECEIPT" ]; then
    MODEL=$(python3 -I "$CM_RECEIPT" rollout-model \
        --exec-log "$ASK_DIR/stream.jsonl" --sessions-dir "$CODEX_DIR/sessions" 2>/dev/null) \
        || MODEL=""
fi
if [ "$CODEX_EXIT" -ne 0 ]; then
    echo "ERROR: Codex exited ${CODEX_EXIT}" >&2
    [ -s "$ASK_DIR/stderr.txt" ] && cat "$ASK_DIR/stderr.txt" >&2 || true
    rm -rf -- "$ASK_DIR"
    exit "$CODEX_EXIT"
fi
printf 'CODEX_ASK_THREAD=%s\n' "$THREAD_ID"
echo "===== Codex (${MODEL:-model unverified}) answer ====="
cat "$ASK_DIR/answer.txt"
rm -rf -- "$ASK_DIR"
```

Retain the printed `CODEX_ASK_THREAD` value in conversation context if the user
may ask a same-thread follow-up (refusing same-thread resume if `CODEX_ASK_THREAD`
is empty). Present Codex's answer **attributed to `$MODEL` (or noting
`model unverified` if lookup failed closed)** - never pass it off as your own or
guess a model. Keep Codex's answer and your own take separated.

If `CODEX_EXIT` is non-zero, report the failure and diagnostics; do not fabricate an answer.

## Options

Adjust the Step 2 command when the user asks for any of these:

- **Different model / reasoning effort:** add `-m <model>` (e.g.
  `-m gpt-6-astra`) or `-c model_reasoning_effort=high`. With neither flag the
  invocation inherits from the layered configuration described below.

  **The user config file is ONE LAYER, not the resolved model.** Profiles
  (`--profile`), `-c model=...` overrides, repository config, and managed
  defaults layer above or beside `$CODEX_HOME/config.toml`, so reading the file
  only predicts:

  ```bash
  CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
  grep -E '^(model|model_reasoning_effort)' "$CODEX_DIR/config.toml"   # predicts
  ```

  **Step 3 establishes what actually answered from this run's own thread.**
  `codex exec --json` emits `thread.started` (without a model name), and Step 3
  passes `$ASK_DIR/stream.jsonl` to `python3 -I "$CM_RECEIPT" rollout-model`
  (#1400) so model attribution fails closed rather than guessing. **Never take
  the NEWEST rollout instead:** concurrent sessions share `$CODEX_DIR/sessions`,
  so the newest rollout belongs to whoever finished last.

  **An unrecognized `-m` value does fail, and the caller does see it.** It warns
  `Model metadata for <name> not found. Defaulting to fallback metadata` and then
  errors; measured 2026-09-19, the process exits **1** where a valid model exits
  0. So check the captured exit status rather than scanning the transcript for
  the warning - and note that no amount of reading the configured default
  validates the spelling of a DIFFERENT model passed with `-m`.

- **Ask about a different directory:** add `-C <DIR>` (alias `--cd`) so Codex reads that
  project instead of the current one.
- **Attach a file or piped context:** pipe it on stdin - it is appended as a `<stdin>` block:
  `cat notes.md | codex exec --json --sandbox read-only --color never -o "$ASK_DIR/answer.txt" "Summarize this:" > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt"`.
  Attach images with `-i <FILE>`.
- **Attach repo context inline:** include the relevant snippet / path in the QUESTION text;
  the read-only sandbox also lets Codex open files itself.
- **Follow-up on the same thread:** allocate a fresh `$ASK_DIR` and pass the non-empty `CODEX_ASK_THREAD` (`$THREAD_ID`) emitted by Step 3 explicitly (never `--last`, and keep `--sandbox`/`--color` before `resume`):
  `codex exec --sandbox read-only --color never --skip-git-repo-check resume --json -o "$ASK_DIR/answer.txt" "$THREAD_ID" "<follow-up>" < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt"`.
- **Let Codex reach the network (fetch repos, browse, curl):** read-only blocks network for
  the commands Codex runs. To allow it, escalate the sandbox - network access is bundled with
  write access in Codex, so there are two opt-in levels. **Only do this when the user explicitly
  asks**, and tell them what you are granting:
  - Network + scratch writes (preferred): `--sandbox workspace-write -c sandbox_workspace_write.network_access=true`
    Codex can `git clone` / `curl` and write under the working dir + `/tmp`, but not elsewhere.
    Point `-C` at a throwaway dir (e.g. `mktemp -d`) so it does not litter a real project.
  - Full access: `--sandbox danger-full-access` - network + writes anywhere. Maximum risk; avoid
    unless the user insists.
  - Safety: with network on, a model-generated command can fetch and run arbitrary code, exfiltrate
    files it can read, or act on a prompt-injection embedded in a file or page. Never enable it
    silently, and prefer the workspace-write level scoped to a scratch dir.
  - Note: Codex always reaches OpenAI to run the model itself; the sandbox only governs the
    network access of the *shell commands* it executes. "No network" means it cannot fetch
    external sources, not that the model is offline.
- **Let Codex actually DO something (write files in your repo):** that is no longer "delegate a
  question" - use `/codex:exec` (one-shot) or `/codex:auto` (full lifecycle) instead, which run
  with write access and JSONL monitoring.

## Long-running delegations

Deep questions at `xhigh` over a real repo can take many minutes and will blow past a normal
foreground command timeout. For anything non-trivial:

- **Run it in the background** so it is not bound by the tool timeout, printing `CODEX_ASK_DIR`
  immediately so later polling and Step 3 calls know the exact directory:
  ```bash
  ASK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/codex-ask.XXXXXX")
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  (codex exec --json --sandbox read-only --color never --skip-git-repo-check \
      --output-last-message "$ASK_DIR/answer.txt" "$QUESTION" \
      < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt"; \
      printf '%s\n' "$?" > "$ASK_DIR/exit")
  ```
  Inspect `$ASK_DIR/stream.jsonl` and `$ASK_DIR/stderr.txt` with `Read` for progress; once `$ASK_DIR/exit` is non-empty, set `ASK_DIR=<printed CODEX_ASK_DIR>` and run Step 3.
- To keep latency tractable instead, lower effort with `-c model_reasoning_effort=high` (or
  `medium`) - faster, slightly less thorough than the `xhigh` default.
- Scope tightly: target the smallest relevant dir with `-C`, and name the key files / paths in
  the question so Codex does not crawl an entire monorepo.

## Notes

- Uses the user's **Codex account** (real quota / billing on each call). Keep delegated
  questions purposeful; do not loop unattended.
- Read-only by design: safe to run inside any project without risking edits. Network and write
  access are explicit opt-ins (see Options) - never escalate without the user asking.
- The per-invocation capture directory lives under `${TMPDIR:-/tmp}` and is removed after attribution and relaying.
- For code CHANGES, use `/codex:exec` (one-shot) or `/codex:auto` (full issue lifecycle) instead.
