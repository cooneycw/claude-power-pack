#!/usr/bin/env bash
# Shared local configuration admission for the managed Codex children.

# shellcheck disable=SC2034 # Sourced by both runners.
CODEX_CHILD_CONFIG=(
    -c 'approval_policy="never"'
    -c sandbox_workspace_write.network_access=false
    -c 'mcp_servers={}'
    -c 'shell_environment_policy={inherit="all",ignore_default_excludes=true,set={},exclude=[],include_only=[]}'
)

codex_check_config() {
    if ! python3 -I -c 'import tomllib' >/dev/null 2>&1; then
        echo "Codex config check requires Python 3.11 or later (tomllib)" >&2
        return 1
    fi
    python3 -I - "$1" "$2" "$PWD" <<'PY'
import stat
import sys
import tomllib
from pathlib import Path


def blocked_key(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"mcp_servers", "shell_environment_policy"}:
                return key
            if (key == "sandbox_workspace_write" and isinstance(child, dict)
                    and child.get("network_access") is True):
                return "sandbox_workspace_write.network_access"
            if found := blocked_key(child):
                return found
    if isinstance(value, list):
        for child in value:
            if found := blocked_key(child):
                return found
    return None


home, root, cwd = (Path(arg).resolve() for arg in sys.argv[1:])
layers = [
    ("/etc/codex/config.toml", Path("/etc/codex/config.toml")),
    ("CODEX_HOME/config.toml", home / "config.toml"),
]
try:
    child_path = cwd.relative_to(root)
except ValueError:
    sys.exit("Codex config check requires a working directory inside the worktree")
layers.append(("worktree .codex/config.toml", root / ".codex/config.toml"))
for part in child_path.parts:
    root /= part
    layers.append(("nested .codex/config.toml", root / ".codex/config.toml"))
for label, path in layers:
    try:
        path.lstat()
    except FileNotFoundError:
        continue
    except OSError:
        sys.exit(f"Codex config check could not inspect {label}")
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            sys.exit(f"Codex config check requires a regular file for {label}")
        with path.open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        sys.exit(f"Codex config check could not read or parse {label}")
    if key := blocked_key(config):
        sys.exit(f"Codex config check refuses {key} in {label}")
PY
}

codex_has_http_userinfo() {
    [[ $1 =~ [Hh][Tt][Tt][Pp][Ss]?://[^/@[:space:]]+@ ]]
}

codex_git_isolation() {
    # URL-scoped settings are separate Git keys; an unscoped reset cannot clear them.
    local -a git_resets=(credential.helper http.extraheader http.proxy)
    local mode=$1 local_config="$2/git-local-config" scope entry key value label i
    git config --includes --show-scope -z --get-regexp \
        '^(remote\..+\.(url|pushurl|proxy|proxyauthmethod)|url\..+\.(insteadof|pushinsteadof)|credential\..+\.helper|http\..+\.(extraheader|proxy))$' \
        > "$local_config" 2>/dev/null
    local git_cfg_exit=$?
    if [[ $git_cfg_exit -gt 1 ]]; then
        echo "STOP: could not identify worktree Git credential settings" >&2
        return 1
    fi
    while IFS= read -r -d '' scope && IFS= read -r -d '' entry; do
        case "$scope" in local|worktree) ;; *) continue ;; esac
        key=${entry%%$'\n'*}
        value=${entry#*$'\n'}
        case "$key" in
            remote.*.url|remote.*.pushurl|url.*.insteadof|url.*.pushinsteadof)
                if [[ $mode == implementation ]] && { codex_has_http_userinfo "$key" || codex_has_http_userinfo "$value"; }; then
                    # A URL subsection can hold the credential in the key itself.
                    case "$key" in
                        url.*) label="url.<redacted>.${key##*.}" ;;
                        *) label="$key"; codex_has_http_userinfo "$key" && label="remote.<redacted>.${key##*.}" ;;
                    esac
                    printf 'STOP: Git config %s contains HTTP URL user information\n' "$label" >&2
                    return 1
                fi
                ;;
            *)
                # These keys become environment values. Preserve the wider refusal
                # before exporting them, regardless of the URL scheme.
                if [[ $key == *://*@* ]]; then
                    if [[ $mode == review ]]; then
                        echo "CODEX_REVIEW_LOCAL_CREDENTIALS: present (scoped key redacted)"
                    fi
                    echo "STOP: a scoped Git credential key contains URL user information" >&2
                    return 1
                fi
                git_resets+=("$key")
                ;;
        esac
    done < "$local_config"
    if ! rm -- "$local_config"; then
        echo "STOP: could not remove temporary Git metadata" >&2
        return 1
    fi
    CODEX_GIT_RESET_ENV=()
    for i in "${!git_resets[@]}"; do
        CODEX_GIT_RESET_ENV+=("GIT_CONFIG_KEY_$i=${git_resets[i]}" "GIT_CONFIG_VALUE_$i=")
    done
    CODEX_GIT_RESET_ENV+=("GIT_CONFIG_COUNT=${#git_resets[@]}")
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    trap 'printf "CODEX_CHILD_ENV_EXIT=%d\n" "$?" >&2' EXIT
    if [[ $# != 2 ]]; then
        echo "Usage: codex-child-env.sh CODEX_HOME WORKTREE" >&2
        exit 2
    fi
    codex_check_config "$@"
fi
