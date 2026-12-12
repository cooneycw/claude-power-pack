"""An integrity baseline for a tree that several tests share READ-ONLY (#2039).

Sharing one source tree across tests that never mutate it saves a full clone
per test, but a test that does write to it would silently change every later
test's input. ``chmod`` cannot prevent that (CI runs as uid 0), so the tree is
VERIFIED instead: after each consumer, every path's membership, file type,
mode, symlink target and regular-file content, the root's own entry included,
must match the baseline taken before the first consumer ran.

The first mismatch POISONS the tree for the rest of the session: later
readers, and anything cloned from it, fail at setup with the original
diagnostic instead of running against damaged input and inheriting the blame.
"""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

_POISONED: dict[str, str] = {}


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


def _require_real_directory(root: Path) -> None:
    try:
        info = os.lstat(root)
    except OSError as error:
        raise OSError(f"{root}: cannot be examined ({error.strerror})") from error
    if stat.S_ISLNK(info.st_mode):
        raise OSError(f"{root}: is a symlink, not the shared directory itself")
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(f"{root}: is not a directory")


def baseline(root: Path) -> dict[str, tuple]:
    """Every path under ``root``, and ``root`` itself as ``.``, with type, mode and identity.

    Raises ``OSError`` naming the path when ``root`` is not a real directory or
    any part of it cannot be read: an unexamined tree is never an empty one."""
    _require_real_directory(root)
    table: dict[str, tuple] = {".": _entry(root)}

    def _refuse(error: OSError) -> None:
        raise OSError(f"{error.filename}: cannot be examined ({error.strerror})")

    for current, dirs, files in os.walk(root, followlinks=False, onerror=_refuse):
        for name in (*dirs, *files):
            path = Path(current, name)
            table[path.relative_to(root).as_posix()] = _entry(path)
    return table


def drift(root: Path, expected: dict[str, tuple]) -> list[str]:
    """Path-specific differences between ``root`` now and ``expected``; empty means intact."""
    try:
        actual = baseline(root)
    except OSError as error:
        return [str(error)]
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


def _key(root: Path) -> str:
    # The fixture's GIVEN path, never its resolution: a root swapped for a
    # symlink to an intact neighbour must poison the root, not the neighbour,
    # and must stay poisoned if the link is later changed (review pass 2).
    return os.path.abspath(root)


def poison(root: Path, diagnostic: str) -> None:
    _POISONED.setdefault(_key(root), diagnostic)


def poisoned(root: Path) -> str | None:
    """The first recorded mismatch for ``root`` this session, if any."""
    return _POISONED.get(_key(root))


def checked_consumer(root: Path, expected: dict[str, tuple], what: str):
    """Yield ``root`` to one read-only consumer, then verify it.

    Fails at SETUP when an earlier consumer already changed the tree, so
    attribution stays with the test that did it."""
    earlier = poisoned(root)
    if earlier is not None:
        raise AssertionError(f"{what} was already changed by an earlier test; refusing to run on it:\n{earlier}")
    yield root
    problems = drift(root, expected)
    if problems:
        diagnostic = "\n".join(problems[:40])
        poison(root, diagnostic)
        raise AssertionError(f"{what} changed during this test:\n{diagnostic}")
