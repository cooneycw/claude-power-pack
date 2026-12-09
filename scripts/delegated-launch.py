#!/usr/bin/python3 -I
"""Stage a provider's private state and start it under a required isolation primitive."""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import platform
import re
import selectors
import shutil
import signal
import stat
import struct
import subprocess
import sys
import sysconfig
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

USAGE = 64
STAGING_REFUSED = 78
ISOLATION_REFUSED = 125
SYSTEM_EXEC_PATH = "/usr/local/bin:/usr/bin:/bin"
SYSTEM_READ_PATHS = (
    "/bin", "/sbin", "/lib", "/lib64", "/usr/bin", "/usr/sbin", "/usr/lib", "/usr/lib64",
    "/usr/local/bin", "/usr/local/lib", "/usr/share/ca-certificates", "/usr/share/zoneinfo",
    "/etc/hosts", "/etc/resolv.conf", "/etc/nsswitch.conf", "/etc/ld.so.cache",
    "/etc/passwd", "/etc/group", "/etc/ssl/certs", "/etc/localtime",
    "/dev/urandom", "/dev/zero",
)
READ_EXECUTE = (1 << 0) | (1 << 2) | (1 << 3)
WRITE = sum(1 << bit for bit in (1, 4, 5, 7, 8, 12, 13, 14))
FILE_RIGHTS = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 14)
LANDLOCK_SYSCALLS = (444, 445, 446)


@dataclass(frozen=True)
class Policy:
    read: tuple[Path, ...]
    write: tuple[Path, ...]
    projection_fd: int
    projection_writable: bool


class IsolationError(Exception):
    """A required primitive could not enforce the policy."""


class StagingError(Exception):
    """Private state or the requested policy could not be prepared."""


@dataclass(frozen=True)
class Adapter:
    executable: str
    home_env: str
    default_home: str
    credential: str
    session_directory: str
    stage_state: Callable[[Workspace, Projection], tuple[Path, list[str], str]]
    make_command: Callable[[argparse.Namespace, Path, Path, list[str]], list[str]]
    readonly_modes: frozenset[str]
    network_requirements: str


# Shipped deployment setting. Command arguments and the parent environment
# cannot choose a primitive or disable it.
DEPLOYMENT_PRIMITIVE = "landlock"


REGISTRY = Path("/etc/claude-power-pack/delegated-launch.json")
TRUST_ROOT = Path("/")
TRUST_UID = 0
MAX_PAYLOAD = 16 * 1024 * 1024
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def object_id(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", value):
        raise StagingError("invalid provisioned identity")
    return value


def relative_path(value: str) -> Path:
    p = Path(value)
    if not p.parts or p.is_absolute() or p.as_posix() != value or ".." in p.parts:
        raise StagingError("noncanonical path in provisioned manifest")
    excluded = {".git", ".codex", ".claude", ".config", ".mcp.json", ".env", ".ssh", "agents.md", "agents.override.md"}
    if any(part.casefold() in excluded for part in p.parts):
        raise StagingError("ambient configuration or credential path in provisioned manifest")
    return p


@contextmanager
def directory_at(base_fd: int, parts: tuple[str, ...]) -> Iterator[int]:
    descriptor = os.dup(base_fd)
    try:
        for part in parts:
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def directory(path: Path) -> Iterator[int]:
    if not path.is_absolute() or ".." in path.parts:
        raise StagingError("absolute provisioned directory required")
    root = os.open("/", DIRECTORY_FLAGS)
    try:
        with directory_at(root, path.parts[1:]) as fd:
            yield fd
    finally:
        os.close(root)


def identity(fd: int) -> tuple[int, int]:
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def read_entry(fd: int, path: Path, limit: int = MAX_PAYLOAD) -> tuple[bytes, os.stat_result]:
    with directory_at(fd, path.parts[:-1]) as parent:
        file_fd = os.open(path.name, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(file_fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                raise StagingError("manifest entry must be a bounded regular file with one link")
            data = stream.read(limit + 1)
    if len(data) > limit:
        raise StagingError("manifest entry exceeds size limit")
    return data, info


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def trusted_file(path: Path, fingerprint: bool = False) -> bytes:
    if not path.is_relative_to(TRUST_ROOT):
        raise StagingError("trusted file outside deployment root")
    parents = [path.parent, *path.parent.parents]
    for parent in parents:
        if not parent.is_relative_to(TRUST_ROOT):
            break
        with directory(parent) as fd:
            item = os.fstat(fd)
            if item.st_uid != TRUST_UID or item.st_mode & 0o022:
                raise StagingError("deployment file has an untrusted ancestor")
    with directory(path.parent) as fd:
        if not fingerprint:
            data, item = read_entry(fd, Path(path.name))
        else:
            file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(file_fd, "rb") as stream:
                item = os.fstat(stream.fileno())
                if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
                    raise StagingError("provider executable must be a regular file with one link")
                data = hashlib.file_digest(stream, "sha256").hexdigest().encode("ascii")
    if item.st_uid != TRUST_UID or item.st_mode & 0o022:
        raise StagingError("deployment file is not trusted")
    return data


@dataclass(frozen=True)
class Credential:
    owner: int
    source_sha256: str
    directory_identity: str
    file_identity: str


def verify_credential(source: Path, owner: int, expected: str, name: str) -> Credential:
    if type(owner) is not int or owner not in (0, os.geteuid()):
        raise StagingError("credential owner is not trusted")
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise StagingError("credential manifest digest is required")
    with directory(source) as fd:
        info = os.fstat(fd)
        if info.st_uid != owner or stat.S_IMODE(info.st_mode) not in (0o500, 0o700):
            raise StagingError("provider credential home permissions refused")
        data, item = read_entry(fd, Path(name), limit=65536)
        if (item.st_uid != owner or stat.S_IMODE(item.st_mode) not in (0o400, 0o600)
                or digest(data) != expected):
            raise StagingError("provider credential metadata or bytes refused")
        dev, inode = identity(fd)
    return Credential(owner, expected, f"{dev}:{inode}", f"{item.st_dev}:{item.st_ino}")


def verify_staged_credential(private: Path, adapter: Adapter, expected: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise StagingError("staged credential digest unavailable")
    with directory(private / "codex") as fd:
        data, item = read_entry(fd, Path(adapter.credential), limit=65536)
    if item.st_uid != os.geteuid() or stat.S_IMODE(item.st_mode) != 0o400 or digest(data) != expected:
        raise StagingError("staged credential bytes or permissions changed")


@dataclass(frozen=True)
class Workspace:
    name: str
    harness: str
    root: Path
    root_id: tuple[int, int]
    revision: str
    inputs: dict[Path, str]
    outputs: tuple[Path, ...]
    state: Path
    state_id: tuple[int, int]
    source: Path
    executable: Path
    runtime: tuple[Path, ...]
    credential: Credential
    resume_codec: str
    resume_records: dict[str, dict[str, object]]


def provision(name: str, harness: str, mode: str) -> Workspace:
    registry = json.loads(trusted_file(REGISTRY))
    if registry["schema"] != 1:
        raise StagingError("unknown deployment registry version")
    entry = registry["workspaces"][object_id(name)]
    if (entry["uid"], entry["harness"]) != (os.geteuid(), harness) or mode not in entry["modes"]:
        raise StagingError("workspace identity does not admit this owner, provider, and mode")
    if entry["profile"] != "interim-landlock-synthetic":
        raise IsolationError(
            "interim Landlock permits only credential-free synthetic tests; Codex reopens a writable credential "
            "path after the pre-spawn check; protected launch requires immutable credential binding and "
            "qualified isolation",
        )
    if entry.get("credential_scope") != "model-only":
        raise StagingError("provider credential scope attestation is required")
    exe = Path(entry["executable"])
    if trusted_file(exe, fingerprint=True).decode("ascii") != entry["executable_sha256"]:
        raise StagingError("provider identity has changed")
    root, source, state = (Path(entry[key]) for key in ("workspace", "provider_home", "state"))
    parents = (root, source, state)
    if any(not p.is_absolute() or p == Path("/") or p.resolve(strict=True) != p for p in parents):
        raise StagingError("workspace and private state require canonical dedicated roots")
    if len(set(parents)) != 3 or any(
        left.is_relative_to(right) for left in parents for right in parents if left != right
    ):
        raise StagingError("workspace and private state overlap")
    inputs = {relative_path(key): value for key, value in entry["inputs"].items()}
    if not inputs or any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in inputs.values()):
        raise StagingError("an explicit byte-bound input manifest is required")
    outputs = tuple(relative_path(key) for key in entry["outputs"])
    if len(set(outputs)) != len(outputs):
        raise StagingError("duplicate admitted output")
    runtime = tuple(Path(value) for value in entry.get("runtime_files", ()))
    for item in runtime:
        trusted_file(item)
    credential = verify_credential(
        source, entry["credential_uid"], entry["credential_sha256"], ADAPTERS[harness].credential,
    )
    return Workspace(
        name, harness, root, tuple(entry["workspace_identity"]), entry["revision"], inputs, outputs,
        state, tuple(entry["state_identity"]), source, exe, runtime, credential,
        entry.get("resume_codec", ""), entry.get("resume_records", {}),
    )



def verify_state(workspace: Workspace, reserved: int) -> None:
    with directory(workspace.state) as current:
        info = os.fstat(current)
        if (identity(current) != workspace.state_id or identity(reserved) != workspace.state_id
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise StagingError("supervisor state anchor changed or was not provisioned")


@dataclass(frozen=True)
class Projection:
    path: Path
    fd: int
    physical_id: tuple[int, int]


def verify_projection(workspace: Workspace, projection: Projection, state: int, *, pristine: bool) -> None:
    with directory_at(state, (projection.path.name,)) as entry:
        if identity(entry) != projection.physical_id or identity(projection.fd) != projection.physical_id:
            raise StagingError("private projection identity changed")
    expected_names: dict[Path, set[str]] = {}
    for path, expected in workspace.inputs.items():
        data, _ = read_entry(projection.fd, path)
        if digest(data) != expected:
            raise StagingError("projected input bytes changed")
        if pristine:
            for index, component in enumerate(path.parts):
                expected_names.setdefault(Path(*path.parts[:index]), set()).add(component)
    for parent, names in expected_names.items():
        with directory_at(projection.fd, parent.parts) as directory_fd:
            if set(os.listdir(directory_fd)) != names:
                raise StagingError("unapproved entry in the projection")


def copy_projected_input(target: int, path: Path, data: bytes, mode: int) -> None:
    parent = os.dup(target)
    try:
        for part in path.parts[:-1]:
            try:
                os.mkdir(part, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        options = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        descriptor = os.open(path.name, options, mode, dir_fd=parent)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
    finally:
        os.close(parent)


def verify_inputs(workspace: Workspace, target: int | None = None) -> dict[Path, tuple[int, int]]:
    parents = {}
    total = 0
    with directory(workspace.root) as root:
        if identity(root) != workspace.root_id:
            raise StagingError("provisioned workspace identity changed")
        for path, expected in workspace.inputs.items():
            with directory_at(root, path.parts[:-1]) as parent:
                found = identity(parent)
                if parents.setdefault(path.parent, found) != found:
                    raise StagingError("workspace input parent changed during materialization")
                data, info = read_entry(parent, Path(path.name))
            total += len(data)
            if total > 512 * 1024 * 1024:
                raise StagingError("projection exceeds byte limit")
            if digest(data) != expected:
                raise StagingError("provisioned workspace input bytes changed")
            if target is not None:
                copy_projected_input(target, path, data, 0o700 if info.st_mode & stat.S_IXUSR else 0o600)
    return parents


def clean_projection(projection: Projection, state: int) -> None:
    # Remove entries through the original open directory, even if another
    # process renamed it. Never walk the object now occupying the old name.
    try:
        for name in os.listdir(projection.fd):
            item = os.stat(name, dir_fd=projection.fd, follow_symlinks=False)
            if stat.S_ISDIR(item.st_mode):
                shutil.rmtree(name, dir_fd=projection.fd)
            else:
                os.unlink(name, dir_fd=projection.fd)
        try:
            with directory_at(state, (projection.path.name,)) as entry:
                if identity(entry) == projection.physical_id:
                    os.rmdir(projection.path.name, dir_fd=state)
        except (FileNotFoundError, NotADirectoryError):
            pass
    finally:
        os.close(projection.fd)


def create_entry(fd: int, name: str, data: bytes) -> None:
    file_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
    with os.fdopen(file_fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.fsync(fd)


def publish(fd: int, name: str, value: object) -> None:
    payload = json.dumps(value, separators=(",", ":")).encode()
    if len(payload) > MAX_PAYLOAD:
        raise StagingError("result exceeds publication limit")
    pending = ".pending-" + uuid.uuid4().hex
    create_entry(fd, pending, payload)
    try:
        # Publish a fresh immutable mailbox entry. Workspace files are never
        # overwritten by this stage; an integrator must consume verified bytes.
        os.link(pending, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.fsync(fd)
    finally:
        os.unlink(pending, dir_fd=fd)
        os.fsync(fd)


def resume_data(workspace: Workspace, state: int, record: str, home: Path, projection: Path) -> str:
    if workspace.resume_codec != "codex-data-v1":
        raise StagingError("this provider version has no qualified data-only resume codec")
    data, _ = read_entry(state, Path(f"resume-{object_id(record)}.json"))
    authorization = workspace.resume_records[record]
    if digest(data) != authorization["sha256"]:
        raise StagingError("resume record was not authorized by the supervisor manifest")
    value = json.loads(data)
    keys = {"schema", "workspace", "harness", "uid", "revision", "thread", "generation", "messages", "digest"}
    if not isinstance(value, dict) or value.keys() != keys or value["schema"] != 1:
        raise StagingError("resume record schema refused")
    if (value["workspace"], value["harness"], value["uid"], value["revision"]) != (
        workspace.name, workspace.harness, os.geteuid(), workspace.revision,
    ):
        raise StagingError("resume record provenance refused")
    thread = str(uuid.UUID(value["thread"]))
    generation = value["generation"]
    if (not isinstance(generation, int) or generation < 1
            or generation != authorization["generation"] or record != thread):
        raise StagingError("resume thread or generation refused")
    messages = value["messages"]
    if not isinstance(messages, list) or not messages or len(messages) > 1000:
        raise StagingError("resume messages missing or too large")
    records = [{"type": "session_meta", "payload": {"id": thread, "cwd": str(projection)}}]
    for item in messages:
        if not isinstance(item, dict) or item.keys() != {"role", "text"}:
            raise StagingError("resume message fields refused")
        if item["role"] not in ("user", "assistant") or not isinstance(item["text"], str):
            raise StagingError("resume message data refused")
        records.append({"type": "response_item", "payload": {"type": "message", "role": item["role"],
                        "content": [{"type": "input_text" if item["role"] == "user" else "output_text",
                                     "text": item["text"]}]}})
    if digest(json.dumps(messages, sort_keys=True).encode()) != value["digest"]:
        raise StagingError("resume record bytes changed")
    (home / "sessions" / f"rollout-2000-01-01T00-00-00-{thread}.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in records), encoding="utf-8",
    )
    return thread


def capture_session(
    workspace: Workspace, home: Path, resumed: str | None, next_generation: int,
) -> dict[str, object] | None:
    if workspace.resume_codec != "codex-data-v1":
        return None
    sessions = home / "sessions"
    with directory(sessions) as fd:
        files = sorted(name for name in os.listdir(fd) if name.startswith("rollout-") and name.endswith(".jsonl"))
        if not files:
            return None
        if len(files) != 1:
            raise StagingError("multiple provider session records")
        data, _ = read_entry(fd, Path(files[0]))
    rows = [json.loads(line) for line in data.splitlines()]
    if not rows or len(rows) > 1001 or not isinstance(rows[0], dict) or rows[0].get("type") != "session_meta":
        raise StagingError("unknown provider session record")
    thread = str(uuid.UUID(rows[0]["payload"]["id"]))
    if resumed is not None and resumed != thread:
        raise StagingError("provider session identity changed")
    messages = []
    for row in rows[1:]:
        if not isinstance(row, dict) or row.keys() != {"type", "payload"} or row["type"] != "response_item":
            raise StagingError("provider session has unqualified record type")
        item = row["payload"]
        if not isinstance(item, dict) or item.keys() != {"type", "role", "content"} or item["type"] != "message":
            raise StagingError("provider session has unqualified message structure")
        role = item["role"]
        if role not in ("user", "assistant"):
            raise StagingError("provider session contains a non-conversation role")
        kind = "input_text" if role == "user" else "output_text"
        content = item["content"]
        if not isinstance(content, list) or not content:
            raise StagingError("provider record missing conversation text")
        text = []
        for part in content:
            if not isinstance(part, dict) or part.keys() != {"type", "text"} or part["type"] != kind:
                raise StagingError("provider record has unqualified content")
            if not isinstance(part["text"], str):
                raise StagingError("provider record is not plain text")
            text.append(part["text"])
        messages.append({"role": role, "text": "\n".join(text)})
    if not messages:
        raise StagingError("provider session has no conversation")
    return {
        "schema": 1, "workspace": workspace.name, "harness": workspace.harness, "uid": os.geteuid(),
        "revision": workspace.revision, "thread": thread, "generation": next_generation,
        "messages": messages, "digest": digest(json.dumps(messages, sort_keys=True).encode()),
    }

def landlock_apply(policy: Policy) -> None:
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "aarch64"}:
        raise IsolationError("unsupported platform")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    create, add, restrict = LANDLOCK_SYSCALLS

    def checked(operation: str, result: int) -> int:
        if result < 0:
            raise IsolationError(f"{operation}: {os.strerror(ctypes.get_errno())}")
        return result

    abi = checked("ABI query", libc.syscall(create, None, 0, 1))
    if abi < 3:
        raise IsolationError("ABI 3 or later required to mediate file truncation")
    # ABI 5 adds IOCTL_DEV. Deny device ioctl except through already-open
    # standard streams, which are intentional inputs and outputs.
    handled = (1 << (16 if abi >= 5 else 15)) - 1
    attributes = struct.pack("=Q", handled)
    ruleset = checked("create ruleset", libc.syscall(create, attributes, len(attributes), 0))
    def add_rule(descriptor: int, rights: int) -> None:
        mode = os.fstat(descriptor).st_mode
        allowed = rights if stat.S_ISDIR(mode) else rights & FILE_RIGHTS
        rule = struct.pack("=Qi", allowed, descriptor)
        checked("add path rule", libc.syscall(add, ruleset, 1, rule, 0))

    try:
        projection_rights = READ_EXECUTE | WRITE if policy.projection_writable else READ_EXECUTE
        add_rule(policy.projection_fd, projection_rights)
        for paths, rights in ((policy.read, READ_EXECUTE), (policy.write, READ_EXECUTE | WRITE)):
            for path in paths:
                descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
                try:
                    add_rule(descriptor, rights)
                finally:
                    os.close(descriptor)
        checked("set no_new_privs", libc.prctl(38, 1, 0, 0, 0))
        checked("restrict self", libc.syscall(restrict, ruleset, 0))
    finally:
        os.close(ruleset)


PRIMITIVES = {"landlock": landlock_apply}


def enforce(policy: Policy) -> None:
    try:
        PRIMITIVES[DEPLOYMENT_PRIMITIVE](policy)
    except (IsolationError, OSError, KeyError) as error:
        print(f"delegated-launch: {DEPLOYMENT_PRIMITIVE} refused: {error}", file=sys.stderr, flush=True)
        os._exit(ISOLATION_REFUSED)


def stage_codex(plan: Workspace, workspace: Projection) -> tuple[Path, list[str], str]:
    source = plan.source
    helper = Path(__file__).resolve().with_name("codex-child-env.sh")
    # Use the same private-home and serializer as the managed auto/review runners.
    command = '''
source "$1" || exit 1
home=$(codex_private_home codex-auto-home.XXXXXX "$2" "$3" "$4") || exit 1
if ! serialized=$(codex_check_config "$2" "$3" "$home/codex" isolated-synthetic "$5" "$6" "$7" "$8"); then
    rm -rf -- "$home"
    exit 1
fi
printf '%s\\0' "$home" "$serialized" "${CODEX_CHILD_CONFIG[@]}"
'''
    result = subprocess.run(
        ["/bin/bash", "-c", command, "delegated-stage", str(helper), str(source), ".",
         str(os.getpid()), plan.credential.source_sha256, str(plan.credential.owner),
         plan.credential.directory_identity, plan.credential.file_identity],
        preexec_fn=lambda: os.fchdir(workspace.fd),
        close_fds=True,
        env={"PATH": f"{Path(sys.executable).parent}:{SYSTEM_EXEC_PATH}", "HOME": str(source.parent)},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise StagingError("private provider state could not be staged")
    home, serialized, *config, _ = result.stdout.decode().split("\0")
    return Path(home), config, serialized


def covered(path: Path, parents: tuple[Path, ...]) -> bool:
    return any(path.is_relative_to(parent) for parent in parents)


def prepare_policy(workspace: Workspace, private: Path, projection: Projection, mode: str) -> Policy:
    adapter = ADAPTERS[workspace.harness]
    system_paths = tuple(Path(path).resolve() for path in SYSTEM_READ_PATHS if Path(path).exists())
    python_library = Path(sysconfig.get_path("stdlib")).resolve(strict=True)
    python_shared = Path(str(sysconfig.get_config_var("LIBDIR"))) / str(sysconfig.get_config_var("INSTSONAME"))
    read = system_paths + (workspace.executable, Path(sys.executable).resolve(strict=True),
                           python_library, *workspace.runtime)
    if python_shared.is_file():
        read += (python_shared.resolve(strict=True),)
    write = (private, Path("/dev/null"))
    forbidden = (
        workspace.source, workspace.root, workspace.state, Path.home().resolve(), Path("/proc"),
        Path("/run/kyle"), Path("/run/secrets"), (workspace.source / adapter.credential).resolve(strict=True),
    )
    grants = read + write + (projection.path,)
    if any(covered(path, grants) for path in forbidden) or any(
        covered(path, forbidden) for path in (*read, *write)
    ):
        raise StagingError("path policy would expose parent state")
    return Policy(tuple(dict.fromkeys(read)), tuple(dict.fromkeys(write)), projection.fd,
                  mode not in adapter.readonly_modes)


def codex_command(
    args: argparse.Namespace, executable: Path, answer: Path, config: list[str],
) -> list[str]:
    # The outer policy applies to Codex itself and its subprocesses.
    sandbox = "read-only" if args.mode in {"ask", "code_review"} else "danger-full-access"
    command = [str(executable), "exec", "--sandbox", sandbox, "--skip-git-repo-check",
               *config, "-c", 'cli_auth_credentials_store="file"']
    if args.mode == "ask":
        command += ["--color", "never", "--output-last-message", str(answer)]
        if args.resume:
            command += ["resume", args.resume]
    else:
        command += ["--json"]
    return [*command, "--", args.prompt]


ADAPTERS = {
    "codex": Adapter(
        executable="codex",
        home_env="CODEX_HOME",
        default_home=".codex",
        credential="auth.json",
        session_directory="sessions",
        # The existing staging helper owns the serializer and config allowlist.
        stage_state=stage_codex,
        make_command=codex_command,
        readonly_modes=frozenset({"ask", "code_review"}),
        network_requirements="provider HTTPS and system DNS",
    ),
}


def arm_subreaper() -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    value = ctypes.c_int()
    if libc.prctl(36, 1, 0, 0, 0) or libc.prctl(37, ctypes.byref(value), 0, 0, 0) or value.value != 1:
        raise IsolationError("supervisor could not arm child subreaper")
    try:
        fd = pidfd_open(os.getpid())
        try:
            pidfd_signal(fd, 0)
        finally:
            os.close(fd)
    except OSError as error:
        raise IsolationError("supervisor requires working pidfd process control") from error


def process_syscall(number: int, *arguments: int) -> int:
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "aarch64"}:
        raise OSError("pidfd platform unsupported")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    result = libc.syscall(number, *arguments)
    if result < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return result


def pidfd_open(pid: int) -> int:
    return process_syscall(434, pid, 0)


def pidfd_signal(fd: int, signum: int) -> None:
    process_syscall(424, fd, signum, 0, 0)


def drain_children() -> None:
    """Release only on ECHILD; detached descendants become direct children."""
    terminate_at = time.monotonic() + 0.25
    deadline = terminate_at + 4
    children = Path(f"/proc/self/task/{os.getpid()}/children")
    notified = set()
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid:
            continue
        for item in children.read_text(encoding="ascii").split():
            target = int(item)
            try:
                fd = pidfd_open(target)
                try:
                    if item not in children.read_text(encoding="ascii").split():
                        continue
                    if time.monotonic() >= terminate_at:
                        pidfd_signal(fd, signal.SIGKILL)
                    elif target not in notified:
                        pidfd_signal(fd, signal.SIGTERM)
                        notified.add(target)
                finally:
                    os.close(fd)
            except ProcessLookupError:
                continue
        time.sleep(0.025)
    raise IsolationError("unable to prove all delegated descendants exited")


def run_provider(
    command: list[str], environment: dict[str, str], workspace: Projection, policy: Policy,
) -> int:
    # Give the child EOF plus two one-way pipes. Passing through an inherited
    # terminal as fd 1 or 2 could also grant a readable descriptor.
    interrupted = False

    def forward(_signum: int, _frame: object) -> None:
        nonlocal interrupted
        interrupted = True

    def enter_projection() -> None:
        os.fchdir(workspace.fd)
        enforce(policy)

    handlers = {
        signum: signal.signal(signum, forward) for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
    }
    try:
        if interrupted:
            return 143
        child = subprocess.Popen(
            command, env=environment, close_fds=True, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            preexec_fn=enter_projection,
        )
        assert child.stdout is not None and child.stderr is not None
        with child.stdout, child.stderr, selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ, sys.stdout.buffer)
            selector.register(child.stderr, selectors.EVENT_READ, sys.stderr.buffer)
            drained = False
            while True:
                status = child.poll()
                if interrupted and status is None:
                    try:
                        os.killpg(child.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        status = child.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(child.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        status = child.wait(timeout=2)
                if status is not None and not drained:
                    drain_children()
                    drained = True
                if drained and not selector.get_map():
                    if interrupted:
                        return 143
                    assert status is not None
                    return status if status >= 0 else 128 - status
                for key, _ in selector.select(timeout=0.05):
                    data = os.read(key.fd, 65536)
                    if data:
                        key.data.write(data)
                        key.data.flush()
                    else:
                        selector.unregister(key.fileobj)
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(USAGE, f"delegated-launch: {message}\n")


def collect_outputs(workspace: Workspace, projection: Projection) -> dict[str, dict[str, str]]:
    records = {}
    for path in workspace.outputs:
        try:
            data, _ = read_entry(projection.fd, path)
        except FileNotFoundError:
            continue
        records[path.as_posix()] = {
            "sha256": digest(data), "base64": base64.b64encode(data).decode("ascii"),
        }
    return records


def run_workspace(args: argparse.Namespace, adapter: Adapter, workspace: Workspace, state: int) -> int:
    verify_state(workspace, state)
    # One durable reservation per provisioned workspace. Never reclaim a stale
    # reservation by PID or wall clock; an independent recovery must prove drain.
    run_id = uuid.uuid4().hex
    try:
        create_entry(state, workspace.name + ".lease", run_id.encode())
    except FileExistsError as error:
        raise IsolationError("workspace exclusion is held or indeterminate") from error
    drained = False
    private = None
    projection = None
    try:
        verify_state(workspace, state)
        arm_subreaper()
        projection_name = "input-" + run_id
        os.mkdir(projection_name, mode=0o700, dir_fd=state)
        projection_fd = os.open(projection_name, DIRECTORY_FLAGS, dir_fd=state)
        projection = Projection(workspace.state / projection_name, projection_fd, identity(projection_fd))
        before = verify_inputs(workspace, projection.fd)
        if args.resume is not None and workspace.resume_codec != "codex-data-v1":
            raise StagingError("provider version cannot resume from the data-only format")
        private, config, serialized = adapter.stage_state(workspace, projection)
        scratch = private / "tmp"
        scratch.mkdir(mode=0o700)
        generation = 1
        if args.resume is not None:
            args.resume = resume_data(workspace, state, args.resume, private / "codex", projection.path)
            previous = workspace.resume_records[args.resume]["generation"]
            assert isinstance(previous, int)
            generation = previous + 1
        policy = prepare_policy(workspace, private, projection, args.mode)
        answer = private / "answer"
        environment = {
            "PATH": SYSTEM_EXEC_PATH, "HOME": str(private), adapter.home_env: str(private / "codex"),
            "TMPDIR": str(scratch), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "false", "GIT_SSH_COMMAND": "false", "GH_PROMPT_DISABLED": "1",
        }
        # The answer handle is established by the supervisor, never reopened by
        # pathname after a provider with write access to the private home exits.
        with answer.open("x+b") as output:
            try:
                verify_state(workspace, state)
                verify_staged_credential(private, adapter, serialized)
                verify_projection(workspace, projection, state, pristine=True)
                status = run_provider(
                    adapter.make_command(args, workspace.executable, answer, config),
                    environment, projection, policy,
                )
            except FileNotFoundError:
                return 127
            except (OSError, subprocess.SubprocessError):
                return 126
            finally:
                drain_children()
                drained = True
            if status != 0:
                return status
            if verify_inputs(workspace) != before:
                raise StagingError("workspace input parent changed before publication")
            result = {
                "schema": 1, "workspace": workspace.name, "revision": workspace.revision,
                "run": run_id, "outputs": collect_outputs(workspace, projection),
                "credential": {"source_sha256": workspace.credential.source_sha256, "serialized_sha256": serialized},
                "resume": capture_session(workspace, private / "codex", args.resume, generation),
            }
            verify_state(workspace, state)
            verify_projection(workspace, projection, state, pristine=False)
            publish(state, f"result-{run_id}.json", result)
            if args.mode == "ask":
                shutil.copyfileobj(output, sys.stdout.buffer)
            return 0
    finally:
        if not drained:
            drain_children()
        if private is not None:
            shutil.rmtree(private)
        if projection is not None:
            clean_projection(projection, state)
        os.unlink(workspace.name + ".lease", dir_fd=state)
        os.fsync(state)


def main() -> int:
    network = ", ".join(f"{name}: {adapter.network_requirements}" for name, adapter in ADAPTERS.items())
    parser = Parser(allow_abbrev=False, epilog=f"Provider network requirements ({network}).")
    parser.add_argument("--harness", choices=ADAPTERS, required=True)
    parser.add_argument("--mode", choices=("ask", "exec", "auto", "code_review"), required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--resume", metavar="DELEGATED_THREAD")
    parser.add_argument("prompt")
    args = parser.parse_args()
    if args.resume is not None and args.mode != "ask":
        parser.error("--resume requires ask mode")
    try:
        workspace = provision(args.workspace, args.harness, args.mode)
        with directory(workspace.state) as state:
            return run_workspace(args, ADAPTERS[args.harness], workspace, state)
    except IsolationError as error:
        print(f"delegated-launch: isolation refused: {error}", file=sys.stderr)
        return ISOLATION_REFUSED
    except (OSError, StagingError, ValueError, KeyError, TypeError) as error:
        print(f"delegated-launch: staging or publication refused ({type(error).__name__})", file=sys.stderr)
        return STAGING_REFUSED


if __name__ == "__main__":
    sys.exit(main())
