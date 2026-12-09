#!/usr/bin/python3 -I
"""Bootstrap the synthetic run issuer from its protected deployment."""
import os
import stat
import sys
from pathlib import Path
from runpy import run_path

ENTRY = "delegated-run-issuer.py"
DEPLOYMENT = Path("/usr/libexec/claude-power-pack")
REGISTRY = Path("/etc/claude-power-pack/delegated-launch.json")
LEDGER = Path("/var/lib/claude-power-pack/delegated-runs")
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


def protected_directory(path: Path, root: Path, uid: int) -> int:
    parts = path.relative_to(root).parts
    if ".." in parts:
        raise ValueError("noncanonical issuer path")
    descriptor = os.open(root, DIRECTORY_FLAGS)
    try:
        for index in range(len(parts) + 1):
            item = os.fstat(descriptor)
            if item.st_uid != uid or item.st_mode & 0o022:
                raise PermissionError("issuer directory has an untrusted owner or mode")
            if index == len(parts):
                return os.dup(descriptor)
            child = os.open(parts[index], DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    finally:
        os.close(descriptor)
    raise AssertionError("issuer directory traversal did not reach its target")


def protected_file(path: Path, root: Path, uid: int) -> bytes:
    parent = protected_directory(path.parent, root, uid)
    try:
        with os.fdopen(os.open(path.name, FILE_FLAGS, dir_fd=parent), "rb") as stream:
            item = os.fstat(stream.fileno())
            if (item.st_uid != uid or item.st_mode & 0o022 or not stat.S_ISREG(item.st_mode)
                    or item.st_nlink != 1 or item.st_size > 2 * 1024 * 1024):
                raise PermissionError("issuer file has an untrusted identity or mode")
            return stream.read()
    finally:
        os.close(parent)


def protected_source(
    entry: Path, deployment: Path, registry: Path, ledger: Path, root: Path, uid: int,
) -> Path:
    if entry != deployment / ENTRY:
        raise PermissionError("issuer must run at its protected deployment path")
    protected_file(entry, root, uid)
    protected_file(registry, root, uid)
    descriptor = protected_directory(ledger, root, uid)
    try:
        if stat.S_IMODE(os.fstat(descriptor).st_mode) != 0o700:
            raise PermissionError("issuer ledger is not private")
    finally:
        os.close(descriptor)
    dependency = deployment / "delegated-launch.py"
    protected_file(dependency, root, uid)
    return dependency


def main() -> int:
    try:
        if os.geteuid() != 0:
            raise PermissionError("issuer requires the deployment owner")
        dependency = protected_source(Path(__file__), DEPLOYMENT, REGISTRY, LEDGER, Path("/"), 0)
    except (OSError, ValueError) as error:
        print(f"delegated issuer bootstrap refused: {error}", file=sys.stderr)
        print("DELEGATED_ISSUER_EXIT=78", file=sys.stderr, flush=True)
        return 78
    launcher = run_path(str(dependency))
    return launcher["dispatch_entry"](ENTRY)


if __name__ == "__main__":
    raise SystemExit(main())
