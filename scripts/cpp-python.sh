#!/bin/bash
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
#   cpp-python.sh [--system] [--uv-python VERSION] [--uv-env DIR]
#                 ( -m lib.<module> [args...] | -c CODE [args...] )
#
#   -m lib.<module>     run a CPP module (dotted identifiers under `lib` only)
#   -c CODE             run CODE; it must contain an import of `lib` (checked by
#                       Python's own parser before any of CODE runs - this keeps
#                       the launcher from being a general runner; it is not a
#                       sandbox)
#   --system            use the system python3 (3.11+) instead of uv - the form
#                       /cpp:init needs before uv is known to exist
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
# Exit status: the child's. 64 = refused, none of the caller's module or code
# ran (one line on stderr names the reason).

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

TREE="$(working_tree)"

inside_tree() {
    [ -n "$TREE" ] || return 1
    case "$1/" in
        "$TREE"/*) return 0 ;;
    esac
    return 1
}

# The caller's PATH, as inherited. Bash gives itself a default search path when
# it starts without one, so `${PATH+x}` cannot tell "the caller had a PATH" from
# "bash made one up": an inherited PATH is exported, the made-up one is not.
CALLER_PATH=""
CALLER_PATH_PRESENT=""
case "$(declare -p PATH 2>/dev/null)" in
    'declare -x '*)
        CALLER_PATH="$PATH"
        CALLER_PATH_PRESENT="x"
        ;;
esac

# The PATH entries this launcher trusts, in order: absolute, readable, and not
# inside the working tree. Computed once; tool lookup and the PATH handed to uv
# both read it, so the two can never disagree about what is trusted.
TRUSTED_DIRS=()
_rest="${PATH-}"
while [ -n "$_rest" ]; do
    _entry="${_rest%%:*}"
    if [ "$_rest" = "$_entry" ]; then _rest=""; else _rest="${_rest#*:}"; fi
    case "$_entry" in
        /*) ;;
        *) continue ;;
    esac
    _real="$(physical_dir "$_entry")" || continue
    [ -n "$_real" ] || continue
    inside_tree "$_real" && continue
    TRUSTED_DIRS+=("$_real")
done

# The first executable NAME in a trusted directory, as an absolute path.
trusted_tool() {
    local dir
    for dir in "${TRUSTED_DIRS[@]+"${TRUSTED_DIRS[@]}"}"; do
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
    for dir in "${TRUSTED_DIRS[@]+"${TRUSTED_DIRS[@]}"}"; do
        out="${out:+$out:}$dir"
    done
    printf '%s' "$out"
}

# Defence in depth for a caller that runs `bash cpp-python.sh` itself: an honest
# bash found inside the working tree is refused. (A hostile one would never
# evaluate this; the absolute interpreter line above is what closes that case.)
case "${BASH:-}" in
    /*)
        _bash_dir="$(physical_dir "${BASH%/*}")" || _bash_dir=""
        if [ -n "$_bash_dir" ] && inside_tree "$_bash_dir"; then
            refuse "the bash running this launcher is inside the working tree ($BASH)"
        fi
        ;;
esac

ENV_BIN="$(trusted_tool env)" || refuse "no env outside the working tree on PATH"
READLINK_BIN="$(trusted_tool readlink)" || refuse "no readlink outside the working tree on PATH"

# --- The CPP root ------------------------------------------------------------
# A shape check plus one content check: a tree that merely has a lib/cicd package,
# a pyproject.toml and a CLAUDE.md is not CPP unless the project is named so.
is_cpp_root() {
    local dir="$1" line
    [ -f "$dir/lib/cicd/__init__.py" ] && [ -f "$dir/pyproject.toml" ] && [ -f "$dir/CLAUDE.md" ] || return 1
    while IFS= read -r line || [ -n "$line" ]; do
        # `name = "claude-power-pack"`, whatever TOML spacing and quotes are used.
        if [[ "$line" =~ ^name[[:space:]]*=[[:space:]]*[\"\']claude-power-pack[\"\'] ]]; then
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
        target="$("$READLINK_BIN" -- "$path")" || return 1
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

SELF_DIR="$(self_dir)" || refuse "its own path does not resolve within 40 symlink hops (a cycle?)"
[ -n "$SELF_DIR" ] || refuse "its own directory could not be read"

ROOT=""
if is_cpp_root "${SELF_DIR%/*}"; then
    ROOT="${SELF_DIR%/*}"
else
    # A copy outside a checkout (a legacy ~/.claude/scripts copy, or the copy a
    # generated Codex skill bundles): the same fixed list flow-finish-gate.sh uses.
    for _candidate in "${HOME:-/nonexistent}/Projects/claude-power-pack" /opt/claude-power-pack \
                      "${HOME:-/nonexistent}/.claude-power-pack"; do
        _real="$(physical_dir "$_candidate")" || continue
        if [ -n "$_real" ] && is_cpp_root "$_real"; then
            ROOT="$_real"
            break
        fi
    done
fi
[ -n "$ROOT" ] || refuse "no CPP checkout: not beside this script, nor in ~/Projects/claude-power-pack, /opt/claude-power-pack, ~/.claude-power-pack"

# --- Arguments ---------------------------------------------------------------
SYSTEM=0
UV_PYTHON=""
UV_ENV=""
MODE=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --system)
            SYSTEM=1
            shift
            ;;
        --uv-python)
            [ "$#" -ge 2 ] && [ -n "$2" ] || refuse "--uv-python needs a version"
            UV_PYTHON="$2"
            shift 2
            ;;
        --uv-env)
            [ "$#" -ge 2 ] && [ -n "$2" ] || refuse "--uv-env needs a directory"
            UV_ENV="$2"
            shift 2
            ;;
        -m | -c)
            MODE="$1"
            shift
            break
            ;;
        *)
            refuse "'$1' is not a launcher option; expected -m lib.<module> or -c CODE"
            ;;
    esac
done
[ -n "$MODE" ] || refuse "nothing to launch; expected -m lib.<module> or -c CODE"
[ "$#" -ge 1 ] || refuse "$MODE needs an argument"

if [ "$MODE" = "-m" ]; then
    [[ "$1" =~ ^lib(\.[A-Za-z_][A-Za-z0-9_]*)+$ ]] || refuse "'$1' is not a CPP module (lib.<name>)"
fi

# -c: Python itself decides whether CODE imports from lib, before any of it
# runs. A text match here kept rejecting valid spellings (aliases, continued
# lines), and Python's parser has none of those gaps. BOOT parses CODE, refuses
# with 64 unless some statement imports `lib` or `lib.<x>`, then runs it as -c
# would: `__main__`, and sys.argv[0] == "-c".
BOOT='import ast, sys
code = sys.argv[1]
def refuse(reason):
    sys.stderr.write("cpp-python: refused - " + reason + "\n")
    raise SystemExit(64)
try:
    tree = ast.parse(code, "<string>")
except SyntaxError as error:
    refuse("the -c code is not valid Python (line %s: %s)" % (error.lineno, error.msg))
def imports_lib(node):
    if isinstance(node, ast.Import):
        return any(alias.name == "lib" or alias.name.startswith("lib.") for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and node.module is not None and (
            node.module == "lib" or node.module.startswith("lib."))
    return False
if not any(imports_lib(node) for node in ast.walk(tree)):
    refuse("the -c code does not import from lib; this is not a general Python runner")
sys.argv = ["-c"] + sys.argv[2:]
exec(compile(tree, "<string>", "exec"), {"__name__": "__main__", "__builtins__": __builtins__})'
if [ "$MODE" = "-c" ]; then
    PY_ARGS=(-c "$BOOT" "$@")
else
    PY_ARGS=(-m "$@")
fi

if [ "$SYSTEM" -eq 1 ] && { [ -n "$UV_PYTHON" ] || [ -n "$UV_ENV" ]; }; then
    refuse "--system does not use uv; --uv-python and --uv-env do not apply"
fi

# --- Launch ------------------------------------------------------------------
SCRUB=(-u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR
    -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME)
HANDOFF=("CPP_RUNNER_TARGET_PATH=$CALLER_PATH"
    "CPP_RUNNER_TARGET_PATH_PRESENT=$CALLER_PATH_PRESENT"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}")

# The caller's own values of everything this launcher replaces or removes, so a
# module that starts the CALLER's command (`lib.creds run -- <command>`) can give
# that command back the environment it was typed in. lib/creds/run.py reads
# these and removes them; nothing else needs them.
CALLER_NAMES=(PYTHONPATH PATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT UV_PROJECT UV_WORKING_DIR
    UV_WORKING_DIRECTORY UV_CONFIG_FILE PYTHONHOME)
for _name in "${CALLER_NAMES[@]}"; do
    _attrs="$(declare -p "$_name" 2>/dev/null)"
    _attrs="${_attrs#declare -}"
    _attrs="${_attrs%% *}"
    case "$_attrs" in
        *x*) HANDOFF+=("CPP_CALLER_${_name}=${!_name}" "CPP_CALLER_${_name}_PRESENT=x") ;;
        *) HANDOFF+=("CPP_CALLER_${_name}=" "CPP_CALLER_${_name}_PRESENT=") ;;
    esac
done

if [ "$SYSTEM" -eq 1 ]; then
    PYTHON_BIN="$(trusted_tool python3)" || refuse "no python3 outside the working tree on PATH"
    # -I: this probe must not import anything from the working directory either.
    # It reports the version, so an interpreter that cannot run at all (a version
    # manager's shim with nothing selected, say) is not misreported as an old one.
    _version="$("$PYTHON_BIN" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
    _probe_status=$?
    if [ "$_probe_status" -ne 0 ] || ! [[ "$_version" =~ ^[0-9]+\.[0-9]+$ ]]; then
        refuse "python3 at $PYTHON_BIN could not be run (probe exit $_probe_status); it is not a usable interpreter"
    fi
    if [ "${_version%%.*}" -lt 3 ] || { [ "${_version%%.*}" -eq 3 ] && [ "${_version#*.}" -lt 11 ]; }; then
        refuse "python3 at $PYTHON_BIN is $_version, older than 3.11, which has no -P (safe path); CPP needs Python 3.11+"
    fi
    exec "$ENV_BIN" "${SCRUB[@]}" "${HANDOFF[@]}" "PYTHONPATH=$ROOT" \
        "$PYTHON_BIN" -P -B "${PY_ARGS[@]}"
fi

UV_BIN="$(trusted_tool uv)" || refuse "no uv outside the working tree on PATH"
BASH_BIN="$(trusted_tool bash)" || refuse "no bash outside the working tree on PATH"
UV_ARGS=(run)
[ -z "$UV_PYTHON" ] || UV_ARGS+=(--python "$UV_PYTHON" --no-python-downloads)
UV_ARGS+=(--project "$ROOT")
EXTRA_ENV=()
[ -z "$UV_ENV" ] || EXTRA_ENV+=("UV_PROJECT_ENVIRONMENT=$UV_ENV")

# uv runs under the TRUSTED path. When it has to create or repair CPP's
# environment it looks for an interpreter on PATH, and a `python3.11` planted in
# the consumer must not become CPP's interpreter. uv then starts the shim below,
# which hands the caller's own PATH back to the module (behind the environment's
# bin directory, exactly where `uv run` would have put it) and starts the
# environment's interpreter by absolute path.
# shellcheck disable=SC2016  # the shim's variables expand in the shim, not here
SHIM='caller_path=$1; caller_path_present=$2; shift 2
[ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ] || {
    printf "cpp-python: refused - uv did not provide a project environment\n" >&2; exit 64; }
# No trailing colon when the caller had no PATH: an empty entry means the cwd.
if [ -n "$caller_path_present" ]; then PATH="$VIRTUAL_ENV/bin:$caller_path"; else PATH="$VIRTUAL_ENV/bin"; fi
export PATH
exec "$VIRTUAL_ENV/bin/python" -P "$@"'

exec "$ENV_BIN" "${SCRUB[@]}" "${HANDOFF[@]}" "PYTHONPATH=$ROOT" "${EXTRA_ENV[@]+"${EXTRA_ENV[@]}"}" \
    "PATH=$(trusted_path)" \
    "$UV_BIN" "${UV_ARGS[@]}" "$BASH_BIN" -c "$SHIM" cpp-python "$CALLER_PATH" "$CALLER_PATH_PRESENT" "${PY_ARGS[@]}"
