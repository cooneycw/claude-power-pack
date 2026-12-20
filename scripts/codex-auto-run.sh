#!/usr/bin/env bash
# Run the initial or retry execution for /codex:auto (CPP #2025).
# Usage: codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]
# Sandbox mode comes exclusively from the session's CODEX_AUTO_SANDBOX.

auto_home=""
finish() {
    local status=$?
    if [[ -n $auto_home ]]; then
        if [[ -f $auto_home/launch-dirs.jsonl ]]; then
            codex_sweep_private_homes "$codex_home" "$worktree" --recorded "$auto_home/launch-dirs.jsonl" \
                "$auto_capture_parent" "$git_dir" || :
        fi
        rm -rf -- "$auto_home"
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

if [[ ! -r $script_dir/codex-child-env.sh ]]; then
    echo "STOP: codex-child-env.sh is required beside the installed runner" >&2
    exit 1
fi
# shellcheck disable=SC1091 # Resolved and checked beside the installed runner.
. "$script_dir/codex-child-env.sh"
# shellcheck disable=SC2034 # The sourced child runner and signal handler use this PID.
CODEX_CHILD_PID=""
trap 'codex_exit_on_signal 129' HUP
trap 'codex_exit_on_signal 130' INT
trap 'codex_exit_on_signal 143' TERM
runner_pid=$BASHPID

if ! auto_home=$(codex_private_home codex-auto-home.XXXXXX "$codex_home" "$worktree" "$runner_pid") ||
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
    PATH="$PATH" HOME="$auto_home" CODEX_HOME="$auto_home/codex" CODEX_AUTO_SANDBOX="$sandbox"
    LANG=C.UTF-8 LC_ALL=C.UTF-8 GH_CONFIG_DIR="$auto_home/.config/gh" GH_PROMPT_DISABLED=1
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$auto_git_config"
    GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=false GIT_SSH_COMMAND=false
)
for name in TERM TMPDIR SSL_CERT_FILE SSL_CERT_DIR NODE_EXTRA_CA_CERTS UV_OFFLINE \
    GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL; do
    [[ -v "$name" ]] && auto_env+=("$name=${!name}")
done
# Resolve the caller's cache before starting the child with a private HOME.
uv_cache=${UV_CACHE_DIR:-}
if [[ -z $uv_cache ]] && command -v uv >/dev/null 2>&1; then
    uv_cache=$(uv cache dir 2>/dev/null) || uv_cache=""
fi
[[ -n $uv_cache ]] && auto_env+=("UV_CACHE_DIR=$uv_cache")
codex_git_isolation implementation "$auto_home" || exit 1
auto_env+=("${CODEX_GIT_RESET_ENV[@]}")

if ! codex_executable=$(type -P codex); then
    echo "STOP: could not find the Codex CLI" >&2
    exit 1
fi

base_path=""
head=""
if ! git_dir=$(git rev-parse --absolute-git-dir); then
    echo "STOP: could not locate worktree Git metadata" >&2
    exit 1
fi
if [[ $# -eq 3 ]]; then
    # The comparison base belongs to this worktree. Its upstream may be an
    # as-yet unpushed branch, so resolve and record HEAD before the child runs.
    if ! head=$(git rev-parse --verify HEAD); then
        echo "STOP: could not resolve the pre-exec HEAD" >&2
        exit 1
    fi
    base_path="$git_dir/delegated-pre-exec-head"
    output="/tmp/codex-output-$3.jsonl"
    stderr_output="$output.stderr"
    snap_output="$git_dir/delegated-step4-exec.jsonl"
    snap_stderr="$snap_output.stderr"
else
    output="/tmp/codex-fix-$3-$4.jsonl"
    stderr_output="$output.stderr"
    snap_output="$git_dir/delegated-retry-exec.jsonl"
    snap_stderr="$snap_output.stderr"
fi
auto_capture_parent="${output%/*}"

# Refused attempts leave the last admitted execution's comparison base and stream intact.
codex_run_child "$PWD" /dev/null "" "" codex_check_config "$codex_home" "$worktree" "$auto_home/codex" || exit 1
if ! codex_run_child "$PWD" /dev/null "" "" codex_launch_implementation \
    "$codex_home" "$worktree" "$auto_capture_parent" "$git_dir" \
    "$output" "$stderr_output" "$base_path" "$head" "$auto_home/child-exit" \
    "$auto_home/launch-dirs.jsonl" "$git_dir/.delegated-launch.lock" \
    "${#auto_env[@]}" "${auto_env[@]}" "$codex_executable" exec --json \
    "${CODEX_CHILD_CONFIG[@]}" -c 'cli_auth_credentials_store="file"' -C "$worktree" --sandbox "$sandbox" -- "$prompt"; then
    exit 1
fi
IFS= read -r child_exit < "$auto_home/child-exit" || exit 1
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
    tail -20 "$snap_output"
fi
tail -40 "$snap_output" || exit 1
# Emit the actual status after the child-controlled tail. The caller hands
# these private snapshot paths to delegated-run-check.sh --stderr.
printf '\ncodex exited %s; output: %s; stderr: %s\n' "$child_exit" "$snap_output" "$snap_stderr"
