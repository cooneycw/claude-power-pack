---
description: Delegate a read-only question to Codex and relay its answer - read-only by default, network opt-in on explicit request
allowed-tools: Bash(codex --version), Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*), Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*), Bash(mkdir:*), Bash(mktemp:*), Bash(rm:*), Bash(rmdir:*), Bash(test:*), Bash(command -v codex), Read
---

# Codex Ask: Delegate a Read-Only Question to Codex

Send a read-only question to OpenAI Codex via `codex` and relay its attributed
answer. **The answering model is host configuration, not a command constant** -
report the model Step 3 derives, never a guess. Default sandbox is **read-only**.

Counterparts: `/codex:ask` (read-only), `/codex:exec` (coding task),
`/codex:auto` (full lifecycle), `/second-opinion:start` (MCP review).

## Arguments

- `QUESTION` (required): Question text.

## Instructions

### Step 1: Preflight

```bash
if ! command -v codex >/dev/null 2>&1; then
    echo "ERROR: Codex CLI not found. Install: npm install -g @openai/codex; then: codex login"
    exit 1
fi
codex --version
```

Ask first if `QUESTION` is empty. Use `/codex:status` for readiness checks.

### Step 2: Ask Codex

Allocate `$ASK_DIR` under `$HOME/.cache/cpp-codex-ask` (`0700`, outside `/tmp` and
workspaces), write `.codex-ask-owner`, keep fd `9` for `exit`, and pass `--`:

```bash
umask 077
die() { echo "ERROR: $1" >&2; exit 1; }
[ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
[ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
: > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"

RC=0
~/.claude/scripts/codex-child-env.sh --exec-ask -- --json --sandbox read-only --color never --skip-git-repo-check \
    --output-last-message "$ASK_DIR/answer.txt" -- "$QUESTION" \
    < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
printf '%s\n' "$RC" >&9; exec 9>&-
```

`codex-child-env.sh --exec-ask` scrubs the child environment via `env -i` so AGY/Claude
session credentials never reach Codex; `--json` writes `stream.jsonl`; `--sandbox read-only`
forbids writes; `--output-last-message` captures the final answer; `--` guards option-shaped prompts.

### Step 3: Relay the answer

Invoke BARE with the literal `CODEX_ASK_DIR` path to match
`Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*)`:

```bash
python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay --ask-dir /path/from/CODEX_ASK_DIR
```

If absent or pre-`codex-ask-relay` (recommend `/flow:repair`), run the fallback with `ASK_DIR`:

```bash
die() { echo "ERROR: $1" >&2; exit 1; }
CODEX_DIR="${CODEX_HOME:-${HOME:-}/.codex}"
if [ -f ~/.claude/scripts/counter-model-receipt.py ] \
    && python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay --help >/dev/null 2>&1; then
    exec python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay \
        --ask-dir "${ASK_DIR:-}" --sessions-dir "$CODEX_DIR/sessions"
fi
_plug="${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"
if [ -n "$_plug" ] && [ -f "$_plug" ] \
    && python3 -I "$_plug" codex-ask-relay --help >/dev/null 2>&1; then
    exec python3 -I "$_plug" codex-ask-relay \
        --ask-dir "${ASK_DIR:-}" --sessions-dir "$CODEX_DIR/sessions"
fi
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
            (
                LC_ALL=C; _c="${_l:0:200}"
                case "${_l:200:1}" in
                    [$'\x80'-$'\xbf'])
                        while [[ "$_c" == *[$'\x80'-$'\xbf'] ]]; do _c="${_c%?}"; done
                        [[ "$_c" == *[$'\xc0'-$'\xf7'] ]] && _c="${_c%?}" || true ;;
                esac
                printf '%s\n' "$_c"
            ) >&2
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

Before `===== Codex ... =====`, stdout carries at most one `CODEX_ASK_DIR=<path>`
line (same-shell runs) plus one `CODEX_ASK_THREAD=<id>` line. Parse only that prefix
(never the body), refusing resume if `CODEX_ASK_THREAD` is empty or duplicated.
Present the answer **attributed to `$MODEL` (or `model unverified`)** without blending
your commentary; on failure report diagnostics without fabricating an answer.

## Options

Run the chosen Step 2 variant, then Step 3:

- **Model / effort:** `-m <model>` or `-c model_reasoning_effort=high`. Step 3 derives
  the model from this run's thread via `codex-ask-relay` (#1400) - **never pick the
  newest rollout**. Invalid `-m` names exit **1** with diagnostics.
- **Directory / paths / images:** `-C <DIR>`, paths in `QUESTION`, or `-i <FILE>`.
- **File / stdin context** (redirect directly so missing `$CONTEXT_FILE` fails closed):
  ```bash
  umask 077
  die() { echo "ERROR: $1" >&2; exit 1; }
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
  mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
  [ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
  : > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  RC=0
  { ~/.claude/scripts/codex-child-env.sh --exec-ask -- --json --sandbox read-only --color never --skip-git-repo-check \
      -o "$ASK_DIR/answer.txt" -- "$QUESTION" < "$CONTEXT_FILE"; } \
      > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
  printf '%s\n' "$RC" >&9; exec 9>&-
  ```
- **Follow-up on the same thread:** parse `THREAD_ID` strictly from Step 3's
  pre-banner prefix (`RELAY_OUT`, refusing empty or duplicate headers and never
  scanning the answer body) or pass validated `$THREAD_ID` (never `--last`; keep
  `--sandbox`/`--color` before `resume`):
  ```bash
  umask 077
  die() { echo "ERROR: $1" >&2; exit 1; }
  if [ -n "${RELAY_OUT+x}" ]; then
      THREAD_ID=""; _n=0; _b=0
      while IFS= read -r _l || [ -n "$_l" ]; do
          case "$_l" in "===== Codex ("*) _b=1; break ;; esac
          _n=$((_n+1))
          if [ "$_n" -eq 1 ] && [ "${_l#CODEX_ASK_DIR=}" != "$_l" ]; then continue; fi
          [ "${_l#CODEX_ASK_THREAD=}" != "$_l" ] && [ -z "$THREAD_ID" ] || die "invalid pre-banner header"
          THREAD_ID="${_l#CODEX_ASK_THREAD=}"
          [ -n "$THREAD_ID" ] || die "empty CODEX_ASK_THREAD"
      done <<< "$RELAY_OUT"
      [ "$_b" -eq 1 ] && [ -n "$THREAD_ID" ] || die "missing CODEX_ASK_THREAD header"
  fi
  [ -n "${THREAD_ID:-}" ] && [[ ! "$THREAD_ID" =~ [[:space:]] ]] || die "missing CODEX_ASK_THREAD"
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
  mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
  [ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
  : > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
  printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
  RC=0
  ~/.claude/scripts/codex-child-env.sh --exec-ask -- --sandbox read-only --color never --skip-git-repo-check resume --json \
      -o "$ASK_DIR/answer.txt" -- "$THREAD_ID" "$QUESTION" \
      < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?
  printf '%s\n' "$RC" >&9; exec 9>&-
  ```
- **Network access (explicit user request only - state risks):** read-only blocks shell
  network (model endpoint stays reachable). Network enables fetch/exfiltration/injection
  risks; use isolated `workspace-write` on scratch `-C` with `writable_roots=[]` and
  `/tmp` + `$TMPDIR` excluded so `$ASK_DIR` stays read-only (avoid `danger-full-access`):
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
  ~/.claude/scripts/codex-child-env.sh --exec-ask -- --json --sandbox workspace-write \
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

For `xhigh` questions exceeding foreground timeouts, launch in background:

```bash
umask 077
die() { echo "ERROR: $1" >&2; exit 1; }
[ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME missing"
mkdir -p -m 700 "$HOME/.cache/cpp-codex-ask" && ASK_DIR=$(mktemp -d "$HOME/.cache/cpp-codex-ask/ask.XXXXXX") || ASK_DIR=""
[ -n "$ASK_DIR" ] && [ -d "$ASK_DIR" ] || die "capture dir allocation failed"
: > "$ASK_DIR/.codex-ask-owner"; exec 9> "$ASK_DIR/exit"
printf 'CODEX_ASK_DIR=%s\n' "$ASK_DIR"
(RC=0; ~/.claude/scripts/codex-child-env.sh --exec-ask -- --json --sandbox read-only --color never --skip-git-repo-check \
    --output-last-message "$ASK_DIR/answer.txt" -- "$QUESTION" \
    < /dev/null > "$ASK_DIR/stream.jsonl" 2> "$ASK_DIR/stderr.txt" 9>&- || RC=$?; \
    printf '%s\n' "$RC" >&9; exec 9>&-)
exec 9>&-
```

Poll `$ASK_DIR/stream.jsonl` and `$ASK_DIR/stderr.txt` via `Read`; once `$ASK_DIR/exit`
is non-empty, run Step 3. Reduce latency with `-c model_reasoning_effort=high` and narrow `-C`.

## Notes

- Uses the user's **Codex account** (quota/billing per call); never loop unattended.
- For repository edits, use `/codex:exec` or `/codex:auto`.
