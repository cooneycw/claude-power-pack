"""An integrity baseline for a tree that several tests share READ-ONLY (#2039).

Sharing one source tree across tests that never mutate it saves a full clone
per test, but a test that does write to it would silently change every later
test's input. ``chmod`` cannot prevent that (CI runs as uid 0), so the tree is
VERIFIED instead: after each consumer, every path's membership, file type,
mode, symlink target and regular-file content must match the baseline taken
before the first consumer ran. A drift fails that consumer with the paths.
"""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path


def _entry(path: Path) -> tuple:
    info = os.lstat(path)
    mode = stat.S_IMODE(info.st_mode)
    if stat.S_ISLNK(info.st_mode):
        return ("symlink", mode, os.readlink(path))
    if stat.S_ISDIR(info.st_mode):
        return ("dir", mode, None)
    if stat.S_ISREG(info.st_mode):
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        return ("file", mode, digest.hexdigest())
    return ("other", mode, stat.S_IFMT(info.st_mode))


def baseline(root: Path) -> dict[str, tuple]:
    """Every path under ``root`` (not following symlinks) with its type, mode and identity."""
    table: dict[str, tuple] = {}
    for current, dirs, files in os.walk(root, followlinks=False):
        for name in (*dirs, *files):
            path = Path(current, name)
            table[path.relative_to(root).as_posix()] = _entry(path)
    return table


_FIELDS = ("type", "mode", "content")


def drift(root: Path, expected: dict[str, tuple]) -> list[str]:
    """Path-specific differences between ``root`` now and ``expected``; empty means intact."""
    actual = baseline(root)
    problems = [f"{path}: added" for path in sorted(actual.keys() - expected.keys())]
    problems += [f"{path}: removed" for path in sorted(expected.keys() - actual.keys())]
    for path in sorted(actual.keys() & expected.keys()):
        old, new = expected[path], actual[path]
        if old[0] != new[0]:
            problems.append(f"{path}: type {old[0]} -> {new[0]}")
            continue
        if old[1] != new[1]:
            problems.append(f"{path}: mode {old[1]:o} -> {new[1]:o}")
        if old[2] != new[2]:
            what = "symlink target" if new[0] == "symlink" else "content"
            problems.append(f"{path}: {what} changed")
    return problems
