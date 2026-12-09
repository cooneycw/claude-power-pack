#!/usr/bin/python3 -I
"""Stage a provider's private state and start it under a required isolation primitive."""

from __future__ import annotations

import argparse
import base64
import ctypes
import fcntl
import hashlib
import json
import os
import platform
import re
import selectors
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import sysconfig
import tempfile
import time
import traceback
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NoReturn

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
    output_fd: int | None = None
    cwd_fd: int | None = None
    input_fd: int | None = None
    framed_progress: bool = False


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
ENABLED_PROFILES = frozenset({"interim-landlock-synthetic"})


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
    routing: dict[str, Any]


def deployment_registry() -> dict[str, Any]:
    registry = json.loads(trusted_file(REGISTRY))
    if registry["schema"] != 1:
        raise StagingError("unknown deployment registry version")
    return registry


def provision(name: str, harness: str, mode: str) -> Workspace:
    registry = deployment_registry()
    entry = registry["workspaces"][object_id(name)]
    if (entry["uid"], entry["harness"]) != (os.geteuid(), harness) or mode not in entry["modes"]:
        raise StagingError("workspace identity does not admit this owner, provider, and mode")
    if entry["profile"] not in ENABLED_PROFILES:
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
        entry.get("resume_codec", ""), entry.get("resume_records", {}), entry.get("routing", {}),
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


def verify_projection(
    workspace: Workspace, projection: Projection, state: int, *, pristine: bool, output: int | None = None,
) -> None:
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
    if output is not None:
        with directory_at(projection.fd, ("outputs",)) as entry:
            if identity(entry) != identity(output):
                raise StagingError("fresh output directory identity changed")
        if pristine:
            expected_names.setdefault(Path(), set()).add("outputs")
            expected_names[Path("outputs")] = set()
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
    publish_bytes(fd, name, json.dumps(value, separators=(",", ":")).encode())


def publish_bytes(fd: int, name: str, payload: bytes) -> None:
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
        if policy.output_fd is not None:
            add_rule(policy.output_fd, READ_EXECUTE | WRITE)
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
    if getattr(args, "route", None) is not None:
        command += ["--model", args.model, "-c", "model_reasoning_effort=" + json.dumps(args.effort)]
        for image in args.images:
            command += ["--image", image.as_posix()]
    if args.mode == "ask":
        command += ["--color", "never", "--output-last-message", str(answer)]
        if args.resume:
            command += ["resume", args.resume]
    else:
        command += ["--json"]
        if args.mode == "code_review" and getattr(args, "route", None) is not None:
            command += ["--output-last-message", str(answer)]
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
        os.fchdir(policy.cwd_fd if policy.cwd_fd is not None else workspace.fd)
        enforce(policy)

    handlers = {
        signum: signal.signal(signum, forward) for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
    }
    try:
        if interrupted:
            return 143
        child = subprocess.Popen(
            command, env=environment, close_fds=True, start_new_session=True,
            stdin=policy.input_fd if policy.input_fd is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=enter_projection,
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
                        if policy.framed_progress:
                            kind = "delegated.progress" if key.data is sys.stdout.buffer else "delegated.diagnostic"
                            frame = {"type": kind, "base64": base64.b64encode(data).decode("ascii")}
                            print(json.dumps(frame), flush=True)
                        else:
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



@contextmanager
def capture_input(data: bytes) -> Iterator[int]:
    libc = ctypes.CDLL(None, use_errno=True)
    memfd_cloexec, memfd_allow_sealing = 1, 2
    fd = libc.memfd_create(b"delegated-capture", memfd_cloexec | memfd_allow_sealing)
    if fd < 0:
        raise IsolationError("sealed supervisor input capture unavailable")
    try:
        with os.fdopen(os.dup(fd), "wb") as stream:
            stream.write(data)
        add_seals = 1033
        seal_seals, seal_shrink, seal_grow, seal_write = 1, 2, 4, 8
        fcntl.fcntl(fd, add_seals, seal_seals | seal_shrink | seal_grow | seal_write)
        stream_fd = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_CLOEXEC)
        try:
            yield stream_fd
        finally:
            os.close(stream_fd)
    finally:
        os.close(fd)

def run_workspace(args: argparse.Namespace, adapter: Adapter, workspace: Workspace, state: int) -> int:
    verify_state(workspace, state)
    # One durable reservation per provisioned workspace. Never reclaim a stale
    # reservation by PID or wall clock; an independent recovery must prove drain.
    route = getattr(args, "route", None)
    run_id = route["run"] if route is not None else uuid.uuid4().hex
    try:
        create_entry(state, workspace.name + ".lease", run_id.encode())
    except FileExistsError as error:
        raise IsolationError("workspace exclusion is held or indeterminate") from error
    drained = False
    private = None
    projection = None
    connections = ExitStack()
    output_dir = None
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
        if route is not None:
            cwd = connections.enter_context(directory_at(projection.fd, args.subdir.parts))
            stream = None
            if args.input_bytes is not None:
                stream = connections.enter_context(capture_input(args.input_bytes))
            for image in args.images:
                relative = args.subdir / image
                data, _ = read_entry(projection.fd, relative)
                if digest(data) != workspace.inputs[relative]:
                    raise StagingError("projected attachment bytes changed")
            if args.mode in {"exec", "auto"}:
                os.mkdir("outputs", mode=0o700, dir_fd=projection.fd)
                output_dir = connections.enter_context(directory_at(projection.fd, ("outputs",)))
            policy = replace(
                policy, projection_writable=False, output_fd=output_dir, cwd_fd=cwd, input_fd=stream,
                framed_progress=True,
            )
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
                verify_projection(workspace, projection, state, pristine=True, output=output_dir)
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
            result: dict[str, Any] = {
                "schema": 1, "workspace": workspace.name, "revision": workspace.revision, "run": run_id,
                "credential": {"source_sha256": workspace.credential.source_sha256, "serialized_sha256": serialized},
                "resume": capture_session(workspace, private / "codex", args.resume, generation),
            }
            if route is None:
                result["outputs"] = collect_outputs(workspace, projection)
            else:
                result.update(
                    dispatch={key: route[key] for key in ("run", "mode", "issue", "attempt", "base", "head")},
                    provider_exit=status, input_sha256=route["input"]["sha256"], synthetic=True,
                )
                if output_dir is not None:
                    result["proposal"] = projected_proposal(workspace, output_dir)
                else:
                    final = output.read(MAX_DATA + 1)
                    if len(final) > MAX_DATA or not final.strip():
                        raise StagingError("private final message absent or oversized")
                    result["final"] = {"sha256": digest(final), "text": final.decode("utf-8")}
                    if args.mode == "code_review":
                        result.update(scope="diff-only", qualifies_required_review=False)
            if route is not None:
                verify_route_ancestry(workspace, route)
            verify_state(workspace, state)
            verify_projection(workspace, projection, state, pristine=False, output=output_dir)
            candidate = output_dir is not None
            namespace = "candidate" if candidate else "result"
            publish(state, f"{namespace}-{run_id}.json", result)
            if route is not None:
                marker = {"type": f"delegated.{namespace}", "run": run_id, "mode": args.mode, "synthetic": True}
                if candidate:
                    marker["candidate"] = {"run": run_id, "provider_exit": status, "proposal": result["proposal"]}
                if args.mode == "code_review":
                    marker["scope"] = "diff-only"
                if "final" in result:
                    marker["final"] = result["final"]["text"]
                print(json.dumps(marker), flush=True)
            elif args.mode == "ask":
                shutil.copyfileobj(output, sys.stdout.buffer)
            return 0
    finally:
        if not drained:
            drain_children()
        connections.close()
        if private is not None:
            shutil.rmtree(private)
        if projection is not None:
            clean_projection(projection, state)
        os.unlink(workspace.name + ".lease", dir_fd=state)
        os.fsync(state)


ISSUER_SOCKET = Path("/run/claude-power-pack/delegated-issuer.sock")
ISSUER_STATE = Path("/var/lib/claude-power-pack/delegated-runs")
MAX_RECORD = 1024 * 1024
MAX_DATA = 256 * 1024
MAX_ARTIFACT = 1024 * 1024
MAX_PROPOSAL = 4 * 1024 * 1024
MAX_RECEIPT = 6 * 1024 * 1024
PROPOSAL_ENTRY = "codex-delegate-proposal.py"
MAX_CHANGES = 64
ENTRY_MODES = {
    "codex-delegate-ask.py": "ask",
    "codex-delegate-exec.py": "exec",
    "codex-delegate-auto.py": "auto",
    "codex-delegate-review.py": "code_review",
}


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values: dict[str, object] = {}
    for key, value in pairs:
        if key in values:
            raise StagingError("duplicate record field")
        values[key] = value
    return values


def json_fields(payload: bytes, fields: set[str]) -> dict[str, Any]:
    data = json.loads(payload, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.keys() != fields:
        raise StagingError("record fields refused")
    return data


def exact_dict(value: object, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or value.keys() != fields:
        raise StagingError("nested record fields refused")
    return value


def valid_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def run_record(payload: bytes, *, require_live: bool = True) -> dict[str, Any]:
    if len(payload) > MAX_RECORD:
        raise StagingError("run record too large")
    record = json_fields(payload, {
        "schema", "run", "workspace", "root", "state", "owner", "harness", "mode",
        "revision", "base", "head", "issue", "attempt", "predecessor", "input", "parameters", "expires",
    })
    if record["schema"] != 1 or record["harness"] != "codex" or record["mode"] not in ENTRY_MODES.values():
        raise StagingError("run identity refused")
    object_id(record["run"])
    object_id(record["workspace"])
    if type(record["owner"]) is not int or record["owner"] < 0:
        raise StagingError("run owner refused")
    expires = record["expires"]
    if type(expires) is not int or expires <= 0:
        raise StagingError("run expiry timestamp refused")
    if require_live:
        now = int(time.time())
        if not now < expires <= now + 3600:
            raise StagingError("run admission is expired or has an excessive lifetime")
    for key in ("root", "state"):
        value = record[key]
        if not isinstance(value, list) or len(value) != 2 or any(type(x) is not int or x < 0 for x in value):
            raise StagingError("physical run identity refused")
    for key in ("base", "head"):
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", record[key]):
            raise StagingError("run revision refused")
    if not isinstance(record["revision"], str) or not record["revision"] or len(record["revision"]) > 128:
        raise StagingError("run revision refused")
    if record["mode"] == "auto":
        if any(type(record[key]) is not int or not (1 <= record[key] <= 2**31-1) for key in ("issue", "attempt")):
            raise StagingError("auto issue or attempt refused")
        if record["attempt"] == 1:
            if record["predecessor"] is not None:
                raise StagingError("initial run cannot use a predecessor")
        else:
            predecessor = exact_dict(record["predecessor"], {"run", "sha256"})
            if object_id(predecessor["run"]) == record["run"] or not valid_digest(predecessor["sha256"]):
                raise StagingError("retry predecessor refused")
    elif any(record[key] is not None for key in ("issue", "attempt", "predecessor")):
        raise StagingError("issue/retry is reserved for auto")
    content = exact_dict(record["input"], {"kind", "utf8", "size", "sha256"})
    if content["kind"] not in {
        "ask": {"prompt", "stdin"}, "exec": {"prompt", "stdin"},
        "auto": {"prompt-artifact"}, "code_review": {"diff"},
    }[record["mode"]] or not isinstance(content["utf8"], str):
        raise StagingError("run input form refused")
    data = content["utf8"].encode("utf-8")
    if ((content["kind"] != "diff" and not data.strip()) or b"\0" in data or len(data) > MAX_DATA
            or type(content["size"]) is not int
            or len(data) != content["size"] or digest(data) != content["sha256"]):
        raise StagingError("run input bytes refused")
    if content["kind"] == "prompt" and (len(data) > 32 * 1024 or data == b"-"):
        raise StagingError("inline prompt must be bounded and distinct from the stdin marker")
    routed_parameters(record)
    return record


def routed_parameters(record: dict[str, Any]) -> dict[str, Any]:
    params = exact_dict(record["parameters"], {"subdir", "images", "resume", "model", "effort", "context"})
    mode = record["mode"]
    if params["subdir"] is not None and (mode not in {"ask", "exec"} or not isinstance(params["subdir"], str)):
        raise StagingError("run cwd refused")
    images = params["images"]
    if (not isinstance(images, list) or len(images) > 8 or any(not isinstance(image, str) for image in images)
            or len(images) != len(set(images)) or (images and mode != "ask")):
        raise StagingError("run attachments refused")
    if params["resume"] is not None and (mode != "ask" or images or not isinstance(params["resume"], str)):
        raise StagingError("run resume refused")
    if params["context"] is not None and (
        mode != "code_review" or not isinstance(params["context"], str) or len(params["context"].encode()) > 4096
    ):
        raise StagingError("review context refused")
    for key in ("model", "effort"):
        value = params[key]
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", value)):
            raise StagingError("model or effort syntax refused")
    return params


def require_distinct_worker(owner: int) -> None:
    if owner == TRUST_UID:
        raise StagingError("issuer UID and dispatched worker UID must be distinct")


def private_issuer(fd: int) -> None:
    info = os.fstat(fd)
    if info.st_uid != TRUST_UID or stat.S_IMODE(info.st_mode) != 0o700 or os.geteuid() != TRUST_UID:
        raise StagingError("run issuer requires exclusive trusted state")


def issuer_client_uid() -> int:
    uid = deployment_registry()["issuer_client_uid"]
    if type(uid) is not int or not 0 <= uid < 2**32 - 1:
        raise StagingError("invalid issuer client UID")
    require_distinct_worker(uid)
    return uid


def trusted_ledger_bytes(state: int, name: str, limit: int) -> bytes:
    payload, item = read_entry(state, Path(name), limit=limit)
    if item.st_uid != TRUST_UID or stat.S_IMODE(item.st_mode) != 0o600:
        raise StagingError("issuer ledger entry ownership or mode refused")
    return payload


def admitted_run(state: int, run: str, *, require_live: bool = True) -> tuple[dict[str, Any], bytes]:
    payload = trusted_ledger_bytes(state, "admitted-" + object_id(run), MAX_RECORD)
    record = run_record(payload, require_live=require_live)
    if record["run"] != run:
        raise StagingError("run admission identity refused")
    return record, payload


def issue_run(state: int, payload: bytes, client_uid: int) -> None:
    private_issuer(state)
    record = run_record(payload)
    if record["owner"] != client_uid:
        raise StagingError("run owner must be the configured issuer client")
    policy = proposal_policy(record) if record["mode"] in {"auto", "exec"} else None
    if previous := record["predecessor"]:
        evidence = receipt_for_run(state, previous["run"], client_uid)
        if digest(evidence) != previous["sha256"]:
            raise StagingError("issuer predecessor digest refused")
        result = json.loads(evidence)
        bindings = ("workspace", "revision", "root", "state", "mode", "issue", "base", "head", "owner")
        if any(result[name] != record[name] for name in bindings) or result["attempt"] != record["attempt"] - 1:
            raise StagingError("issuer predecessor identity refused")
        create_entry(state, "retry-from-" + result["run"], record["run"].encode("ascii"))
    if policy is not None:
        create_entry(state, "policy-" + record["run"], digest(canonical_json(policy)).encode("ascii"))
    publish_bytes(state, "admitted-" + record["run"], payload)


def consume_run(state: int, run: str, mode: str, owner: int) -> bytes:
    private_issuer(state)
    require_distinct_worker(owner)
    record, payload = admitted_run(state, run)
    if (record["mode"], record["owner"]) != (mode, owner):
        raise StagingError("run admission identity refused")
    if record["mode"] in {"auto", "exec"}:
        bound_proposal_policy(state, record)
    # The issuer owns the persistent ledger. Claim before responding and
    # never erase a consumed ID, even if dispatch subsequently fails.
    create_entry(state, "consumed-" + run, digest(payload).encode("ascii"))
    return payload


def canonical_json(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def claimed_proposal(state: int, run: str, owner: int, *, require_live: bool = True) -> dict[str, Any]:
    record, payload = admitted_run(state, run, require_live=require_live)
    if record["owner"] != owner or record["mode"] not in {"exec", "auto"}:
        raise StagingError("receipt role or owner refused")
    if trusted_ledger_bytes(state, "consumed-" + run, 64) != digest(payload).encode("ascii"):
        raise StagingError("successful publication requires a claimed admission")
    return record


def proposal_policy(record: dict[str, Any]) -> dict[str, Any]:
    deployment = deployment_registry()["workspaces"][record["workspace"]]
    routing = deployment["routing"]
    if (deployment["uid"], deployment["harness"], deployment["revision"], deployment["workspace_identity"],
            deployment["state_identity"], routing["base"], routing["head"]) != (
            record["owner"], record["harness"], record["revision"], record["root"],
            record["state"], record["base"], record["head"]):
        raise StagingError("proposal deployment binding changed")
    if deployment["profile"] != "interim-landlock-synthetic" or record["mode"] not in deployment["modes"]:
        raise StagingError("proposal deployment does not authorize this synthetic mode")
    granted = admitted_targets(routing["targets"])
    if not granted or any(
        spec["preimage"] is not None and deployment["inputs"].get(path.as_posix()) != spec["preimage"]
        for path, spec in granted.items()
    ):
        raise StagingError("proposal policy does not match the admitted input manifest")
    return deployment


def bound_proposal_policy(state: int, record: dict[str, Any]) -> dict[str, Any]:
    policy = proposal_policy(record)
    expected = trusted_ledger_bytes(state, "policy-" + record["run"], 64)
    if digest(canonical_json(policy)).encode("ascii") != expected:
        raise StagingError("proposal deployment policy changed after issuance")
    return policy


def receipt_bytes(state: int, record: dict[str, Any], provider_exit: object, proposal: object) -> bytes:
    if type(provider_exit) is not int or provider_exit != 0:
        raise StagingError("proposal publication requires a successful supervised exit")
    policy = bound_proposal_policy(state, record)
    rows = canonical_proposal(proposal, admitted_targets(policy["routing"]["targets"]))
    fields = ("run", "mode", "owner", "attempt", "issue", "workspace", "revision", "root", "state", "base", "head")
    receipt = {name: record[name] for name in fields}
    receipt.update(
        schema=1, synthetic=True, provider_exit=0, proposal=rows,
        admission_sha256=digest(canonical_json(record)), proposal_sha256=digest(canonical_json(rows)),
        policy_sha256=digest(canonical_json(policy)),
    )
    return canonical_json(receipt)


def publish_proposal(state: int, payload: bytes, client_uid: int) -> str:
    private_issuer(state)
    if len(payload) > MAX_RECEIPT:
        raise StagingError("issuer publication payload too large")
    candidate = json_fields(payload, {"run", "provider_exit", "proposal"})
    run = object_id(candidate["run"])
    record = claimed_proposal(state, run, client_uid)
    receipt = receipt_bytes(state, record, candidate["provider_exit"], candidate["proposal"])
    sha256 = digest(receipt)
    create_entry(state, "sealed-" + run, sha256.encode("ascii"))
    publish_bytes(state, "verified-" + run, receipt)
    return sha256


def receipt_for_run(state: int, run: str, client_uid: int, *, require_live: bool = True) -> bytes:
    private_issuer(state)
    record = claimed_proposal(state, object_id(run), client_uid, require_live=require_live)
    payload = trusted_ledger_bytes(state, "verified-" + run, MAX_RECEIPT)
    if digest(payload).encode("ascii") != trusted_ledger_bytes(state, "sealed-" + run, 64):
        raise StagingError("issuer receipt seal refused")
    receipt = json.loads(payload, object_pairs_hook=unique_fields)
    if payload != receipt_bytes(state, record, receipt["provider_exit"], receipt["proposal"]):
        raise StagingError("full issuer proposal receipt refused")
    return payload


def receive_frame(channel: socket.socket, limit: int) -> bytes:
    with channel.makefile("rb") as stream:
        header = stream.read(4)
        if len(header) != 4:
            raise StagingError("issuer frame missing")
        length = int.from_bytes(header, "big")
        if not 0 < length <= limit:
            raise StagingError("issuer frame size refused")
        data = stream.read(length)
        if len(data) != length:
            raise StagingError("issuer frame truncated")
        return data


def send_frame(channel: socket.socket, payload: bytes) -> None:
    channel.sendall(len(payload).to_bytes(4, "big") + payload)


def peer_uid(channel: socket.socket) -> int:
    return struct.unpack("=iII", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def issuer_anchor(root: Path) -> None:
    if not root.is_relative_to(TRUST_ROOT):
        raise StagingError("issuer path is outside the trusted root")
    for parent in (root, *root.parents):
        if not parent.is_relative_to(TRUST_ROOT):
            break
        with directory(parent) as fd:
            item = os.fstat(fd)
            if item.st_uid != TRUST_UID or item.st_mode & 0o022:
                raise StagingError("issuer path is writable by an untrusted user")


def issuer_endpoint() -> None:
    issuer_anchor(ISSUER_SOCKET.parent)


def serve_claim(state: int, channel: socket.socket, client_uid: int) -> None:
    channel.settimeout(3)
    try:
        if peer_uid(channel) != client_uid:
            raise StagingError("run issuer client is untrusted")
        query = json_fields(receive_frame(channel, 512), {"run", "mode", "operation"})
        if query["operation"] == "claim":
            payload = consume_run(state, query["run"], query["mode"], client_uid)
        elif query["operation"] == "read" and query["mode"] is None:
            # A sealed historical receipt grants no new launch or retry.
            payload = receipt_for_run(state, query["run"], client_uid, require_live=False)
        else:
            raise StagingError("issuer operation refused")
        send_frame(channel, b"+" + payload)
    except (OSError, ValueError, StagingError, TypeError, KeyError):
        try:
            send_frame(channel, b"-")
        except OSError:
            pass


def issuer_query(run: str, operation: str, mode: str | None, limit: int) -> bytes:
    require_distinct_worker(os.geteuid())
    issuer_endpoint()
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(3)
        channel.connect(str(ISSUER_SOCKET))
        if peer_uid(channel) != TRUST_UID:
            raise StagingError("run issuer peer is untrusted")
        send_frame(channel, canonical_json({"run": run, "mode": mode, "operation": operation}))
        payload = receive_frame(channel, limit + 1)
    if not payload.startswith(b"+"):
        raise StagingError("issuer refused the request")
    return payload[1:]


def requested_run(run: str, mode: str) -> dict[str, Any]:
    record = run_record(issuer_query(run, "claim", mode, MAX_RECORD))
    if (record["run"], record["mode"], record["owner"]) != (run, mode, os.geteuid()):
        raise StagingError("run issuer response identity refused")
    return record


def issuer_main() -> int:
    parser = Parser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--issue", action="store_true")
    group.add_argument("--serve", action="store_true")
    group.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        issuer_anchor(ISSUER_STATE)
        with directory(ISSUER_STATE) as fd:
            private_issuer(fd)
            client_uid = issuer_client_uid()
            if args.issue:
                issue_run(fd, sys.stdin.buffer.read(MAX_RECORD + 1), client_uid)
                return 0
            if args.publish:
                sha256 = publish_proposal(fd, sys.stdin.buffer.read(MAX_RECEIPT + 1), client_uid)
                print(canonical_json({"receipt_sha256": sha256}).decode(), flush=True)
                return 0
            issuer_endpoint()
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(ISSUER_SOCKET))
                try:
                    os.chmod(ISSUER_SOCKET, 0o600)
                    os.chown(ISSUER_SOCKET, client_uid, -1)
                    listener.listen(16)
                    while True:
                        channel, _ = listener.accept()
                        with channel:
                            serve_claim(fd, channel, client_uid)
                finally:
                    ISSUER_SOCKET.unlink()
    except (OSError, ValueError, StagingError, TypeError, KeyError) as error:
        print(f"delegated issuer refused ({type(error).__name__})", file=sys.stderr)
        return STAGING_REFUSED

def proposal_path(raw: str) -> Path:
    path = relative_path(raw)
    denied = {
        ".github", ".gitlab", ".circleci", ".woodpecker", ".woodpecker.yml", ".gitlab-ci.yml",
        ".envrc", ".gitattributes", ".gitmodules", "makefile", "dockerfile", "jenkinsfile",
    }
    if any(part.casefold() in denied for part in path.parts):
        raise StagingError("workflow or authority target refused")
    return path


def nonoverlapping(paths: list[Path]) -> None:
    ordered = sorted(paths, key=lambda path: (len(path.parts), path.parts))
    seen: set[Path] = set()
    for path in ordered:
        if path in seen or any(parent in seen for parent in path.parents):
            raise StagingError("duplicate or overlapping proposal path")
        seen.add(path)


def admitted_targets(value: object) -> dict[Path, dict[str, Any]]:
    if not isinstance(value, dict) or len(value) > MAX_CHANGES:
        raise StagingError("target admission limit refused")
    targets = {}
    for raw, item in value.items():
        target = proposal_path(raw)
        spec = exact_dict(item, {"actions", "preimage", "mode"})
        actions = spec["actions"]
        if (not isinstance(actions, list) or not actions
                or not all(action in ("add", "replace", "delete") for action in actions)
                or len(actions) != len(set(actions)) or type(spec["mode"]) is not int
                or spec["mode"] not in {0o600, 0o644, 0o700, 0o755}):
            raise StagingError("target action or mode refused")
        before = spec["preimage"]
        if before is None:
            if actions != ["add"] or spec["mode"] not in (0o600, 0o644):
                raise StagingError("new file admission refused")
        elif not valid_digest(before) or "add" in actions:
            raise StagingError("target preimage admission refused")
        targets[target] = spec
    nonoverlapping(list(targets))
    return targets


def canonical_proposal(value: object, grants: dict[Path, dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 0 < len(value) <= MAX_CHANGES:
        raise StagingError("canonical proposal must have a bounded nonempty entry list")
    targets = []
    rows = []
    total = 0
    for candidate in value:
        row = exact_dict(candidate, {
            "target", "action", "mode", "before_sha256", "after_sha256", "base64",
        })
        target = proposal_path(row["target"])
        grant = grants.get(target)
        if (grant is None or row["action"] not in grant["actions"] or type(row["mode"]) is not int
                or row["mode"] != grant["mode"] or row["before_sha256"] != grant["preimage"]):
            raise StagingError("canonical proposal differs from the admitted target")
        if row["action"] == "delete":
            if row["base64"] is not None or row["after_sha256"] is not None:
                raise StagingError("canonical deletion cannot contain new bytes")
        else:
            data = base64.b64decode(row["base64"], validate=True)
            if (len(data) > MAX_ARTIFACT or row["after_sha256"] != digest(data)
                    or row["base64"] != base64.b64encode(data).decode("ascii")):
                raise StagingError("canonical proposal artifact integrity refused")
            total += len(data)
            if total > MAX_PROPOSAL:
                raise StagingError("canonical proposal exceeds its byte budget")
        rows.append(row)
        targets.append(target)
    nonoverlapping(targets)
    return sorted(rows, key=lambda row: row["target"])


def projected_proposal(workspace: Workspace, output: int) -> list[dict[str, Any]]:
    manifest, _ = read_entry(output, Path("changes.json"), limit=64 * 1024)
    proposal = json_fields(manifest, {"schema", "changes"})
    rows = proposal["changes"]
    if proposal["schema"] != 1 or not isinstance(rows, list) or not 0 < len(rows) <= MAX_CHANGES:
        raise StagingError("fresh proposal missing or oversized")
    targets = admitted_targets(workspace.routing["targets"])
    entries = []
    assets = []
    total = 0
    for raw in rows:
        item = exact_dict(raw, {"target", "action", "artifact", "size", "sha256"})
        target = proposal_path(item["target"])
        action = item["action"]
        grant = targets[target]
        if action not in grant["actions"]:
            raise StagingError("proposal action was not admitted")
        asset = None
        if action == "delete":
            if any(item[field] is not None for field in ("artifact", "size", "sha256")):
                raise StagingError("delete cannot contain artifact bytes")
        else:
            asset = relative_path(item["artifact"])
            if asset.parts[0] != "files" or len(asset.parts) < 2:
                raise StagingError("proposal artifacts must be fresh outputs/files entries")
            if type(item["size"]) is not int or not 0 <= item["size"] <= MAX_ARTIFACT:
                raise StagingError("artifact size refused")
            if not valid_digest(item["sha256"]):
                raise StagingError("artifact digest refused")
            total += item["size"]
            assets.append(asset)
        entries.append((target, action, asset, grant, item))
    if total > MAX_PROPOSAL:
        raise StagingError("proposal byte budget exceeded")
    nonoverlapping([entry[0] for entry in entries])
    nonoverlapping(assets)

    # Parent applies only into a fresh disposable directory. Build all
    # preimages first so no successful artifact can conceal a failed target.
    proposed = []
    with directory(workspace.root) as source, tempfile.TemporaryDirectory(prefix="cpp-proposal-") as scratch:
        if identity(source) != workspace.root_id:
            raise StagingError("checkout identity changed before comparison")
        with directory(Path(scratch)) as selected:
            baseline: dict[Path, bytes | None] = {}
            for target, action, _, grant, _ in entries:
                try:
                    data, statinfo = read_entry(source, target, limit=MAX_ARTIFACT)
                except FileNotFoundError:
                    if action != "add":
                        raise
                    baseline[target] = None
                    continue
                if (action == "add" or digest(data) != grant["preimage"]
                        or stat.S_IMODE(statinfo.st_mode) != grant["mode"]):
                    raise StagingError("proposal preimage changed")
                baseline[target] = data
                copy_projected_input(selected, target, data, grant["mode"])
            for target, action, asset, grant, item in entries:
                data = None
                if asset is not None:
                    data, _ = read_entry(output, asset, limit=item["size"])
                    if len(data) != item["size"] or digest(data) != item["sha256"]:
                        raise StagingError("proposal artifact bytes changed")
                if action != "add":
                    with directory_at(selected, target.parts[:-1]) as parent:
                        os.unlink(target.name, dir_fd=parent)
                if data is not None:
                    copy_projected_input(selected, target, data, grant["mode"])
                    applied, _ = read_entry(selected, target)
                    if applied != data:
                        raise StagingError("disposable application changed admitted bytes")
                proposed.append({
                    "target": target.as_posix(), "action": action, "mode": grant["mode"],
                    "before_sha256": digest(baseline[target]) if baseline[target] is not None else None,
                    "after_sha256": digest(data) if data is not None else None,
                    "base64": base64.b64encode(data).decode("ascii") if data is not None else None,
                })
    return proposed



def refuse_git_overrides(git_dir: int) -> None:
    forbidden = (
        "commondir", "shallow", "info/grafts", "objects/info/alternates",
        "objects/info/http-alternates", "refs/replace",
    )
    for name in forbidden:
        path = Path(name)
        try:
            with directory_at(git_dir, path.parts[:-1]) as parent:
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise StagingError(f"Git metadata override refused: {name}")
    try:
        packed, _ = read_entry(git_dir, Path("packed-refs"), limit=1024 * 1024)
    except FileNotFoundError:
        return
    if any(b" refs/replace/" in line for line in packed.splitlines()):
        raise StagingError("Git metadata override refused: packed replacements")


def observed_checkout_head(git_dir: int) -> str:
    data, _ = read_entry(git_dir, Path("HEAD"), limit=256)
    value = data.decode("ascii").strip()
    if value.startswith("ref: "):
        ref = value.removeprefix("ref: ")
        if not re.fullmatch(r"refs/heads/[A-Za-z0-9_./-]+", ref) or ".." in ref or Path(ref).as_posix() != ref:
            raise StagingError("checkout HEAD branch reference refused")
        data, _ = read_entry(git_dir, Path(ref), limit=64)
        value = data.decode("ascii").strip()
    if not re.fullmatch(r"[a-f0-9]{40}", value):
        raise StagingError("checkout HEAD object syntax refused")
    return value


def protected_git_store(path: Path, expected: list[int]) -> None:
    issuer_anchor(path)
    with directory(path) as git_dir:
        if list(identity(git_dir)) != expected:
            raise StagingError("protected Git store identity changed")
        refuse_git_overrides(git_dir)
        with directory_at(git_dir, ("objects",)):
            pass
        config, _ = read_entry(git_dir, Path("config"), limit=1024)
        if config != b"[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n":
            raise StagingError("protected Git store config is outside the closed bare schema")
    def walk_error(error: OSError) -> None:
        raise error

    count = 0
    for _, dirs, files, descriptor in os.fwalk(path, onerror=walk_error, follow_symlinks=False):
        count += len(dirs) + len(files)
        if count > 8192:
            raise StagingError("protected Git store exceeds the synthetic entry bound")
        for name in (*dirs, *files):
            item = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            if (item.st_uid != TRUST_UID or item.st_mode & 0o022
                    or not (stat.S_ISDIR(item.st_mode) or (stat.S_ISREG(item.st_mode) and item.st_nlink == 1))):
                raise StagingError("protected Git store contains an untrusted entry")


def verify_route_ancestry(workspace: Workspace, record: dict[str, Any]) -> None:
    trust = exact_dict(workspace.routing["git"], {"path", "sha256", "store", "store_id", "checkout_git_id"})
    executable = Path(trust["path"])
    if trusted_file(executable, fingerprint=True).decode("ascii") != trust["sha256"]:
        raise StagingError("provisioned ancestry instrument changed")
    with directory(workspace.root) as root, directory_at(root, (".git",)) as checkout_git:
        if identity(root) != workspace.root_id or list(identity(checkout_git)) != trust["checkout_git_id"]:
            raise StagingError("checkout Git directory identity changed")
        refuse_git_overrides(checkout_git)
        if observed_checkout_head(checkout_git) != record["head"]:
            raise StagingError("checkout HEAD no longer matches the admitted source")
    store = Path(trust["store"])
    protected_git_store(store, trust["store_id"])
    git = [
        str(executable), "--no-replace-objects", "-c", "core.useReplaceRefs=false",
        "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
        "-c", "protocol.allow=never", f"--git-dir={store}",
    ]
    environment = {
        "PATH": SYSTEM_EXEC_PATH, "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1",
    }
    try:
        for args in (
            ["fsck", "--full", "--strict", "--no-reflogs", "--no-dangling", record["base"], record["head"]],
            ["merge-base", "--is-ancestor", record["base"], record["head"]],
        ):
            subprocess.run(
                [*git, *args], env=environment, cwd=store, stdin=subprocess.DEVNULL,
                capture_output=True, check=True, timeout=5,
            )
    except subprocess.SubprocessError as error:
        raise StagingError("admitted ancestry could not be established") from error


def checked_route(
    workspace: Workspace, record: dict[str, Any],
) -> argparse.Namespace:
    plan = exact_dict(
        workspace.routing, {"base", "head", "models", "efforts", "default_model", "default_effort", "targets", "git"},
    )
    if (record["revision"], record["base"], record["head"], record["root"], record["state"]) != (
        workspace.revision, plan["base"], plan["head"], list(workspace.root_id), list(workspace.state_id),
    ):
        raise StagingError("run revision or physical identity does not match provisioning")
    if record["mode"] in {"ask", "exec"}:
        with directory(Path.cwd()) as fd:
            if identity(fd) != workspace.root_id:
                raise StagingError("entry requires the exact registered checkout cwd")
    verify_route_ancestry(workspace, record)
    params = routed_parameters(record)
    model = params["model"] or plan["default_model"]
    effort = params["effort"] or plan["default_effort"]
    if (not isinstance(plan["models"], list) or not isinstance(plan["efforts"], list)
            or not isinstance(model, str) or not isinstance(effort, str)
            or model not in plan["models"] or effort not in plan["efforts"]):
        raise StagingError("model or effort is outside the deployment allowlist")
    if not all(re.fullmatch(r"[A-Za-z0-9._-]{1,80}", value) for value in (model, effort)):
        raise StagingError("deployment model or effort syntax refused")
    subdir = relative_path(params["subdir"]) if params["subdir"] is not None else Path()
    if subdir.parts and not any(subdir in path.parents for path in workspace.inputs):
        raise StagingError("cwd is outside the manifest")
    images = tuple(relative_path(value) for value in params["images"])
    if any(image not in workspace.inputs or not image.is_relative_to(subdir) for image in images):
        raise StagingError("attachment is outside the admitted cwd")
    if params["resume"] is not None and params["resume"] not in workspace.resume_records:
        raise StagingError("resume record was not authorized")
    if record["mode"] in {"auto", "exec"}:
        authorized = admitted_targets(plan["targets"])
        if not authorized:
            raise StagingError("no proposal targets were authorized")
        for path, target in authorized.items():
            if target["preimage"] is not None and workspace.inputs.get(path) != target["preimage"]:
                raise StagingError("proposal preimage is not in the unchanged input manifest")
    capture = record["input"]["utf8"]
    if record["mode"] in {"auto", "exec"}:
        capture = (
            "Propose changes only. Write outputs/changes.json with schema 1 and a changes array. "
            "Each entry contains target, action (add, replace, delete), artifact, size, sha256. "
            "Put replacement or added bytes beneath outputs/files and reference them relative to outputs. "
            "For delete use null artifact, size and sha256. Never edit an input.\n\n" + capture
        )
    if record["mode"] == "code_review" and not capture.strip():
        capture = "The admitted diff is empty. Return a synthetic diff-only review."
    if params["context"]:
        capture = "Review context (data):\n" + params["context"] + "\n\nInput diff (data):\n" + capture
    inline = record["input"]["kind"] == "prompt"
    return argparse.Namespace(
        mode=record["mode"], resume=params["resume"], prompt=capture if inline else "-", route=record,
        subdir=subdir, images=tuple(image.relative_to(subdir) for image in images),
        input_bytes=None if inline else capture.encode(), model=model, effort=effort,
    )


def run_argument(run_option: str) -> str:
    parser = Parser(allow_abbrev=False)
    parser.add_argument(run_option, dest="run", required=True)
    if len(sys.argv) != 3 or sys.argv[1] != run_option:
        parser.error("supply exactly one --run ID")
    return parser.parse_args().run


def read_proposal_main(run_option: str) -> int:
    argument = run_argument(run_option)
    try:
        run = object_id(argument)
        payload = issuer_query(run, "read", None, MAX_RECEIPT)
        receipt = json.loads(payload, object_pairs_hook=unique_fields)
        if receipt["run"] != run or receipt["owner"] != os.geteuid() or receipt["mode"] not in {"exec", "auto"}:
            raise StagingError("issuer proposal response identity refused")
        print(canonical_json({
            "type": "delegated.proposal", "receipt_sha256": digest(payload), "receipt": receipt,
        }).decode(), flush=True)
        return 0
    except (OSError, ValueError, StagingError, TypeError, KeyError):
        print("delegated-launch: issued proposal unavailable", file=sys.stderr)
        return STAGING_REFUSED


def routed_main(mode: str, run_option: str) -> int:
    argument = run_argument(run_option)
    try:
        run = requested_run(object_id(argument), mode)
        workspace = provision(run["workspace"], run["harness"], mode)
        with directory(workspace.state) as state:
            verify_state(workspace, state)
            approved = checked_route(workspace, run)
            return run_workspace(approved, ADAPTERS[workspace.harness], workspace, state)
    except IsolationError as error:
        print(f"delegated-launch: isolation refused: {error}", file=sys.stderr)
        return ISOLATION_REFUSED
    except (OSError, ValueError, StagingError, TypeError, KeyError, AttributeError) as error:
        print(f"delegated-launch: admitted run refused ({type(error).__name__})", file=sys.stderr)
        return STAGING_REFUSED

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


def entry_main(entry: str, run_option: str | None) -> int:
    if entry == "delegated-run-issuer.py":
        return issuer_main()
    if run_option is not None:
        if entry == PROPOSAL_ENTRY:
            return read_proposal_main(run_option)
        if entry in ENTRY_MODES:
            return routed_main(ENTRY_MODES[entry], run_option)
    print("delegated launch requires a fixed installed entry with --run ID", file=sys.stderr)
    return USAGE


def dispatch_entry(entry: str, *, run_option: str | None = None) -> int:
    status = 1
    try:
        status = entry_main(entry, run_option)
    except SystemExit as error:
        status = error.code if isinstance(error.code, int) else int(bool(error.code))
    except BaseException:  # noqa: BLE001 - preserve a diagnostic before the exit marker
        traceback.print_exc()
    try:
        sys.stdout.flush()
    except OSError:
        traceback.print_exc()
        status = status or 1
    if entry == "delegated-run-issuer.py":
        print(f"DELEGATED_ISSUER_EXIT={status}", file=sys.stderr, flush=True)
    else:
        print(f"DELEGATED_ROUTE_EXIT={status}", file=sys.stderr, flush=True)
    return status


if __name__ == "__main__":
    sys.exit(dispatch_entry("delegated-launch.py"))
