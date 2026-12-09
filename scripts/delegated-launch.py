#!/usr/bin/env -S python3 -I
"""Stage a provider's private state and start it under a required isolation primitive."""

from __future__ import annotations

import argparse
import ctypes
import os
import platform
import shutil
import signal
import stat
import struct
import subprocess
import sys
import sysconfig
from collections.abc import Callable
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
    stage_state: Callable[[Path, Path], tuple[Path, list[str]]]
    make_command: Callable[[argparse.Namespace, Path, Path, list[str]], list[str]]
    readonly_modes: frozenset[str]
    network_requirements: str


# Shipped deployment setting. Command arguments and the parent environment
# cannot choose a primitive or disable it.
DEPLOYMENT_PRIMITIVE = "landlock"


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
    try:
        for paths, rights in ((policy.read, READ_EXECUTE), (policy.write, READ_EXECUTE | WRITE)):
            for path in paths:
                descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
                try:
                    mode = os.fstat(descriptor).st_mode
                    allowed = rights if stat.S_ISDIR(mode) else rights & FILE_RIGHTS
                    rule = struct.pack("=Qi", allowed, descriptor)
                    checked("add path rule", libc.syscall(add, ruleset, 1, rule, 0))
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


def stage_codex(source: Path, workspace: Path) -> tuple[Path, list[str]]:
    helper = Path(__file__).resolve().with_name("codex-child-env.sh")
    # Use the same private-home and serializer as the managed auto/review runners.
    command = '''
source "$1" || exit 1
home=$(codex_private_home codex-auto-home.XXXXXX "$2" "$3" "$4") || exit 1
if ! codex_check_config "$2" "$3" "$home/codex"; then
    rm -rf -- "$home"
    exit 1
fi
printf '%s\\0' "$home" "${CODEX_CHILD_CONFIG[@]}"
'''
    result = subprocess.run(
        ["bash", "-c", command, "delegated-stage", str(helper), str(source), str(workspace),
         str(os.getpid())],
        cwd=workspace,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise StagingError("private provider state could not be staged")
    home, *config, _ = result.stdout.decode().split("\0")
    return Path(home), config


def covered(path: Path, parents: tuple[Path, ...]) -> bool:
    return any(path.is_relative_to(parent) for parent in parents)


def prepare_policy(
    adapter: Adapter, source: Path, private: Path, workspace: Path, executable: Path, mode: str,
) -> Policy:
    sessions = source / adapter.session_directory
    if sessions.resolve(strict=True) != sessions or not sessions.is_dir():
        raise StagingError("provider sessions must be a dedicated directory")
    system_paths = tuple(Path(path).resolve() for path in SYSTEM_READ_PATHS if Path(path).exists())
    # A staged interpreter may live outside the system prefixes.
    python_library = Path(sysconfig.get_path("stdlib")).resolve(strict=True)
    python_shared = Path(str(sysconfig.get_config_var("LIBDIR")))
    python_shared /= str(sysconfig.get_config_var("INSTSONAME"))
    read = system_paths + (executable, Path(sys.executable).resolve(strict=True), python_library)
    if python_shared.is_file():
        read += (python_shared.resolve(strict=True),)
    write = (private, sessions, Path("/dev/null"))
    if mode in adapter.readonly_modes:
        read += (workspace,)
    else:
        write += (workspace,)

    forbidden = (
        source, Path.home().resolve(), Path("/proc"), Path("/run/kyle"), Path("/run/secrets"),
        source / adapter.credential, (source / adapter.credential).resolve(strict=True),
    )
    grants = read + write
    if any(covered(path, grants) for path in forbidden) or any(
        covered(path, (source, Path("/proc"), Path("/run/kyle"), Path("/run/secrets"))) and path != sessions
        for path in grants
    ):
        raise StagingError("path policy would expose parent state")
    return Policy(tuple(dict.fromkeys(read)), tuple(dict.fromkeys(write)))


def codex_command(
    args: argparse.Namespace, executable: Path, answer: Path, config: list[str],
) -> list[str]:
    # The outer policy applies to Codex itself and its subprocesses.
    sandbox = "read-only" if args.mode in {"ask", "code_review"} else "danger-full-access"
    command = [str(executable), "exec", "--sandbox", sandbox,
               *config, "-c", 'cli_auth_credentials_store="file"']
    if args.mode == "ask":
        command += ["--color", "never", "--skip-git-repo-check", "--output-last-message", str(answer)]
        if args.resume:
            command += ["resume", "--last"]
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


def run_provider(
    command: list[str], environment: dict[str, str], workspace: Path, policy: Policy,
) -> int:
    # Popen's close_fds closes everything except 0-2 before the provider exec.
    # Landlock does not revoke access through an already-open descriptor.
    with subprocess.Popen(
        command, env=environment, cwd=workspace, close_fds=True, start_new_session=True,
        preexec_fn=lambda: enforce(policy),
    ) as child:
        def forward(signum: int, _frame: object) -> None:
            try:
                os.killpg(child.pid, signum)
            except ProcessLookupError:
                pass

        handlers = {
            signum: signal.signal(signum, forward) for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        }
        try:
            status = child.wait()
        finally:
            for signum, handler in handlers.items():
                signal.signal(signum, handler)
    return status if status >= 0 else 128 - status


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(USAGE, f"delegated-launch: {message}\n")


def main() -> int:
    network = ", ".join(f"{name}: {adapter.network_requirements}" for name, adapter in ADAPTERS.items())
    parser = Parser(allow_abbrev=False, epilog=f"Provider network requirements ({network}).")
    parser.add_argument("--harness", choices=ADAPTERS, required=True)
    parser.add_argument("--mode", choices=("ask", "exec", "auto", "code_review"), required=True)
    parser.add_argument("--worktree", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("prompt")
    args = parser.parse_args()
    if args.resume and args.mode != "ask":
        parser.error("--resume requires ask mode")
    adapter = ADAPTERS[args.harness]
    path = shutil.which(adapter.executable)
    if path is None:
        print(f"delegated-launch: provider executable unavailable ({adapter.executable})", file=sys.stderr)
        return 127
    private = None
    try:
        executable = Path(path).resolve(strict=True)
        source = Path(os.environ.get(adapter.home_env) or Path.home() / adapter.default_home).resolve(strict=True)
        workspace = args.worktree.resolve(strict=True)
        private, config = adapter.stage_state(source, workspace)
        policy = prepare_policy(adapter, source, private, workspace, executable, args.mode)
        scratch = private / "tmp"
        scratch.mkdir(mode=0o700)
        environment = {
            "PATH": SYSTEM_EXEC_PATH, "HOME": str(private), adapter.home_env: str(private / "codex"),
            "TMPDIR": str(scratch), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "false", "GIT_SSH_COMMAND": "false", "GH_PROMPT_DISABLED": "1",
        }
        answer = private / "answer"
        # Keep a preopened handle. A child can replace its output pathname,
        # which must never cause the unconfined parent to follow a symlink.
        with answer.open("x+b") as output:
            try:
                command = adapter.make_command(args, executable, answer, config)
                status = run_provider(command, environment, workspace, policy)
            except FileNotFoundError:
                return 127
            except OSError:
                return 126
            if args.mode == "ask" and status == 0:
                shutil.copyfileobj(output, sys.stdout.buffer)
            return status
    except (OSError, StagingError) as error:
        print(f"delegated-launch: staging refused: {error}", file=sys.stderr)
        return STAGING_REFUSED
    finally:
        if private is not None:
            shutil.rmtree(private)


if __name__ == "__main__":
    sys.exit(main())
