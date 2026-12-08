#!/usr/bin/env bash
# Run the initial or retry execution for /codex:auto (CPP #2025).
# Usage: codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]
# Sandbox mode comes exclusively from the session's CODEX_AUTO_SANDBOX.

auto_home=""
finish() {
    local status=$?
    if [[ -n $auto_home ]]; then
        rm -r -- "$auto_home"
    fi
    printf "CODEX_AUTO_EXIT=%d\n" "$status" >&2
}
trap finish EXIT

if [[ $# -lt 3 || $# -gt 4 || ! $3 =~ ^[1-9][0-9]*$ ]] ||
    [[ $# -eq 4 && ! $4 =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]" >&2
    exit 2
fi
sandbox="${CODEX_AUTO_SANDBOX:-workspace-write}"
case "$sandbox" in
    workspace-write|danger-full-access) ;;
    *) echo "ERROR: CODEX_AUTO_SANDBOX must be workspace-write or danger-full-access (issue #1285)" >&2
       exit 1 ;;
esac

if [[ -z ${CODEX_HOME:-} ]]; then
    echo "STOP: CODEX_HOME is required for the dedicated Codex login" >&2
    exit 1
fi
if ! codex_home=$(cd -- "$CODEX_HOME" && pwd -P) 2>/dev/null; then
    echo "STOP: CODEX_HOME must name an accessible directory" >&2
    exit 1
fi
if ! [[ -f $codex_home/auth.json && -r $codex_home/auth.json && -s $codex_home/auth.json ]]; then
    echo "STOP: CODEX_HOME/auth.json must be a readable, nonempty file" >&2
    exit 1
fi

if ! [[ -f $2 && -r $2 ]] || ! prompt=$(cat -- "$2") || [[ -z $prompt ]]; then
    echo "STOP: pass a readable, nonempty prompt file" >&2
    exit 2
fi
if ! script_path=$(readlink -f -- "${BASH_SOURCE[0]}"); then
    echo "STOP: could not locate the installed Codex runner" >&2
    exit 1
fi
script_dir=${script_path%/*}
guard="$script_dir/flow-worktree-guard.sh"
if ! [[ -x $guard ]]; then
    echo "STOP: flow-worktree-guard.sh missing beside codex-auto-run.sh" >&2
    exit 1
fi
if ! cd -- "$1" || ! worktree=$(git rev-parse --show-toplevel) || [[ $worktree != "$(pwd -P)" ]]; then
    echo "STOP: pass the root of the worktree" >&2
    exit 2
fi

if ! auto_home=$(mktemp -d "${TMPDIR:-/tmp}/codex-auto-home.XXXXXX") ||
    ! mkdir -p -- "$auto_home/.config/gh"; then
    echo "STOP: could not create a private HOME for Codex" >&2
    exit 1
fi
auto_git_config="$auto_home/.gitconfig"
if ! git config --file "$auto_git_config" safe.directory "$worktree"; then
    echo "STOP: could not configure Git for the selected worktree" >&2
    exit 1
fi
# Keep the configured base identity; explicitly selected roles pass separately.
git_name=$(git config --get user.name) || git_name=""
git_email=$(git config --get user.email) || git_email=""
if { [[ -n $git_name ]] && ! git config --file "$auto_git_config" user.name "$git_name"; } ||
    { [[ -n $git_email ]] && ! git config --file "$auto_git_config" user.email "$git_email"; }; then
    echo "STOP: could not configure the local Git identity for Codex" >&2
    exit 1
fi

auto_env=(
    PATH="$PATH" HOME="$auto_home" CODEX_HOME="$codex_home" CODEX_AUTO_SANDBOX="$sandbox"
    LANG=C.UTF-8 LC_ALL=C.UTF-8 GH_CONFIG_DIR="$auto_home/.config/gh" GH_PROMPT_DISABLED=1
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$auto_git_config"
    GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=false GIT_SSH_COMMAND=false
)
for name in TERM TMPDIR SSL_CERT_FILE SSL_CERT_DIR NODE_EXTRA_CA_CERTS UV_CACHE_DIR UV_OFFLINE \
    GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL; do
    [[ -v "$name" ]] && auto_env+=("$name=${!name}")
done
# URL-scoped settings are separate Git keys; an unscoped reset cannot clear them.
git_resets=(credential.helper http.extraheader http.proxy)
local_config="$auto_home/git-local-config"
git config --includes --show-scope -z --get-regexp \
    '^(remote\..+\.(url|pushurl|proxy|proxyauthmethod)|url\..+\.(insteadof|pushinsteadof)|credential\..+\.helper|http\..+\.(extraheader|proxy))$' \
    > "$local_config"
git_cfg_exit=$?
if [[ $git_cfg_exit -gt 1 ]]; then
    echo "STOP: could not identify worktree Git credential settings" >&2
    exit 1
fi
has_http_userinfo() {
    [[ $1 =~ [Hh][Tt][Tt][Pp][Ss]?://[^/@[:space:]]+@ ]]
}
while IFS= read -r -d '' scope && IFS= read -r -d '' entry; do
    case "$scope" in local|worktree) ;; *) continue ;; esac
    key=${entry%%$'\n'*}
    value=${entry#*$'\n'}
    case "$key" in
        remote.*.url|remote.*.pushurl|url.*.insteadof|url.*.pushinsteadof)
            if has_http_userinfo "$key" || has_http_userinfo "$value"; then
                # A URL subsection can hold the credential in the key itself.
                case "$key" in
                    url.*) label="url.<redacted>.${key##*.}" ;;
                    *) label="$key"; has_http_userinfo "$key" && label="remote.<redacted>.${key##*.}" ;;
                esac
                printf 'STOP: Git config %s contains HTTP URL user information\n' "$label" >&2
                exit 1
            fi
            ;;
        *)
            # These keys become environment values. Preserve the wider refusal
            # before exporting them, regardless of the URL scheme.
            if [[ $key == *://*@* ]]; then
                echo "STOP: a scoped Git credential key contains URL user information" >&2
                exit 1
            fi
            git_resets+=("$key")
            ;;
    esac
done < "$local_config"
if ! rm -- "$local_config"; then
    echo "STOP: could not remove temporary Git metadata" >&2
    exit 1
fi
for i in "${!git_resets[@]}"; do
    auto_env+=("GIT_CONFIG_KEY_$i=${git_resets[i]}" "GIT_CONFIG_VALUE_$i=")
done
auto_env+=("GIT_CONFIG_COUNT=${#git_resets[@]}")

if [[ $# -eq 3 ]]; then
    # The comparison base belongs to this worktree. Its upstream may be an
    # as-yet unpushed branch, so resolve and record HEAD before the child runs.
    if ! git_dir=$(git rev-parse --absolute-git-dir) ||
        ! head=$(git rev-parse --verify HEAD) ||
        ! printf '%s\n' "$head" > "$git_dir/delegated-pre-exec-head"; then
        echo "STOP: could not record the pre-exec HEAD" >&2
        exit 1
    fi
    output="/tmp/codex-output-$3.jsonl"
    stderr_output="$output"
else
    output="/tmp/codex-fix-$3-$4.jsonl"
    stderr_output="$output.stderr"
fi

# Keep the status of the unpiped Codex call. Opening stderr after stdout keeps
# the initial run's two streams together. The retry keeps stderr separate.
if [[ $stderr_output == "$output" ]]; then
    env -i "${auto_env[@]}" codex exec --json -c 'cli_auth_credentials_store="file"' \
        -C "$worktree" --sandbox "$sandbox" -- "$prompt" </dev/null >"$output" 2>&1
else
    env -i "${auto_env[@]}" codex exec --json -c 'cli_auth_credentials_store="file"' \
        -C "$worktree" --sandbox "$sandbox" -- "$prompt" </dev/null >"$output" 2>"$stderr_output"
fi
child_exit=$?
"$guard" --strict
case $? in
    0) ;;
    3) echo "STOP: leaked edits; inspect and attribute before reverting main"; exit 3 ;;
    4|5) echo "Report the guard verdict above; no clean-main claim" ;;
    *) echo "STOP: worktree guard failed"; exit 1 ;;
esac

if [[ $# -eq 3 && $child_exit -ne 0 ]]; then
    echo "ERROR: Codex execution failed (exit code: $child_exit)"
    echo "Last 20 lines of output:"
    tail -20 "$output"
fi
tail -40 "$output" || exit 1
# Emit the actual status after the child-controlled tail. The caller hands
# these values to delegated-run-check.sh, which also checks the JSONL.
printf 'codex exited %s; output: %s\n' "$child_exit" "$output"
