#!/usr/bin/env bash
# Shared local configuration admission for the managed Codex children.

# shellcheck disable=SC2034 # Sourced by both runners.
CODEX_CHILD_CONFIG=(
    -c 'approval_policy="never"'
    -c sandbox_workspace_write.network_access=false
    -c 'web_search="disabled"'
    -c 'mcp_servers={}'
    -c 'shell_environment_policy={inherit="all",ignore_default_excludes=true,set={},exclude=[],include_only=[]}'
)

codex_require_python() {
    if ! python3 -I -c 'import tomllib' >/dev/null 2>&1; then
        echo "Codex config check requires Python 3.11 or later (tomllib)" >&2
        return 1
    fi
}

codex_sweep_private_homes() {
    command -v python3 >/dev/null || return 1
    python3 -I - "$@" <<'PY'
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

protected = tuple(Path(path).resolve() for path in sys.argv[1:3])
arguments = sys.argv[3:]
recorded = None
if arguments[:1] == ["--recorded"]:
    recorded = {}
    with Path(arguments[1]).open(encoding="utf-8") as journal:
        for line in journal:
            try:
                path, identity = json.loads(line)
                recorded[Path(path)] = identity
            except (TypeError, ValueError):
                continue
    arguments = arguments[2:]
if recorded is not None or arguments[:1] == ["--launch-staging"]:
    prefix = re.compile(r"\.codex-launch-(?:[a-z0-9_]{8}|[a-f0-9]{16})\Z")
    if recorded is None:
        arguments = arguments[1:]
else:
    prefix = re.compile(r"codex-(auto|review)-home\.[a-zA-Z0-9]{6}\Z")
cutoff = time.time() - 24 * 60 * 60
uid = os.geteuid()
directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def running(child):
    try:
        fd = os.open("runner.pid", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=child)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as marker:
        info = os.fstat(marker.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_size > 24:
            return True
        pid = int(marker.read().strip())
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def sweep(parent):
    if parent == protected[0] or protected[0] in parent.parents:
        return
    fd = os.open(parent, directory)
    try:
        with os.scandir(fd) as entries:
            for entry in entries:
                if not prefix.fullmatch(entry.name):
                    continue
                path = parent / entry.name
                if any(path == root or path in root.parents for root in protected):
                    continue
                try:
                    found = entry.stat(follow_symlinks=False)
                    if not stat.S_ISDIR(found.st_mode) or found.st_uid != uid:
                        continue
                    if recorded is None and found.st_mtime >= cutoff:
                        continue
                    if recorded is not None and (path not in recorded or recorded[path] not in (
                        None, [found.st_dev, found.st_ino],
                    )):
                        continue
                    child = os.open(entry.name, directory, dir_fd=fd)
                    try:
                        opened = os.fstat(child)
                        if (opened.st_dev, opened.st_ino) != (found.st_dev, found.st_ino):
                            continue
                        if recorded is None and running(child):
                            continue
                        shutil.rmtree(entry.name, dir_fd=fd)
                    finally:
                        os.close(child)
                except (OSError, ValueError):
                    continue
    finally:
        os.close(fd)


if shutil.rmtree.avoids_symlink_attacks:
    for parent in {Path(path).resolve() for path in arguments}:
        try:
            sweep(parent)
        except OSError:
            continue
PY
}

codex_private_home() {
    local pattern=$1 source=$2 worktree=$3 runner_pid=$4 temporary caller_home candidate parent mode private
    local dedicated="/var/tmp/cpp-codex-$EUID" fallback=/tmp
    local -a parents=()
    codex_require_python || return 1
    source=$(CDPATH='' cd -- "$source" && pwd -P) || return 1
    worktree=$(CDPATH='' cd -- "$worktree" && pwd -P) || return 1
    [[ $source != / && $worktree != / ]] || return 1
    temporary=$(CDPATH='' cd -- "${TMPDIR:-/tmp}" && pwd -P) || return 1
    caller_home=""
    if [[ -n ${HOME:-} ]]; then
        caller_home=$(CDPATH='' cd -- "$HOME" && pwd -P) 2>/dev/null || caller_home=""
        [[ $caller_home != / ]] || return 1
    fi
    if [[ ! -e $dedicated && ! -L $dedicated ]]; then
        mkdir -m 700 -- "$dedicated" 2>/dev/null || :
    fi
    # Codex's release CLI declines to create apply_patch aliases under TMPDIR.
    for candidate in "${XDG_RUNTIME_DIR:-}" "$dedicated" "$fallback"; do
        [[ -n $candidate && ! -L ${candidate%/} ]] || continue
        parent=$(CDPATH='' cd -- "$candidate" && pwd -P) 2>/dev/null || continue
        [[ $parent != / && $parent != "$source" && $parent != "$source/"* &&
           $parent != "$worktree" && $parent != "$worktree/"* && -w $parent ]] || continue
        [[ -z $caller_home || ( $parent != "$caller_home" && $parent != "$caller_home/"* ) ]] || continue
        if [[ $candidate != "$fallback" ]]; then
            [[ $temporary != / && $parent != "$temporary" && $parent != "$temporary/"* && -O $parent ]] || continue
            mode=$(stat -c '%a' -- "$parent") || continue
            if [[ $candidate == "$dedicated" ]]; then
                (( 8#$mode == 0700 )) || continue
            else
                (( (8#$mode & 022) == 0 )) || continue
            fi
        else
            fallback=$parent
        fi
        parents+=("$parent")
    done
    (( ${#parents[@]} > 0 )) || return 1
    codex_sweep_private_homes "$source" "$worktree" "${parents[@]}" || :
    for parent in "${parents[@]}"; do
        if private=$(mktemp -d -- "$parent/$pattern"); then
            if ! printf '%s\n' "$runner_pid" > "$private/runner.pid"; then
                rm -rf -- "$private"
                return 1
            fi
            if [[ $parent == "$fallback" ]]; then
                echo "Codex private home uses the temporary fallback. Helper PATH aliases may be unavailable." >&2
            fi
            printf '%s\n' "$private"
            return 0
        fi
    done
    return 1
}

codex_check_config() {
    codex_require_python || return 1
    python3 -I - "$1" "$2" "$PWD" "${3-}" "${4-}" "${5-}" "${6-}" "${7-}" "${8-}" <<'PY'
import base64
import hashlib
import json
import os
import re
import stat
import sys
import tomllib
from pathlib import Path


def blocked_key(value, names):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in names:
                return key
            if (key == "sandbox_workspace_write" and isinstance(child, dict)
                    and child.get("network_access") is True):
                return "sandbox_workspace_write.network_access"
            if found := blocked_key(child, names):
                return found
    if isinstance(value, list):
        for child in value:
            if found := blocked_key(child, names):
                return found
    return None


def read_config(path, label):
    try:
        path.lstat()
    except FileNotFoundError:
        return {}
    except OSError:
        sys.exit(f"Codex config check could not inspect {label}")
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            sys.exit(f"Codex config check requires a regular file for {label}")
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        sys.exit(f"Codex config check could not read or parse {label}")


def read_login(source):
    try:
        payload = source.read_bytes()
        login = json.loads(payload)
        if not isinstance(login, dict):
            raise ValueError("expected an auth object")
        return payload, login
    except (OSError, ValueError):
        sys.exit("Codex config check requires a readable, valid CODEX_HOME/auth.json")


OPENAI_ISSUER = "https://auth.openai.com"
OPENAI_ACCESS_AUDIENCE = "https://api.openai.com/v1"
CODEX_CLIENT_AUDIENCE = "app_EMoamEEZ73f0CkXaXp7hrann"


def reject_duplicate_keys(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError("duplicate auth field")
        output[key] = value
    return output


def jwt_field(segment):
    return json.loads(
        base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)),
        object_pairs_hook=reject_duplicate_keys,
    )


def valid_provider_jwt(token, audience, synthetic):
    if not isinstance(token, str) or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
        return False
    header, claims, signature = token.split(".")
    metadata, claims = jwt_field(header), jwt_field(claims)
    if not isinstance(metadata, dict) or not isinstance(claims, dict):
        return False
    if synthetic and (signature != "c2ln" or metadata.keys() != {"alg"} or claims.keys() != {"iss", "aud"}):
        return False
    audiences = claims.get("aud")
    if re.search(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{8,}", json.dumps([metadata, claims])):
        return False
    return (
        metadata.get("alg") == "RS256"
        and claims.get("iss") == OPENAI_ISSUER
        and (audiences == audience or audiences == [audience])
    )


def isolated_login(source, expected, owner, directory_identity, file_identity, synthetic):
    directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in source.parent.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
            os.close(directory)
            directory = child
        home = os.fstat(directory)
        if (f"{home.st_dev}:{home.st_ino}" != directory_identity or home.st_uid != owner
                or stat.S_IMODE(home.st_mode) not in (0o500, 0o700)):
            raise ValueError("source home identity")
        fd = os.open(source.name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (f"{info.st_dev}:{info.st_ino}" != file_identity or not stat.S_ISREG(info.st_mode)
                    or info.st_uid != owner or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) not in (0o400, 0o600) or info.st_size > 65536):
                raise ValueError("source credential attributes")
            payload = stream.read(65537)
    finally:
        os.close(directory)
    if len(payload) > 65536 or hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("source credential byte identity")
    login = json.loads(payload, object_pairs_hook=reject_duplicate_keys)
    if not isinstance(login, dict):
        raise ValueError("source auth object")
    if login.keys() in ({"OPENAI_API_KEY"}, {"auth_mode", "OPENAI_API_KEY"}) and login.get("auth_mode", "apikey") == "apikey":
        key = login["OPENAI_API_KEY"]
        if not isinstance(key, str) or not re.fullmatch(r"sk-(?:proj-[A-Za-z0-9_-]{20,256}|[A-Za-z0-9]{20,128})", key):
            raise ValueError("OpenAI API-key shape")
        if synthetic and key != "sk-proj-" + "x" * 32:
            raise ValueError("synthetic provider credential required")
        return login
    keys = {"auth_mode", "tokens", "OPENAI_API_KEY", "last_refresh"}
    if (login.keys() - keys or login.get("auth_mode") != "chatgpt" or login.get("OPENAI_API_KEY") is not None):
        raise ValueError("ChatGPT login schema")
    if "last_refresh" in login:
        timestamp = login["last_refresh"]
        if not isinstance(timestamp, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", timestamp, re.ASCII,
        ):
            raise ValueError("OpenAI refresh timestamp shape")
    tokens = login.get("tokens")
    if not isinstance(tokens, dict) or tokens.keys() not in (
        {"access_token", "id_token", "refresh_token", "account_id"},
        {"access_token", "id_token", "refresh_token"},
    ):
        raise ValueError("OpenAI token bundle schema")
    if not valid_provider_jwt(tokens["access_token"], OPENAI_ACCESS_AUDIENCE, synthetic):
        raise ValueError("access token provider shape")
    if not valid_provider_jwt(tokens["id_token"], CODEX_CLIENT_AUDIENCE, synthetic):
        raise ValueError("identity token provider shape")
    if "account_id" in tokens and tokens["account_id"] is not None:
        account = tokens["account_id"]
        if not isinstance(account, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", account, re.ASCII,
        ):
            raise ValueError("OpenAI account identity shape")
    refresh = tokens["refresh_token"]
    if not isinstance(refresh, str) or (refresh and not re.fullmatch(r"rt_[A-Za-z0-9_-]{8,512}", refresh)):
        raise ValueError("unrecognized refresh token shape")
    if synthetic and refresh not in ("", "rt_fixture-refresh"):
        raise ValueError("synthetic provider credential required")
    tokens["refresh_token"] = ""
    return login


def copy_login(source, target):
    try:
        if isolated:
            if source.parent != Path(sys.argv[1]):
                raise ValueError("source home must already be canonical")
            login = isolated_login(source, sys.argv[6], int(sys.argv[7]), sys.argv[8], sys.argv[9], synthetic)
            payload = json.dumps(login, separators=(",", ":")).encode("utf-8")
        else:
            payload, login = read_login(source)
        tokens = login.get("tokens")
        if not isolated and isinstance(tokens, dict) and "refresh_token" in tokens:
            # Codex 0.167.1 requires the field even for an access-only login.
            tokens["refresh_token"] = ""
            payload = json.dumps(login).encode("utf-8")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            os.fchmod(handle.fileno(), 0o400)
        if isolated:
            print(hashlib.sha256(payload).hexdigest())
    except (OSError, ValueError):
        if synthetic:
            sys.exit("Codex config check refused auth.json; interim Landlock accepts synthetic credentials only")
        sys.exit("Codex config check could not copy CODEX_HOME/auth.json")


home, root, cwd = (Path(arg).resolve() for arg in sys.argv[1:4])
destination = Path(sys.argv[4]) if sys.argv[4] else None
probe_only = sys.argv[5] == "probe"
synthetic = sys.argv[5] == "isolated-synthetic"
isolated = synthetic or sys.argv[5] == "isolated"
BASELINE_KEYS = {"mcp_servers", "shell_environment_policy"}
EXTERNAL_KEYS = {
    "notify", "model_provider", "model_providers", "requires_openai_auth", "hooks", "otel", "profile", "profiles",
    "base_url", "openai_base_url", "chatgpt_base_url", "experimental_realtime_webrtc_call_base_url",
    "experimental_realtime_ws_base_url",
}
layers = [
    ("/etc/codex/config.toml", Path("/etc/codex/config.toml")),
]
source_config = read_config(home / "config.toml", "CODEX_HOME/config.toml")
if destination is None and (key := blocked_key(source_config, BASELINE_KEYS)):
    sys.exit(f"Codex config check refuses {key} in CODEX_HOME/config.toml")
try:
    child_path = cwd.relative_to(root)
except ValueError:
    sys.exit("Codex config check requires a working directory inside the worktree")
layers.append(("worktree .codex/config.toml", root / ".codex/config.toml"))
for part in child_path.parts:
    root /= part
    layers.append(("nested .codex/config.toml", root / ".codex/config.toml"))
for label, path in layers:
    layer = read_config(path, label)
    if key := blocked_key(layer, BASELINE_KEYS) or blocked_key(layer, EXTERNAL_KEYS):
        sys.exit(f"Codex config check refuses {key} in {label}")

if destination is not None:
    sessions = home / "sessions"
    if not isolated and not sessions.is_dir():
        sys.exit("Codex config check requires an existing CODEX_HOME/sessions directory")
    config = []
    for key in ("model", "model_reasoning_effort"):
        if key in source_config:
            value = source_config[key]
            if not isinstance(value, str):
                sys.exit(f"Codex config check requires a string for {key} in CODEX_HOME/config.toml")
            encoded = json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")
            config.append(f"{key} = {encoded}\n")
    try:
        destination.mkdir(mode=0o700)
        destination.chmod(0o700)
        (destination / "config.toml").write_text("".join(config), encoding="utf-8")
    except (OSError, UnicodeError):
        sys.exit("Codex config check could not prepare the private CODEX_HOME")
    if probe_only:
        read_login(home / "auth.json")
        sys.exit(0)
    try:
        if isolated:
            (destination / "sessions").mkdir(mode=0o700)
        else:
            (destination / "sessions").symlink_to(sessions, target_is_directory=True)
    except OSError:
        sys.exit("Codex config check could not prepare private sessions")
    copy_login(home / "auth.json", destination / "auth.json")
    named_omissions = {
        "approval_policy", "check_for_update_on_startup", "env", "hooks", "log_dir", "mcp_servers", "notify",
        "plugins", "profile", "profiles", "projects", "sandbox_mode", "sandbox_workspace_write",
        "shell_environment_policy", "tui", "web_search",
    }
    omitted = source_config.keys() & named_omissions
    if any(key.endswith("_env") for key in source_config):
        omitted.add("*_env")
    if omitted:
        print(f"Codex private config omitted source keys: {', '.join(sorted(omitted))}", file=sys.stderr)
PY
}

codex_exit_on_signal() {
    if [[ -n ${CODEX_CHILD_PID:-} ]]; then
        local group="-$CODEX_CHILD_PID" attempt
        kill -TERM -- "$group" 2>/dev/null || :
        # The direct child can exit while a descendant still holds its pipes.
        for ((attempt = 0; attempt < 20; attempt++)); do
            kill -0 -- "$group" 2>/dev/null || break
            sleep 0.1
        done
        if ((attempt == 20)); then
            kill -KILL -- "$group" 2>/dev/null || :
        fi
        wait "$CODEX_CHILD_PID" || :
    fi
    exit "$1"
}

codex_run_child() {
    local directory=$1 input=$2 output=$3 error=$4 status=0
    shift 4
    # Put the job in its own process group and keep runner signal output separate.
    set -m
    (
        cd -- "$directory" || exit 1
        if [[ -z $output ]]; then
            "$@" <"$input"
        elif [[ $error == "$output" ]]; then
            "$@" <"$input" >"$output" 2>&1
        elif [[ -z $error ]]; then
            "$@" <"$input" >"$output"
        else
            "$@" <"$input" >"$output" 2>"$error"
        fi
    ) &
    CODEX_CHILD_PID=$!
    set +m
    wait "$CODEX_CHILD_PID" || status=$?
    CODEX_CHILD_PID=""
    return "$status"
}

codex_launch_implementation() {
    local source=$1 worktree=$2 capture_parent=$3 gitdir=$4
    shift 4
    codex_require_python || return 1
    codex_sweep_private_homes "$source" "$worktree" --launch-staging "$capture_parent" "$gitdir" || :
    python3 -I - "$@" <<'PY'
import fcntl
import json
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

stdout_path, stderr_path, base_path, head, result, journal_path, worktree_lock, env_size, *args = sys.argv[1:]
env_size = int(env_size)
environment = dict(value.split("=", 1) for value in args[:env_size])
command = args[env_size:]
directories = {}
changes = []
published = []
remove_backups = True
interrupted_by = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, interrupted_by)
mask_active = True


def check_interruption():
    if signal.sigpending() & interrupted_by:
        raise InterruptedError("launch interrupted")


def check_lock(info, device):
    if (not stat.S_ISREG(info.st_mode) or info.st_dev != device or info.st_nlink != 1
            or info.st_size != 0 or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise OSError("unsafe launch lock")


def lock(path, resources):
    directory = os.open(path.parent.resolve(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        device = os.fstat(directory).st_dev
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        expected = None
        try:
            fd = os.open(path.name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        except FileExistsError:
            expected = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            check_lock(expected, device)
            fd = os.open(path.name, flags, dir_fd=directory)
        resources.callback(os.close, fd)
        opened = os.fstat(fd)
        check_lock(opened, device)
        if expected is not None and not os.path.samestat(expected, opened):
            raise OSError("launch lock changed during open")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        check_lock(current, device)
        if not os.path.samestat(current, opened):
            raise OSError("launch lock changed during acquisition")
        return fd
    finally:
        os.close(directory)


def record(directory, value):
    journal.write(json.dumps([str(directory), value]) + "\n")
    journal.flush()


def stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def stage(target, *, stream):
    parent = target.parent.resolve()
    if parent not in directories:
        directory = parent / (".codex-launch-" + secrets.token_hex(8))
        record(directory, None)
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            record(directory, [])
            raise
        directories[parent] = directory
        info = directory.lstat()
        record(directory, [info.st_dev, info.st_ino])
        (directory / "runner.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        check_interruption()
    directory = directories[parent]
    original = None
    try:
        mode = target.lstat().st_mode
    except FileNotFoundError:
        mode = None
    if mode is not None:
        if stream:
            if not stat.S_ISREG(mode) or not mode & 0o222:
                raise OSError("output is not a writable regular file")
            os.close(os.open(target, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK))
        elif not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
            raise OSError("comparison base is not a file")
        original = directory / f"original-{len(changes)}"
        shutil.copy2(target, original, follow_symlinks=False)
        check_interruption()
    pending = directory / f"pending-{len(changes)}"
    changes.append((target, pending, original))
    return pending, mode


def capture(path, resources):
    pending, mode = stage(Path(path), stream=True)
    file = resources.enter_context(pending.open("xb"))
    if mode is not None:
        os.fchmod(file.fileno(), stat.S_IMODE(mode))
    return file


def rollback():
    complete = True
    for target, original, identity in reversed(published):
        try:
            try:
                current = stamp(target.lstat())
            except FileNotFoundError:
                current = None
            if current != identity:
                print(f"STOP: rollback skipped: target changed by another run: {target}", file=sys.stderr)
                continue
            if original is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(original, target)
        except OSError:
            complete = False
    return complete


with ExitStack() as resources:
    try:
        capture_path = Path(stdout_path)
        capture_lock = capture_path.with_name(f".{capture_path.name}.launch.lock")
        locks = []
        for lock_path in (Path(worktree_lock), capture_lock):
            operation = f"acquire launch lock {lock_path}"
            locks.append(lock(lock_path, resources))
        operation = "prepare the implementation output streams"
        journal = resources.enter_context(Path(journal_path).open("x", encoding="utf-8"))
        standard_input = resources.enter_context(open(os.devnull, "rb"))
        standard_output = capture(stdout_path, resources)
        standard_error = standard_output
        if stderr_path != stdout_path:
            standard_error = capture(stderr_path, resources)
        if base_path:
            operation = "prepare the pre-exec HEAD"
            pending_base, _ = stage(Path(base_path), stream=False)
            with os.fdopen(os.open(pending_base, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(head + "\n")
        operation = "start Codex with the prepared output streams"
        try:
            # All descriptors and rollback entries exist before publication.
            check_interruption()
            for target, pending, original in changes:
                identity = stamp(pending.lstat())
                os.replace(pending, target)
                published.append((target, original, identity))
            check_interruption()
            child = subprocess.Popen(command, env=environment, stdin=standard_input,
                                     stdout=standard_output, stderr=standard_error,
                                     close_fds=True, pass_fds=tuple(locks),
                                     preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask))
        except (OSError, subprocess.SubprocessError):
            remove_backups = rollback()
            if not remove_backups:
                Path(journal_path).unlink(missing_ok=True)
                for directory in directories.values():
                    print(f"STOP: a launch rollback could not finish; retained backup directory {directory}", file=sys.stderr)
            raise
        for directory in directories.values():
            shutil.rmtree(directory, ignore_errors=True)
        directories.clear()
        mask_active = False
        signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
        status = child.wait()
        Path(result).write_text(f"{status if status >= 0 else 128 - status}\n", encoding="utf-8")
    except (OSError, subprocess.SubprocessError):
        sys.exit(f"STOP: could not {operation}")
    finally:
        if remove_backups:
            for directory in directories.values():
                shutil.rmtree(directory, ignore_errors=True)
        if mask_active:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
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
