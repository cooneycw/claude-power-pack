#!/usr/bin/env bash
# Run the initial or retry execution for /codex:auto (CPP #2025).
# Usage: codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]
# Sandbox mode comes exclusively from the session's CODEX_AUTO_SANDBOX.

trap 'printf "CODEX_AUTO_EXIT=%d\n" "$?" >&2' EXIT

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
    codex exec --json -C "$worktree" --sandbox "$sandbox" -- "$prompt" </dev/null >"$output" 2>&1
else
    codex exec --json -C "$worktree" --sandbox "$sandbox" -- "$prompt" </dev/null >"$output" 2>"$stderr_output"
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
