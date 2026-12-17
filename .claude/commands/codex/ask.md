---
description: Delegate a read-only question to Codex and relay its answer - read-only by default, network opt-in on explicit request
allowed-tools: Bash(codex:*), Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*), Bash(mktemp:*), Bash(cat:*), Bash(tail:*), Bash(rm:*), Bash(test:*), Bash(command -v codex), Read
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

Capture Codex's final answer to `$ANSWER` with `--output-last-message` and its
per-invocation JSONL event stream to `$STREAM` with `--json` (so Step 3 can
attribute the answering model from the run's own `thread.started` event), run
read-only, and disable color for clean text. By default Codex runs in the
current working directory so it can read the project to answer codebase
questions.

```bash
ANSWER=$(mktemp /tmp/codex-ask.XXXXXX.txt)
STREAM=$(mktemp /tmp/codex-ask.XXXXXX.jsonl)

codex exec \
    --json \
    --sandbox read-only \
    --color never \
    --skip-git-repo-check \
    --output-last-message "$ANSWER" \
    "$QUESTION" < /dev/null > "$STREAM"   # non-TTY: EOF stdin so codex answers instead of blocking on `Reading additional input from stdin...`

CODEX_EXIT=$?
```

Notes on the flags:
- `--json` (`> "$STREAM"`) - writes the structured JSONL event stream (including
  `thread.started` with this run's `thread_id`) to `$STREAM` for `rollout-model`
  attribution, keeping stderr warnings out of the JSONL stream.
- `--sandbox read-only` - Codex can read files / run read-only commands, never writes. This is
  the guardrail that makes "delegate a question" safe even inside a live repo.
- `--output-last-message "$ANSWER"` - writes ONLY Codex's final answer to the file (the JSONL
  stream also records its reasoning / tool steps; `$ANSWER` is the clean answer to relay).
- `--skip-git-repo-check` - lets it run anywhere, not just inside a git repo.
- `--color never` - avoids ANSI codes in captured text.

While it runs (especially in background mode), `$STREAM` records Codex's progress - surface anything notable
(plan, files it read, errors) to the user.

### Step 3: Relay the answer

```bash
if [ -n "${STATUS:-}" ]; then
    if [ -s "$STATUS" ]; then CODEX_EXIT=$(cat "$STATUS"); else CODEX_EXIT=1; fi
elif [ "${CODEX_EXIT+x}" != x ]; then
    CODEX_EXIT=1
fi
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
CM_RECEIPT=""
for cand in "$HOME/.claude/scripts/counter-model-receipt.py" \
    "${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"; do
    if [ -n "$cand" ] && [ -f "$cand" ]; then
        CM_RECEIPT="$cand"
        break
    fi
done
THREAD_ID=$(sed -n 's/.*"type"[[:space:]]*:[[:space:]]*"thread\.started".*"thread_id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$STREAM" | head -n 1)
if [ -n "$CM_RECEIPT" ]; then
    MODEL=$(python3 "$CM_RECEIPT" rollout-model \
        --exec-log "$STREAM" --sessions-dir "$CODEX_DIR/sessions" 2>/dev/null) \
        || MODEL=""
else
    MODEL=""
fi
if [ "$CODEX_EXIT" -ne 0 ]; then
    echo "ERROR: Codex exited ${CODEX_EXIT}" >&2
    [ -n "${ERR:-}" ] && [ -f "${ERR:-}" ] && tail -n 20 "$ERR" >&2 || true
    tail -n 20 "$STREAM" >&2 || true
    rm -f "$ANSWER" "$STREAM" ${ERR:+"$ERR"} ${STATUS:+"$STATUS"}
    exit "$CODEX_EXIT"
fi
echo "===== Codex (${MODEL:-model unverified}) answer ====="
cat "$ANSWER"
rm -f "$ANSWER" "$STREAM" ${ERR:+"$ERR"} ${STATUS:+"$STATUS"}
```

Then present Codex's answer to the user, **attributed to `$MODEL` (or noting `model unverified` if lookup failed closed)** - never pass it off as your own or guess a model. Keep Codex's answer and your own take separated.

If `CODEX_EXIT` is non-zero, report the failure and stream/stderr tail; do not fabricate an answer.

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
  passes `$STREAM` to `counter-model-receipt.py rollout-model` (#1400) so model
  attribution fails closed rather than guessing. **Never take the NEWEST rollout
  instead:** concurrent sessions share `$CODEX_DIR/sessions`, so the newest
  rollout belongs to whoever finished last.

  **An unrecognized `-m` value does fail, and the caller does see it.** It warns
  `Model metadata for <name> not found. Defaulting to fallback metadata` and then
  errors; measured 2026-09-19, the process exits **1** where a valid model exits
  0. So check the captured exit status rather than scanning the transcript for
  the warning - and note that no amount of reading the configured default
  validates the spelling of a DIFFERENT model passed with `-m`.

- **Ask about a different directory:** add `-C <DIR>` (alias `--cd`) so Codex reads that
  project instead of the current one.
- **Attach a file or piped context:** pipe it on stdin - it is appended as a `<stdin>` block:
  `cat notes.md | codex exec --json --sandbox read-only --color never -o "$ANSWER" "Summarize this:" > "$STREAM"`.
  Attach images with `-i <FILE>`.
- **Attach repo context inline:** include the relevant snippet / path in the QUESTION text;
  the read-only sandbox also lets Codex open files itself.
- **Follow-up on the same thread:** pass the `$THREAD_ID` captured in Step 3 explicitly (never `--last`, which can pick another concurrent session, and keep `--sandbox`/`--color` before `resume`):
  `codex exec --sandbox read-only --color never --skip-git-repo-check resume --json -o "$ANSWER" "$THREAD_ID" "<follow-up>" < /dev/null > "$STREAM"`.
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

- **Run it in the background** so it is not bound by the tool timeout, capturing the JSONL
  stream to `$STREAM`, stderr to `$ERR`, and exit status to `$STATUS`:
  ```bash
  ANSWER=$(mktemp /tmp/codex-ask.XXXXXX.txt)
  STREAM=$(mktemp /tmp/codex-ask.XXXXXX.jsonl)
  ERR=$(mktemp /tmp/codex-ask.XXXXXX.err)
  STATUS=$(mktemp /tmp/codex-ask.XXXXXX.exit)
  (codex exec --json --sandbox read-only --color never --skip-git-repo-check \
      --output-last-message "$ANSWER" "$QUESTION" < /dev/null > "$STREAM" 2> "$ERR"; printf '%s\n' "$?" > "$STATUS")
  ```
  Poll `tail -n 20 "$STREAM" "$ERR"` for progress; once `$STATUS` is non-empty, run Step 3 (which reads `$STATUS`, attributes `$MODEL`, and cleans up all four temp files).
- To keep latency tractable instead, lower effort with `-c model_reasoning_effort=high` (or
  `medium`) - faster, slightly less thorough than the `xhigh` default.
- Scope tightly: target the smallest relevant dir with `-C`, and name the key files / paths in
  the question so Codex does not crawl an entire monorepo.

## Notes

- Uses the user's **Codex account** (real quota / billing on each call). Keep delegated
  questions purposeful; do not loop unattended.
- Read-only by design: safe to run inside any project without risking edits. Network and write
  access are explicit opt-ins (see Options) - never escalate without the user asking.
- The temp answer and stream files live in `/tmp` and are removed after attribution and relaying.
- For code CHANGES, use `/codex:exec` (one-shot) or `/codex:auto` (full issue lifecycle) instead.
