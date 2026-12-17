---
description: Delegate a read-only question to Codex and relay its answer - read-only by default, network opt-in on explicit request
allowed-tools: Bash(codex:*), Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*), Bash(mkdir:*), Bash(mktemp:*), Bash(rm:*), Bash(rmdir:*), Bash(test:*), Bash(command -v codex), Read
---

# Codex Ask: Delegate a Read-Only Question to Codex

Send a read-only question or analysis task to OpenAI Codex via `codex` and relay
its answer back, clearly attributed. **Which model answers is host configuration,
not a property of this command** - name the model derived in Step 3 rather than
guessing. Codex runs **read-only** by default: it reads repository files without
modifying anything.

Counterparts:
- **`/codex:ask`** (this) - read-only question and attributed answer.
- **`/codex:exec`** - one-shot coding task (`danger-full-access`).
- **`/codex:auto`** - full issue lifecycle delegated to Codex.
- **`/second-opinion:start`** - review via other external LLMs over MCP.

## Arguments

- `QUESTION` (required): Question from slash-command arguments or user prompt.

## Instructions

When the user invokes `/codex:ask <QUESTION>` (or asks to delegate to Codex):

### Step 1: Preflight

```bash
if ! command -v codex >/dev/null 2>&1; then
    echo "ERROR: Codex CLI not found. Install: npm install -g @openai/codex; then: codex login"
    exit 1
fi
codex --version
```

If `QUESTION` is empty, ask the user before running anything. Use `/codex:status` for full readiness checks.

### Step 2: Ask Codex

Allocate a private capture directory (`$ASK_DIR`) under `$HOME/.cache/cpp-codex-ask`
(`0700`, outside `/tmp` and target workspaces), write `.codex-ask-owner`, retain
descriptor `9` for `exit`, and terminate option parsing with `--`:

```bash
umask 077
die() { echo "ERROR: $1" >&2; exit 1; }
[ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
[ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
: > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"

RC=0
codex exec --json --sandbox read-only --color never --skip-git-repo-check \
    --output-last-message "$ASK_DIR/answer.txt" -- "$QUESTION" \
    < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
printf '%s\n' "$RC" >&9; exec 9>&-
```

Flags: `--json` writes structured events (`thread.started`, errors) to `stream.jsonl`;
`--sandbox read-only` forbids writes; `--output-last-message` captures only the final
answer; `--` prevents option-shaped prompts from triggering CLI flags.

### Step 3: Relay the answer

Pass `ASK_DIR` (from the same shell or printed `CODEX_ASK_DIR=`):

```bash
die() { echo "ERROR: $1" >&2; exit 1; }
CODEX_DIR="${CODEX_HOME:-${HOME:-}/.codex}"
for cand in "${HOME:+$HOME/.claude/scripts/counter-model-receipt.py}" \
    "${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"; do
    if [ -n "$cand" ] && [ -f "$cand" ] \
        && python3 -I "$cand" codex-ask-relay --help >/dev/null 2>&1; then
        exec 3>&1
        _rc=0
        _err=$(python3 -I "$cand" codex-ask-relay \
            --ask-dir "${ASK_DIR:-}" --sessions-dir "$CODEX_DIR/sessions" 2>&1 1>&3) || _rc=$?
        exec 3>&-
        [ "$_rc" -eq 0 ] && exit 0
        printf '%s\n' "$_err" >&2
        exit "$_rc"
    fi
done
ASK_DIR="${ASK_DIR%/}"
ASK_ROOT_REAL=""; ASK_PARENT_REAL=""
[ -n "${HOME:-}" ] && [ -d "$HOME/.cache/cpp-codex-ask" ] && \
    ASK_ROOT_REAL=$(cd "$HOME/.cache/cpp-codex-ask" 2>/dev/null && pwd -P) || true
[ -n "${ASK_DIR:-}" ] && [ ! -L "$ASK_DIR" ] && [ -d "$ASK_DIR" ] && \
    ASK_PARENT_REAL=$(cd "${ASK_DIR%/*}" 2>/dev/null && pwd -P) || true
[ -n "$ASK_ROOT_REAL" ] && [ "$ASK_PARENT_REAL" = "$ASK_ROOT_REAL" ] \
    && [ -f "$ASK_DIR/.codex-ask-owner" ] && [ ! -L "$ASK_DIR/.codex-ask-owner" ] \
    || die "ASK_DIR is missing or not an owned codex-ask capture directory"
for _f in exit stream.jsonl stderr.txt answer.txt; do
    [ ! -L "$ASK_DIR/$_f" ] || die "refusing symlinked capture file $_f"
    [ ! -e "$ASK_DIR/$_f" ] || [ -f "$ASK_DIR/$_f" ] || die "refusing non-regular capture file $_f"
done
CODEX_EXIT=""
[ -s "$ASK_DIR/exit" ] && IFS= read -r CODEX_EXIT < "$ASK_DIR/exit" || true
case "$CODEX_EXIT" in ''|*[!0-9]*) CODEX_EXIT=1 ;; esac
clean_ask() {
    rm -f -- "$ASK_DIR/.codex-ask-owner" "$ASK_DIR/answer.txt" \
        "$ASK_DIR/stream.jsonl" "$ASK_DIR/stderr.txt" "$ASK_DIR/exit"
    rmdir -- "$ASK_DIR" 2>/dev/null || true
}
_has_ans=0
if [ -s "$ASK_DIR/answer.txt" ]; then
    (
        LC_ALL=C
        _ws1=$'[\t\n\v\f\r\x1c-\x20]'
        while IFS= read -r _l || [ -n "$_l" ]; do
            while [ -n "$_l" ]; do
                case "$_l" in
                    $_ws1*) _l="${_l#?}" ;;
                    $'\xc2'[$'\x85\xa0']*) _l="${_l#??}" ;;
                    $'\xe1\x9a\x80'*|$'\xe2\x80'[$'\x80'-$'\x8a\xa8\xa9\xaf']*|$'\xe2\x81\x9f'*|$'\xe3\x80\x80'*) _l="${_l#???}" ;;
                    *) exit 0 ;;
                esac
            done
        done < "$ASK_DIR/answer.txt"
        exit 1
    ) && _has_ans=1 || true
fi
if [ "$CODEX_EXIT" -ne 0 ] || [ "$_has_ans" -eq 0 ]; then
    _code="$CODEX_EXIT"; [ "$_code" -eq 0 ] && _code=1
    if [ "$CODEX_EXIT" -ne 0 ]; then
        echo "ERROR: Codex exited ${CODEX_EXIT}" >&2
    else
        echo "ERROR: Codex exited 0 without producing a non-empty answer.txt" >&2
    fi
    [ -s "$ASK_DIR/stream.jsonl" ] && \
        echo "note: counter-model-receipt.py unavailable; structured stream.jsonl diagnostics omitted" >&2 || true
    if [ -s "$ASK_DIR/stderr.txt" ]; then
        _n=0
        while [ "$_n" -lt 40 ] && { IFS= read -r _l || [ -n "$_l" ]; }; do
            (LC_ALL=C.UTF-8; printf '%s\n' "${_l:0:200}") >&2 2>/dev/null \
                || printf '%s\n' "${_l:0:200}" >&2
            _n=$((_n+1))
        done < "$ASK_DIR/stderr.txt"
    fi
    clean_ask; exit "$_code"
fi
printf 'CODEX_ASK_THREAD=\n'
echo "===== Codex (model unverified) answer ====="
while IFS= read -r _l || [ -n "$_l" ]; do printf '%s\n' "$_l"; done < "$ASK_DIR/answer.txt"
clean_ask
```

Before the `===== Codex ... =====` banner, stdout contains at most one leading
`CODEX_ASK_DIR=<path>` line (when Step 2 and Step 3 share one shell) followed by
exactly one `CODEX_ASK_THREAD=<id>` line immediately before the banner. Parse
only that pre-banner prefix (never scan the answer body), refusing resume if
`CODEX_ASK_THREAD` is empty or duplicated. Present Codex's answer **attributed to
`$MODEL` (or `model unverified` if lookup failed closed)** - never guess a model
or blend your own commentary into Codex's answer. On non-zero exit, report
diagnostics and never fabricate an answer.

## Options

Adjust Step 2 when requested, then run Step 3 with the printed `CODEX_ASK_DIR`:

- **Different model / reasoning effort:** add `-m <model>` or `-c model_reasoning_effort=high`.
  `$CODEX_HOME/config.toml` is only one layer below profiles and overrides, so Step 3
  derives the answering model from this run's thread via `codex-ask-relay` (#1400) -
  **never pick the newest rollout** across concurrent sessions. Invalid `-m` names
  exit **1** and surface structured diagnostics.
- **Different directory / inline context / images:** add `-C <DIR>`, include paths in
  `QUESTION`, or pass `-i <FILE>`.
- **File or stdin context** (redirect directly so an unreadable `$CONTEXT_FILE` fails closed):
  ```bash
  umask 077
  die() { echo "ERROR: $1" >&2; exit 1; }
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
  mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
  [ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
  : > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  RC=0
  { codex exec --json --sandbox read-only --color never --skip-git-repo-check \
      -o "$ASK_DIR/answer.txt" -- "$QUESTION" < "$CONTEXT_FILE"; } \
      > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
  printf '%s\n' "$RC" >&9; exec 9>&-
  ```
- **Follow-up on the same thread:** pass non-empty `CODEX_ASK_THREAD` (`$THREAD_ID`)
  explicitly (never `--last`; keep `--sandbox`/`--color` before `resume`):
  ```bash
  umask 077
  die() { echo "ERROR: $1" >&2; exit 1; }
  [ -n "${THREAD_ID:-}" ] || die "missing CODEX_ASK_THREAD"
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
  mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
  [ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
  : > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  RC=0
  codex exec --sandbox read-only --color never --skip-git-repo-check resume --json \
      -o "$ASK_DIR/answer.txt" -- "$THREAD_ID" "$QUESTION" \
      < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
  printf '%s\n' "$RC" >&9; exec 9>&-
  ```
- **Network access (explicit user request only - state granted risks):** read-only
  blocks shell network access (the model endpoint itself stays reachable). Network
  enables remote code fetch, exfiltration, and prompt-injection execution; prefer
  isolated `workspace-write` scoped to a scratch `-C` with configured `writable_roots`
  cleared and `/tmp` + `$TMPDIR` excluded so `$ASK_DIR` stays outside writable roots
  (avoid `danger-full-access` unless the user insists):
  ```bash
  umask 077
  die() { echo "ERROR: $1" >&2; exit 1; }
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
  mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
  WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/codex-work.XXXXXX") || WORK_DIR=""
  if [ -z "$ASK_DIR" ] || [ ! -d "$ASK_DIR" ] || [ -z "$WORK_DIR" ] || [ ! -d "$WORK_DIR" ]; then
      [ -n "$ASK_DIR" ] && rmdir -- "$ASK_DIR" 2>/dev/null || true
      [ -n "$WORK_DIR" ] && rmdir -- "$WORK_DIR" 2>/dev/null || true
      die "capture or scratch dir allocation failed"
  fi
  : > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  RC=0
  codex exec --json --sandbox workspace-write \
      -c sandbox_workspace_write.network_access=true \
      -c 'sandbox_workspace_write.writable_roots=[]' \
      -c sandbox_workspace_write.exclude_tmpdir_env_var=true \
      -c sandbox_workspace_write.exclude_slash_tmp=true \
      --color never --skip-git-repo-check -C "$WORK_DIR" \
      -o "$ASK_DIR/answer.txt" -- "$QUESTION" \
      < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
  printf '%s\n' "$RC" >&9; exec 9>&-
  rm -rf -- "$WORK_DIR"
  ```

## Long-running delegations

For deep `xhigh` questions that exceed foreground timeouts, run in the background
printing `CODEX_ASK_DIR` immediately:

```bash
umask 077
die() { echo "ERROR: $1" >&2; exit 1; }
[ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
[ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
: > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
(RC=0; codex exec --json --sandbox read-only --color never --skip-git-repo-check \
    --output-last-message "$ASK_DIR/answer.txt" -- "$QUESTION" \
    < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?; \
    printf '%s\n' "$RC" >&9; exec 9>&-)
exec 9>&-
```

Inspect `$ASK_DIR/stream.jsonl` and `$ASK_DIR/stderr.txt` with `Read` while running;
once `$ASK_DIR/exit` is non-empty, pass `ASK_DIR` to Step 3. Lower latency with
`-c model_reasoning_effort=high` (or `medium`) and narrow `-C` / file paths.

## Notes

- Uses the user's **Codex account** (real quota / billing per call); do not loop unattended.
- For code modifications in a repository, use `/codex:exec` or `/codex:auto`.
