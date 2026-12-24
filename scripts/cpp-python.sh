#!/bin/bash
#: HOST-SURFACE: none - writes nothing itself; uv may create or repair CPP's environment in the checkout (or the --uv-env directory) and fill its cache
# cpp-python.sh - the one audited launcher for CPP's own Python modules (issue #2233).
#
# Command documents run CPP modules while standing inside a consumer repository.
# `python -m` puts the working directory first on sys.path, so a consumer
# `lib/creds.py` or `lib/security.py` would run in place of CPP's. This launcher
# holds the isolation once, so a document calls one short line instead of
# repeating the #2148 prefix:
#
#   "$CPP_DIR/scripts/cpp-python.sh" -m lib.creds get "$@"
#
# Usage:
#   cpp-python.sh [--system | --existing-env] [--uv-python VERSION] [--uv-env DIR]
#                 ( -m lib.<module> [args...] | -c CODE [args...] )
#
#   -m lib.<module>     run a CPP module (dotted identifiers under `lib` only)
#   -c CODE             run CODE with python -c, unchanged. Arbitrary Python, by
#                       design: this launcher guarantees the environment and
#                       the import path, not what the code does
#   --system            use the system python3 (3.11+) instead of uv - the form
#                       /cpp:init needs before uv is known to exist
#   --existing-env      use CPP's environment as it stands: <root>/.venv/bin/python,
#                       never uv. Nothing is created or synced, so a DIAGNOSTIC
#                       can run without changing what it is diagnosing; refused
#                       when that interpreter is absent
#   --uv-python VERSION pass `--python VERSION --no-python-downloads` to uv
#   --uv-env DIR        CPP's own uv environment directory (set AFTER the scrub)
#
# What it guarantees:
#   - Python runs with -P and PYTHONPATH set to the CPP root only, so neither the
#     working directory nor the caller's PYTHONPATH can supply a module.
#   - The CPP root comes from this file's own resolved location, else from the
#     fixed install list. CPP_DIR, FLOW_GATE_CPP_DIR, PYTHONPATH and the working
#     directory are never consulted for it.
#   - uv, python3 and the few tools used here are found by this script and run by
#     absolute path, skipping PATH entries that are empty, relative, or inside
#     the working tree. A `uv` or `python` planted in the consumer is not run.
#   - The #2148 scrub: UV_PROJECT_ENVIRONMENT, VIRTUAL_ENV, UV_PROJECT,
#     UV_WORKING_DIR, UV_WORKING_DIRECTORY, UV_CONFIG_FILE, PYTHONHOME.
#   - The caller's PATH and UV_PROJECT_ENVIRONMENT reach lib.cicd through the
#     CPP_RUNNER_TARGET_* handoffs, so target commands still see the consumer's
#     environment. The module's own PATH is the caller's (behind the CPP
#     environment's bin directory, as `uv run` arranges it).
#   - uv itself runs under the filtered PATH, so when it creates or repairs
#     CPP's environment it cannot pick an interpreter planted in the consumer.
#
# What it does NOT claim: HOME, and PATH entries outside the working tree, are
# the user's own and are trusted. A caller that controls the whole environment
# is outside this boundary.
#
# The interpreter line is an absolute /bin/bash on purpose: `env bash` would
# find bash through the caller's PATH, and a bash planted in the consumer would
# then run in place of this file. The script keeps to what bash 3.2 offers, so
# the system bash is enough everywhere, macOS included. A host with no /bin/bash
# cannot run it directly.
#
# Its own variables carry a `cppl_` prefix: bash keeps the export attribute of an
# inherited variable it assigns to, so a plain `cppl_mode=` or `cppl_uv_python=` here would
# silently rewrite the caller's exported value for everything started below.
#
# Exit status: the child's. 64 = refused, nothing was started (one line on
# stderr names the reason): no -m or -c, a -m argument that is not lib.<name>,
# an unknown leading option, a missing value, an unusable or too-old python3
# for --system, or no trusted tool or CPP checkout.

set -u

refuse() {
    printf 'cpp-python: refused - %s\n' "$1" >&2
    exit 64
}

# --- The working tree whose PATH entries are not trusted ---------------------
# The OUTERMOST ancestor of the physical working directory that holds `.git`
# (so a submodule or nested checkout does not make its enclosing repository
# trusted), else the working directory itself. The walk stops below HOME and
# `/`, which are never treated as a tree: every tool lives under `/`, and a HOME
# kept in git would otherwise hide ~/.local/bin.
physical_dir() {
    (CDPATH='' cd -P -- "$1" 2>/dev/null && pwd -P)
}

working_tree() {
    local here probe home tree=""
    here="$(pwd -P 2>/dev/null)" || here=""
    [ -n "$here" ] || { printf ''; return; }
    home=""
    [ -z "${HOME:-}" ] || home="$(physical_dir "$HOME")"
    probe="$here"
    while [ -n "$probe" ] && [ "$probe" != "/" ] && [ "$probe" != "$home" ]; do
        [ ! -e "$probe/.git" ] || tree="$probe"
        probe="${probe%/*}"
    done
    if [ -n "$tree" ]; then
        printf '%s' "$tree"
    elif [ "$here" = "/" ] || [ "$here" = "$home" ]; then
        printf ''
    else
        printf '%s' "$here"
    fi
}

cppl_tree="$(working_tree)"

inside_tree() {
    [ -n "$cppl_tree" ] || return 1
    case "$1/" in
        "$cppl_tree"/*) return 0 ;;
    esac
    return 1
}

# The caller's PATH, as inherited. Bash gives itself a default search path when
# it starts without one, so `${PATH+x}` cannot tell "the caller had a PATH" from
# "bash made one up": an inherited PATH is exported, the made-up one is not.
cppl_caller_path=""
cppl_caller_path_present=""
case "$(declare -p PATH 2>/dev/null)" in
    'declare -x '*)
        cppl_caller_path="$PATH"
        cppl_caller_path_present="x"
        ;;
esac

# The PATH entries this launcher trusts, in order: absolute, readable, and not
# inside the working tree. Computed once; tool lookup and the PATH handed to uv
# both read it, so the two can never disagree about what is trusted.
cppl_trusted_dirs=()
cppl_rest="${PATH-}"
while [ -n "$cppl_rest" ]; do
    cppl_entry="${cppl_rest%%:*}"
    if [ "$cppl_rest" = "$cppl_entry" ]; then cppl_rest=""; else cppl_rest="${cppl_rest#*:}"; fi
    case "$cppl_entry" in
        /*) ;;
        *) continue ;;
    esac
    cppl_real="$(physical_dir "$cppl_entry")" || continue
    [ -n "$cppl_real" ] || continue
    inside_tree "$cppl_real" && continue
    cppl_trusted_dirs+=("$cppl_real")
done

# The first executable NAME in a trusted directory, as an absolute path.
trusted_tool() {
    local dir
    for dir in "${cppl_trusted_dirs[@]+"${cppl_trusted_dirs[@]}"}"; do
        if [ -f "$dir/$1" ] && [ -x "$dir/$1" ]; then
            printf '%s' "$dir/$1"
            return 0
        fi
    done
    return 1
}

# The trusted directories as a PATH value: what uv itself is given.
trusted_path() {
    local dir out=""
    for dir in "${cppl_trusted_dirs[@]+"${cppl_trusted_dirs[@]}"}"; do
        out="${out:+$out:}$dir"
    done
    printf '%s' "$out"
}

# Defence in depth for a caller that runs `bash cpp-python.sh` itself: an honest
# bash found inside the working tree is refused. (A hostile one would never
# evaluate this; the absolute interpreter line above is what closes that case.)
case "${BASH:-}" in
    /*)
        cppl_bash_dir="$(physical_dir "${BASH%/*}")" || cppl_bash_dir=""
        if [ -n "$cppl_bash_dir" ] && inside_tree "$cppl_bash_dir"; then
            refuse "the bash running this launcher is inside the working tree ($BASH)"
        fi
        ;;
esac

cppl_env_bin="$(trusted_tool env)" || refuse "no env outside the working tree on PATH"
cppl_readlink_bin="$(trusted_tool readlink)" || refuse "no readlink outside the working tree on PATH"

# --- The CPP root ------------------------------------------------------------
# A shape check plus one content check: a tree that merely has a lib/cicd package,
# a pyproject.toml and a CLAUDE.md is not CPP unless the project is named so.
is_cpp_root() {
    local dir="$1" line table=""
    [ -f "$dir/lib/cicd/__init__.py" ] && [ -f "$dir/pyproject.toml" ] && [ -f "$dir/CLAUDE.md" ] || return 1
    # The `name` key of the [project] table, whatever TOML indentation, spacing
    # and quoting are used; a `name` under any other table does not count.
    local header='^[[:space:]]*\[[[:space:]]*([^]]*[^][:space:]])[[:space:]]*\]'
    local key="^[[:space:]]*(name|\"name\"|'name')[[:space:]]*=[[:space:]]*[\"']claude-power-pack[\"']"
    # A multiline string opens where a key's VALUE begins: after the line's FIRST
    # `=`, directly or as the first element of an array. Three quotes in a comment,
    # after another value, or inside an ordinary string open nothing.
    local opens="^[[:space:]]*[^=#[:space:]][^=]*=[[:space:]]*(\\[[[:space:]]*)?(\"\"\"|''')"
    local comment='^[[:space:]]*#'
    local multiline="" quote rest
    while IFS= read -r line || [ -n "$line" ]; do
        # Lines inside a TOML multiline string are text, whatever they look like:
        # a quoted example of `[project]` and `name = ...` is not a declaration.
        if [ -n "$multiline" ]; then
            case "$line" in *"$multiline"*) multiline="" ;; esac
            continue
        fi
        if [[ "$line" =~ $comment ]]; then
            continue
        fi
        if [[ "$line" =~ $opens ]]; then
            quote="${BASH_REMATCH[2]}"
            rest="${line#*"$quote"}"
            case "$rest" in *"$quote"*) ;; *) multiline="$quote" ;; esac
        fi
        [ -z "$multiline" ] || continue
        if [[ "$line" =~ $header ]]; then
            table="${BASH_REMATCH[1]}"
        elif [ "$table" = "project" ] && [[ "$line" =~ $key ]]; then
            return 0
        fi
    done < "$dir/pyproject.toml"
    return 1
}

self_dir() {
    local path="${BASH_SOURCE[0]}" hops=0 target
    while [ -L "$path" ]; do
        hops=$((hops + 1))
        [ "$hops" -le 40 ] || return 1
        target="$("$cppl_readlink_bin" -- "$path")" || return 1
        case "$target" in
            /*) path="$target" ;;
            *) path="${path%/*}/$target" ;;
        esac
    done
    case "$path" in
        */*) physical_dir "${path%/*}" ;;
        *) physical_dir . ;;
    esac
}

cppl_self_dir="$(self_dir)" || refuse "its own path does not resolve within 40 symlink hops (a cycle?)"
[ -n "$cppl_self_dir" ] || refuse "its own directory could not be read"

cppl_root=""
if is_cpp_root "${cppl_self_dir%/*}"; then
    cppl_root="${cppl_self_dir%/*}"
else
    # A copy outside a checkout (a legacy ~/.claude/scripts copy, or the copy a
    # generated Codex skill bundles): the same fixed list flow-finish-gate.sh uses.
    for cppl_candidate in "${HOME:-/nonexistent}/Projects/claude-power-pack" /opt/claude-power-pack \
                      "${HOME:-/nonexistent}/.claude-power-pack"; do
        cppl_real="$(physical_dir "$cppl_candidate")" || continue
        if [ -n "$cppl_real" ] && is_cpp_root "$cppl_real"; then
            cppl_root="$cppl_real"
            break
        fi
    done
fi
[ -n "$cppl_root" ] || refuse "no CPP checkout: not beside this script, nor in ~/Projects/claude-power-pack, /opt/claude-power-pack, ~/.claude-power-pack"
# PYTHONPATH is a colon-separated list. A checkout path with a colon in it cannot be named
# there, and one that ENDS in a colon leaves an empty entry, which Python reads as the
# working directory: the very thing this launcher keeps off the import path.
case "$cppl_root" in
    *:*) refuse "the CPP checkout path contains a colon ($cppl_root); it cannot be pinned on PYTHONPATH" ;;
esac

# --- Arguments ---------------------------------------------------------------
cppl_system=0
cppl_existing=0
cppl_uv_python=""
cppl_uv_env=""
cppl_mode=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --existing-env)
            cppl_existing=1
            shift
            ;;
        --system)
            cppl_system=1
            shift
            ;;
        --uv-python)
            if [ "$#" -lt 2 ] || [ -z "$2" ]; then refuse "--uv-python needs a version"; fi
            cppl_uv_python="$2"
            shift 2
            ;;
        --uv-env)
            if [ "$#" -lt 2 ] || [ -z "$2" ]; then refuse "--uv-env needs a directory"; fi
            cppl_uv_env="$2"
            shift 2
            ;;
        -m | -c)
            cppl_mode="$1"
            shift
            break
            ;;
        *)
            refuse "'$1' is not a launcher option; expected -m lib.<module> or -c CODE"
            ;;
    esac
done
[ -n "$cppl_mode" ] || refuse "nothing to launch; expected -m lib.<module> or -c CODE"
[ "$#" -ge 1 ] || refuse "$cppl_mode needs an argument"

if [ "$cppl_mode" = "-m" ]; then
    [[ "$1" =~ ^lib(\.[A-Za-z_][A-Za-z0-9_]*)+$ ]] || refuse "'$1' is not a CPP module (lib.<name>)"
fi

# -c CODE goes to Python as it is. The launcher's guarantees are the environment
# and the import path, never what the code does: whoever can call this file can
# call python, so a content check here would be no boundary, only a second,
# worse Python parser.
cppl_py_args=("$cppl_mode" "$@")

if [ "$cppl_existing" -eq 1 ] && [ "$cppl_system" -eq 1 ]; then
    refuse "--existing-env and --system name two different interpreters; give one"
fi
if [ "$cppl_existing" -eq 1 ] && { [ -n "$cppl_uv_python" ] || [ -n "$cppl_uv_env" ]; }; then
    refuse "--existing-env does not use uv; --uv-python and --uv-env do not apply"
fi
if [ "$cppl_system" -eq 1 ] && { [ -n "$cppl_uv_python" ] || [ -n "$cppl_uv_env" ]; }; then
    refuse "--system does not use uv; --uv-python and --uv-env do not apply"
fi

# --- Launch ------------------------------------------------------------------
cppl_scrub=(-u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR
    -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME)
cppl_handoff=("CPP_RUNNER_TARGET_PATH=$cppl_caller_path"
    "CPP_RUNNER_TARGET_PATH_PRESENT=$cppl_caller_path_present"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}")

# The caller's own values of everything this launcher replaces or removes, so a
# module that starts the CALLER's command (`lib.creds run -- <command>`) can give
# that command back the environment it was typed in. lib/creds/run.py reads
# these and removes them; nothing else needs them.
cppl_caller_names=(PYTHONPATH PATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT UV_PROJECT UV_WORKING_DIR
    UV_WORKING_DIRECTORY UV_CONFIG_FILE PYTHONHOME)
for cppl_name in "${cppl_caller_names[@]}"; do
    cppl_attrs="$(declare -p "$cppl_name" 2>/dev/null)"
    cppl_attrs="${cppl_attrs#declare -}"
    cppl_attrs="${cppl_attrs%% *}"
    case "$cppl_attrs" in
        *x*) cppl_handoff+=("CPP_CALLER_${cppl_name}=${!cppl_name}" "CPP_CALLER_${cppl_name}_PRESENT=x") ;;
        *) cppl_handoff+=("CPP_CALLER_${cppl_name}=" "CPP_CALLER_${cppl_name}_PRESENT=") ;;
    esac
done

if [ "$cppl_existing" -eq 1 ]; then
    # CPP's environment exactly as it stands. uv is never started, so nothing is
    # created, repaired or synced: a diagnostic must not change what it reports on.
    # The interpreter is run by its path INSIDE the environment (a venv's python is
    # normally a symlink to a base interpreter elsewhere, and following it would
    # lose the environment); the root is CPP's own tree, which a consumer does not
    # write, so that link is trusted as the rest of the root is.
    cppl_python_bin="$cppl_root/.venv/bin/python"
    if [ ! -f "$cppl_python_bin" ] || [ ! -x "$cppl_python_bin" ]; then
        refuse "no CPP environment at $cppl_root/.venv (--existing-env never creates one)"
    fi
    exec "$cppl_env_bin" "${cppl_scrub[@]}" "${cppl_handoff[@]}" "PYTHONPATH=$cppl_root" \
        "$cppl_python_bin" -P -B "${cppl_py_args[@]}"
fi

if [ "$cppl_system" -eq 1 ]; then
    cppl_python_bin="$(trusted_tool python3)" || refuse "no python3 outside the working tree on PATH"
    # -I: this probe must not import anything from the working directory either.
    # It reports the version, so an interpreter that cannot run at all (a version
    # manager's shim with nothing selected, say) is not misreported as an old one.
    cppl_version="$("$cppl_python_bin" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
    cppl_probe_status=$?
    if [ "$cppl_probe_status" -ne 0 ] || ! [[ "$cppl_version" =~ ^[0-9]+\.[0-9]+$ ]]; then
        refuse "python3 at $cppl_python_bin could not be run (probe exit $cppl_probe_status); it is not a usable interpreter"
    fi
    if [ "${cppl_version%%.*}" -lt 3 ] || { [ "${cppl_version%%.*}" -eq 3 ] && [ "${cppl_version#*.}" -lt 11 ]; }; then
        refuse "python3 at $cppl_python_bin is $cppl_version, older than 3.11, which has no -P (safe path); CPP needs Python 3.11+"
    fi
    exec "$cppl_env_bin" "${cppl_scrub[@]}" "${cppl_handoff[@]}" "PYTHONPATH=$cppl_root" \
        "$cppl_python_bin" -P -B "${cppl_py_args[@]}"
fi

cppl_uv_bin="$(trusted_tool uv)" || refuse "no uv outside the working tree on PATH"
cppl_bash_bin="$(trusted_tool bash)" || refuse "no bash outside the working tree on PATH"
cppl_uv_args=(run)
[ -z "$cppl_uv_python" ] || cppl_uv_args+=(--python "$cppl_uv_python" --no-python-downloads)
cppl_uv_args+=(--project "$cppl_root")
cppl_extra_env=()
[ -z "$cppl_uv_env" ] || cppl_extra_env+=("UV_PROJECT_ENVIRONMENT=$cppl_uv_env")

# uv runs under the TRUSTED path. When it has to create or repair CPP's
# environment it looks for an interpreter on PATH, and a `python3.11` planted in
# the consumer must not become CPP's interpreter. uv then starts the shim below,
# which hands the caller's own PATH back to the module (behind the environment's
# bin directory, exactly where `uv run` would have put it) and starts the
# environment's interpreter by absolute path.
# shellcheck disable=SC2016  # the shim's variables expand in the shim, not here
cppl_shim='cppl_shim_path=$1; cppl_shim_present=$2; shift 2
[ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ] || {
    printf "cpp-python: refused - uv did not provide a project environment\n" >&2; exit 64; }
# No trailing colon when the caller had no PATH: an empty entry means the cwd.
if [ -n "$cppl_shim_present" ]; then PATH="$VIRTUAL_ENV/bin:$cppl_shim_path"; else PATH="$VIRTUAL_ENV/bin"; fi
export PATH
unset cppl_shim_path cppl_shim_present
exec "$VIRTUAL_ENV/bin/python" -P "$@"'

exec "$cppl_env_bin" "${cppl_scrub[@]}" "${cppl_handoff[@]}" "PYTHONPATH=$cppl_root" "${cppl_extra_env[@]+"${cppl_extra_env[@]}"}" \
    "PATH=$(trusted_path)" \
    "$cppl_uv_bin" "${cppl_uv_args[@]}" "$cppl_bash_bin" -c "$cppl_shim" cpp-python "$cppl_caller_path" "$cppl_caller_path_present" "${cppl_py_args[@]}"
