"""Source fingerprint for read-only reviews (#2227, design B).

One implementation behind ``lib/claude_run.py`` and ``lib/agy_run.py``: each
runner fingerprints the source checkout before and after the model runs, and
refuses when the two differ (the "observation" layer).

What it claims, in its own words: THIS checkout's files, index, HEAD, config
and hooks did not change during the run. It never claims that the repository
did not change. The rule is to bind what changes what this checkout's next
ordinary git command reads or runs, plus this checkout's own in-progress
operation, and to release what matters only to another checkout or to an
explicit later operation someone else starts. Every bound item is asked of git
where git can answer (``rev-parse --git-path``, ``config --show-scope``), never
re-derived from the repository's file layout.

Named consequence (documented in docs/scripts/claude-run.md and agy-run.md): a
sandbox-escaped write that plants a sibling worktree's hook, rewrites another
branch, or edits rr-cache, the LFS store or another checkout's state is NOT
detected. Those steer other checkouts or later operations, not this checkout's
next command.

Reads are path-safe (#2227 part 1): checkout paths are opened one component at
a time beneath the root without following links, files are read only once
proven regular (never blocking on a FIFO), and every digest field is
length-framed.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

GIT_SAFE_CONFIG = ("-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false")

#: The named digests a fingerprint carries; a refusal names the ones that changed.
COMPONENTS = (
    "files", "index", "head_state", "refs", "substitution", "config", "hooks", "gitdir", "submodules",
)

#: Root refs (HEAD, ORIG_HEAD, MERGE_HEAD, BISECT_EXPECTED_REV, ...): all-caps names.
_ROOT_REF_RE = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")
_SUBMODULE_DEPTH = 8
#: Refs git keeps per worktree (this checkout's bisect and rewrite state).
_PER_WORKTREE_REF_DIRS = ("refs/bisect", "refs/worktree", "refs/rewritten")
#: Suffixes git uses for a lock or temp file of a top-level git-dir name.
_TEMP_SUFFIXES = (".lock", ".new")
#: What the MAIN checkout owns at the top of the common dir (the same state a
#: linked worktree keeps in its admin dir), its locks included. Every other
#: non-root-ref name there is shared or unknown, and released (Codex #2227).
_MAIN_OWNED_NAMES = frozenset({"index", "config.worktree", "rebase-merge", "rebase-apply", "sequencer"})


#: What the fingerprint binds, by component, with why. A test pins both tables
#: and that every key is documented in docs/scripts/claude-run.md and agy-run.md;
#: widening RELEASED is a reviewed change, never a quiet one.
BOUND: dict[str, str] = {
    "files": (
        "tracked entries, untracked non-ignored entries (and the working files of an untracked embedded "
        "repository, minus its .git), and the non-ignored directory set, read with the path-safe walker"
    ),
    "index": "the index (ls-files -s) and status",
    "head_state": "HEAD's commit, the symbolic ref git reports, the HEAD file text, and that branch's value",
    "refs": "every root ref of this checkout (ORIG_HEAD, MERGE_HEAD and friends): its own operation state",
    "substitution": (
        "refs/replace/* by value, objects/info/alternates and http-alternates, info/grafts, shallow; "
        "one that is a symlink also by its target's bytes when the target is inside the repository"
    ),
    "config": (
        "effective local and worktree-scope config with includes, as git evaluates it here, minus "
        "branch.<other>.*; info/attributes, info/exclude and info/sparse-checkout"
    ),
    "hooks": (
        "the hooks directory git would run (rev-parse --git-path hooks); a hook symlink by its link text, "
        "plus its target's bytes only when the target is inside the repository"
    ),
    "gitdir": (
        "this checkout's own git-dir state: config.worktree, rebase-merge, rebase-apply, sequencer and the "
        "rest of its admin dir except modules/ (main checkout: index, config.worktree, rebase-merge, "
        "rebase-apply, sequencer and split-index files, with their locks)"
    ),
    "submodules": (
        "each initialized submodule's HEAD, status, config, hooks and object substitution, recursively"
    ),
}

#: What it releases (an escaped write here goes unseen), with why.
RELEASED: dict[str, str] = {
    "other refs": (
        "refs/heads/<other>, tags, remotes, notes, stash, packed-refs, reftable and logs: another checkout's "
        "or a later operation's state, never this checkout's next command"
    ),
    "objects": "content-addressed and read before launch; info/alternates and http-alternates stay bound",
    "other worktrees": "every sibling's admin dir: its config.worktree, hooksPath, index and rebase state",
    "branch.<other>.*": "steers another branch only, including editor keys such as vscode-merge-base",
    "intermediate HEAD hops": "only the final ref and the commit are bound; the reviewed bytes are the same",
    "bookkeeping": (
        "FETCH_HEAD of another checkout, rr-cache, lfs/, description, branches/, remotes/, svn/, gc.log, gc.pid, "
        "locks, and a submodule's objects, refs, logs and FETCH_HEAD"
    ),
    "unknown common-dir names": (
        "a directory such as team-hooks/ git does not read unless configured; once core.hooksPath names it, "
        "it is this checkout's hooks directory and bound"
    ),
    "embedded .git": "an untracked embedded repository's own store (its working files stay bound)",
    "outside hook targets": (
        "a hook symlink's target outside the repository is bound by link text, never read; "
        "object-substitution files follow the same rule"
    ),
}


class FingerprintRefused(Exception):
    """The checkout could not be fingerprinted safely; the run refuses."""


# The moved part-1 helpers raise ``Refused``; here it is this module's own type.
Refused = FingerprintRefused


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env.pop("GIT_DIFF_OPTS", None)
    env.pop("GIT_EXTERNAL_DIFF", None)
    return env


def _git_verb(argv: list[str]) -> str:
    """The git subcommand in ``argv``, skipping global options and their arguments."""
    args = iter(argv[1:])
    for arg in args:
        if arg in ("-c", "-C", "--git-dir", "--work-tree", "--namespace"):
            next(args, None)
        elif not arg.startswith("-"):
            return arg
    return "?"


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """SIGKILL the git call's whole process group, then reap git itself."""
    try:
        os.killpg(proc.pid, 9)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


def _git_proc(
    argv: list[str], *, env: dict[str, str], input: bytes | None = None, **_ignored: Any
) -> subprocess.CompletedProcess[bytes]:
    """One fingerprint git call, bounded by GIT_TIMEOUT_SECONDS, in its own process group.

    ``subprocess.run(timeout=)`` kills git alone. Git spawns children of its own
    (``status`` runs one per submodule), and a child blocked on a FIFO outlives
    that kill. So the call gets its own group, and the WHOLE group is killed
    on a timeout, on any exception and, as a sweep, after git exits.
    ``_ignored`` takes the callers' ``capture_output``/``check``: output is
    always captured and the exit status is always the caller's to judge.
    """
    proc = subprocess.Popen(
        argv, stdin=subprocess.PIPE,  # closed by communicate(); DEVNULL would open a path
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, process_group=0,
    )
    try:
        out, err = proc.communicate(input=input, timeout=GIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        verb = _git_verb(argv)
        raise Refused(
            f"git did not answer within {GIT_TIMEOUT_SECONDS} s (git {verb}); a slow host, or a FIFO "
            "where git expects a file in the source checkout"
        ) from None
    except BaseException:
        _kill_group(proc)
        raise
    _kill_group(proc)  # a straggler git left behind in its group
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _run_git(root: Path, args: tuple[str, ...], ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[bytes]:
    proc = _git_proc(
        ["git", *GIT_SAFE_CONFIG, "-C", str(root), *args],
        capture_output=True,
        check=False,
        env=_git_env(),
    )
    if proc.returncode not in ok:
        # The operation and its status only: git's stderr can carry private absolute
        # paths and repository-controlled text (Codex #2227 single-PR pass 2).
        raise Refused(f"git {_git_verb(['git', *args])} failed (exit {proc.returncode})")
    return proc


def _git_bytes(root: Path, *args: str) -> bytes:
    return _run_git(root, args).stdout


def _git(root: Path, *args: str) -> str:
    return _git_bytes(root, *args).decode(errors="replace")


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
#: A directory that is only traversed, stat'ed or opened beneath: O_PATH needs
#: search permission alone, where O_RDONLY needs read (native review, #2227).
#: A symlink still fails with ENOTDIR. Where O_PATH is absent, _DIR_FLAGS.
_PATH_FLAGS = (
    os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) if hasattr(os, "O_PATH") else _DIR_FLAGS
)
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
_READ_CHUNK = 1 << 20
#: Seconds one fingerprint git call may take before the run refuses (#2227).
#: Measured 2026-12-24: the slowest single call over a 150,000-file checkout was
#: 12.3 s with 16 competing CPU-bound processes (10.2 s with cold caches), and
#: 0.07 s on this repository. A FIFO where git expects a file (CHERRY_PICK_HEAD,
#: REVERT_HEAD, index, config, info/exclude, sequencer/todo, or a FIFO a
#: submodule's config include names) makes git itself wait forever; this bound
#: turns that into a refusal that names itself.
GIT_TIMEOUT_SECONDS = 120


class _NotRegularFile(Exception):
    """A path exists but is not a regular file (FIFO, socket, device, directory or link)."""


def _frame(digest: Any, tag: bytes, value: bytes) -> None:
    """Write ``tag`` and ``value``, each with an 8-byte length prefix (#2227).

    Unframed fields let one file's bytes spell another entry's boundary, so two
    different file sets could hash alike.
    """
    digest.update(len(tag).to_bytes(8, "big") + tag)
    digest.update(len(value).to_bytes(8, "big") + value)


def _rel_components(rel: str | bytes) -> list[bytes]:
    raw = os.fsencode(rel)
    parts = [part for part in raw.split(b"/") if part not in (b"", b".")]
    if not parts or b".." in parts:
        raise Refused("source checkout listed a non-canonical path")
    return parts


def _open_parent_beneath(root_fd: int, parts: list[bytes]) -> tuple[int | None, str, bytes]:
    fd, outcome, name, _depth = _open_parent_beneath_at(root_fd, parts)
    return fd, outcome, name


def _open_parent_beneath_at(root_fd: int, parts: list[bytes]) -> tuple[int | None, str, bytes, int]:
    """Open each intermediate directory below ``root_fd`` without following links.

    Returns ``(fd, outcome, name, depth)``, ``depth`` the index of ``name`` in
    ``parts``. On ``ok`` the fd is the directory holding the
    final component ``name``. On ``ancestor-link`` or ``ancestor-notdir`` an
    ancestor ``name`` is a symlink or a non-directory and the fd is ITS parent:
    the walk stops there, so nothing beyond the checkout is ever reached. On
    ``missing`` the fd is None. The caller closes a returned fd.
    """
    fd = os.dup(root_fd)
    for depth, part in enumerate(parts[:-1]):
        try:
            nxt = os.open(part, _PATH_FLAGS, dir_fd=fd)
        except FileNotFoundError:
            os.close(fd)
            return None, "missing", part, depth
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                try:
                    st = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    os.close(fd)
                    return None, "missing", part, depth
                except OSError:
                    os.close(fd)
                    raise Refused("source checkout contains an unreadable directory") from None
                return fd, ("ancestor-link" if stat.S_ISLNK(st.st_mode) else "ancestor-notdir"), part, depth
            os.close(fd)
            raise Refused("source checkout contains an unreadable directory") from None
        os.close(fd)
        fd = nxt
    return fd, "ok", parts[-1], len(parts) - 1


def _read_regular_at(
    dir_fd: int, name: bytes, *, limit: int | None = None, prefix: int | None = None
) -> bytes | None:
    """Bytes of the regular file ``name`` in ``dir_fd``; None when absent.

    The entry is lstat()ed first, so a FIFO, socket, device or link is never
    opened at all. The final component is then opened with O_NOFOLLOW and
    O_NONBLOCK and read only after fstat proves it is still the same regular
    file, so a swap in between cannot make it wait or read something else.
    Raises ``_NotRegularFile`` for anything else; ``limit`` refuses a larger
    file, ``prefix`` returns at most that many bytes.
    """
    try:
        before = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        raise Refused("source checkout contains an unreadable file") from None
    if not stat.S_ISREG(before.st_mode):
        raise _NotRegularFile(os.fsdecode(name))
    try:
        fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENXIO, errno.EISDIR, errno.ENOTDIR):
            raise _NotRegularFile(os.fsdecode(name)) from None
        raise Refused("source checkout contains an unreadable file") from None
    try:
        after = os.fstat(fd)
        if not stat.S_ISREG(after.st_mode) or (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino):
            raise _NotRegularFile(os.fsdecode(name))
        chunks: list[bytes] = []
        total = 0
        while True:
            want = _READ_CHUNK if prefix is None else min(_READ_CHUNK, prefix - total)
            if want <= 0:
                break
            chunk = os.read(fd, want)
            if not chunk:
                break
            total += len(chunk)
            if limit is not None and total > limit:
                raise Refused(f"source checkout file is larger than {limit} bytes")
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError:
        raise Refused("source checkout contains an unreadable file") from None
    finally:
        os.close(fd)


def _hash_entry_at(digest: Any, dir_fd: int, name: bytes) -> None:
    """Hash one entry's type, mode and bytes or link target; never follow, never block."""
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        _frame(digest, b"MISSING", b"")
        return
    except OSError:
        raise Refused("source checkout contains unreadable file or metadata") from None
    _frame(digest, b"MODE", str(st.st_mode).encode())
    if stat.S_ISLNK(st.st_mode):
        try:
            _frame(digest, b"LINK", os.fsencode(os.readlink(name, dir_fd=dir_fd)))
        except OSError:
            raise Refused("source checkout contains unreadable symlink") from None
    elif stat.S_ISREG(st.st_mode):
        try:
            fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
        except OSError:
            raise Refused("source checkout contains unreadable file") from None
        try:
            fst = os.fstat(fd)
            if not stat.S_ISREG(fst.st_mode) or (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino):
                raise Refused("source checkout file was replaced while it was read")
            # The same bytes _frame(b"FILE", data) would hash, streamed: the
            # length comes from fstat and must match what was read.
            digest.update(len(b"FILE").to_bytes(8, "big") + b"FILE")
            digest.update(fst.st_size.to_bytes(8, "big"))
            seen = 0
            while True:
                chunk = os.read(fd, _READ_CHUNK)
                if not chunk:
                    break
                seen += len(chunk)
                if seen > fst.st_size:
                    break
                digest.update(chunk)
            if seen != fst.st_size:
                raise Refused("source checkout file changed size while it was read")
        except OSError:
            raise Refused("source checkout contains unreadable file") from None
        finally:
            os.close(fd)
    elif stat.S_ISDIR(st.st_mode):
        _frame(digest, b"DIR", b"")
    else:
        _frame(digest, b"OTHER", b"")  # FIFO, socket or device: type and mode only, never opened


def _hash_entry_beneath(
    digest: Any, label: str, root_fd: int, rel: str | bytes, seen: set[bytes] | None = None
) -> None:
    """Fingerprint ``rel`` under ``root_fd`` without following any component (#2227).

    A symlinked or non-directory ancestor is recorded by its full root-relative
    prefix (so ``a/a/file`` tells the outer ``a`` from the inner one) and hashed
    as the entry it is (its link target, or the file that replaced a
    directory), once per ``seen`` set: later descendants record only the
    prefix. The walk stops there: no byte outside the checkout reaches the digest.
    """
    _frame(digest, b"ENTRY", label.encode("utf-8", errors="surrogateescape"))
    parts = _rel_components(rel)
    fd, outcome, name, depth = _open_parent_beneath_at(root_fd, parts)
    if fd is None:
        _frame(digest, b"MISSING", b"")
        return
    try:
        if outcome != "ok":
            prefix = b"/".join(parts[: depth + 1])
            _frame(digest, outcome.upper().encode(), prefix)
            if seen is not None:
                if prefix in seen:
                    _frame(digest, b"SEEN", b"")  # hashed in full at its first descendant
                    return
                seen.add(prefix)
        _hash_entry_at(digest, fd, name)
    finally:
        os.close(fd)


def _open_dir(path: Path) -> int | None:
    """Open a directory the run trusts by location (a git dir, the checkout root)."""
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno == errno.ENOTDIR:
            return None
        raise Refused("source checkout contains unreadable directory or git metadata") from None

#: The directories this run trusts by location (the checkout root, its git dir
#: and its common dir), each held open for one fingerprint. Every git-dir read
#: walks from the nearest one, one component at a time without following links,
#: so a git-dir subdirectory replaced by a symlink cannot redirect a read
#: (Codex #2227 pass 3). Keys are the path as git named it and its realpath.
_ANCHORS: list[tuple[str, int]] = []


class _Anchored:
    """Hold the trusted directories open for the duration of one fingerprint."""

    def __init__(self, *dirs: Path) -> None:
        self._dirs = dirs
        self._fds: list[int] = []

    def __enter__(self) -> _Anchored:
        try:
            for directory in self._dirs:
                fd = _open_dir(directory)
                if fd is None:
                    raise Refused("the source checkout's git dir disappeared while it was fingerprinted")
                self._fds.append(fd)
                for key in {os.path.normpath(str(directory)), os.path.realpath(directory)}:
                    _ANCHORS.append((key, fd))
        except BaseException:
            self.__exit__()
            raise
        return self

    def alias(self, path: Path) -> None:
        """Also key a held directory by ``path`` when ``path`` names the very same directory.

        ``<root>/.git`` may be a symlink to the git dir, and git's relative
        ``--git-path`` answers go through it. Registered only when it is the same
        inode as a directory already held, so every read still walks beneath
        that trusted descriptor (native review of #2227).
        """
        try:
            st = os.stat(path)
        except OSError:
            return
        if not stat.S_ISDIR(st.st_mode):
            return
        for fd in self._fds:
            held = os.fstat(fd)
            if (held.st_dev, held.st_ino) == (st.st_dev, st.st_ino):
                _ANCHORS.append((os.path.normpath(str(path)), fd))
                return

    def __exit__(self, *_exc: object) -> None:
        _ANCHORS[:] = [(key, fd) for key, fd in _ANCHORS if fd not in self._fds]
        for fd in self._fds:
            os.close(fd)
        self._fds = []


def _anchor_for(path: Path) -> tuple[int, str] | None:
    """The held descriptor nearest above ``path`` and the path below it ("" for the anchor itself)."""
    norm = os.path.normpath(str(path))
    best: tuple[str, int] | None = None
    for key, fd in _ANCHORS:
        top = key.rstrip("/") or "/"
        if norm == top or norm.startswith(top.rstrip("/") + "/"):
            if best is None or len(top) > len(best[0]):
                best = (top, fd)
    if best is None:
        return None
    top, fd = best
    return fd, "" if norm == top else norm[len(top.rstrip("/")) + 1:]


def _anchored(path: Path) -> tuple[int, str]:
    found = _anchor_for(path)
    if found is None:
        raise Refused("git metadata outside the source repository was about to be read")
    return found


def _anchored_entries(path: Path, skip: Any = None, recursive: bool = True) -> list[tuple[str, str]]:
    """Every entry below an anchored directory as ``(rel, kind)``: D directory, L link, F anything else.

    Each directory is opened beneath its anchor without following links, listed
    and closed at once; a link is never followed or classified by its target.
    ``skip(rel)`` prunes an entry (and a directory's whole subtree). With
    ``recursive=False`` only the top level is listed and no subdirectory is
    opened, so an unreadable released directory cannot refuse the review.
    """
    anchor_fd, top_rel = _anchored(path)
    found: list[tuple[str, str]] = []
    pending = [""]
    while pending:
        cur = pending.pop()
        full = "/".join(part for part in (top_rel, cur) if part)
        dir_fd = os.dup(anchor_fd) if not full else _open_listing_beneath(anchor_fd, full)
        if dir_fd is None:
            continue
        try:
            try:
                entries = sorted(os.scandir(dir_fd), key=lambda e: e.name)
            except OSError:
                raise Refused("source checkout contains unreadable git metadata") from None
            dirs: list[str] = []
            rows: list[tuple[str, str]] = []
            for entry in entries:
                rel = f"{cur}/{entry.name}" if cur else entry.name
                if skip is not None and skip(rel):
                    continue
                try:
                    if entry.is_symlink():
                        kind = "L"
                    elif entry.is_dir(follow_symlinks=False):
                        kind = "D"
                        dirs.append(rel)
                    else:
                        kind = "F"
                except OSError:
                    raise Refused("source checkout contains unreadable git metadata") from None
                rows.append((rel, kind))
            found.extend(sorted(rows, key=lambda row: (row[1] != "D", row[0])))
            if recursive:
                pending.extend(reversed(dirs))
        finally:
            os.close(dir_fd)
    return found


def _hash_path_entry(digest: Any, label: str, path: Path) -> None:
    """Fingerprint a git-dir path's type, mode and full bytes or link text; fail closed on OSError.

    Walked from the nearest held anchor without following any component, and
    never blocking (#2227); the anchor itself is described through its fd.
    """
    anchor_fd, rel = _anchored(path)
    if not rel:
        _frame(digest, b"ENTRY", label.encode("utf-8", errors="surrogateescape"))
        _frame(digest, b"MODE", str(os.fstat(anchor_fd).st_mode).encode())
        _frame(digest, b"DIR", b"")
        return
    _hash_entry_beneath(digest, label, anchor_fd, rel)



def _is_valid_ref_name(text: bytes) -> bool:
    """Whether git's files backend would read ``text`` as a symbolic ref's target.

    Git treats a symlinked ref as symbolic only when its link text starts with
    ``refs/`` AND passes check_refname_format; otherwise it follows the link and
    reads the target's bytes (refs/files-backend.c), so a prefix alone is not
    enough (Codex #2227 pass 1).
    """
    proc = _git_proc(
        ["git", *GIT_SAFE_CONFIG, "check-ref-format", os.fsdecode(text)],
        capture_output=True, env=_git_env(), check=False,
    )
    return proc.returncode == 0


def _read_git_entry(path: Path, what: str) -> tuple[str, bytes]:
    """A git-dir file as ``(kind, bytes)``: ``absent``, ``file`` or ``link`` (#2227).

    Never blocks and never follows: a regular file is read whole (git writes
    some root refs, FETCH_HEAD above all, with one line per fetched ref, so no
    size cap). A symlink is returned by its link text and only when that text
    is a valid ref name under ``refs/``, the symbolic ref git itself may write under
    core.preferSymlinkRefs; git would follow any other link to its target, so
    one refuses rather than be bound by text while its target moves. A FIFO,
    socket or device refuses instead of hanging. The path is walked from its
    held anchor without following any component (Codex #2227 pass 3).
    """
    anchor_fd, rel = _anchored(path)
    if not rel:
        raise Refused(f"the source checkout's {what} is not a regular file")
    fd, outcome, name, _depth = _open_parent_beneath_at(anchor_fd, _rel_components(rel))
    if fd is None:
        return "absent", b""
    try:
        if outcome != "ok":
            raise Refused(f"the source checkout's {what} is reached through a symlink or a non-directory")
        value = _read_regular_at(fd, name)
    except _NotRegularFile:
        try:
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                text = os.fsencode(os.readlink(name, dir_fd=fd))
                if text.startswith(b"refs/") and _is_valid_ref_name(text):
                    return "link", text
                raise Refused(f"the source checkout's {what} is a symlink to something other than a ref") from None
        except FileNotFoundError:
            return "absent", b""
        except OSError:
            pass
        raise Refused(f"the source checkout's {what} is not a regular file") from None
    finally:
        os.close(fd)
    return ("absent", b"") if value is None else ("file", value)


def _read_git_file(path: Path, what: str) -> bytes:
    """``_read_git_entry`` as one unambiguous value: the kind, a NUL, the bytes."""
    kind, data = _read_git_entry(path, what)
    return kind.encode() + b"\0" + data



def _gitlink_paths(root: Path) -> set[str]:
    """Return tracked gitlink/submodule paths (mode 160000) in the index."""
    links: set[str] = set()
    for entry in _git_bytes(root, "ls-files", "-s", "-z").split(b"\0"):
        if not entry or b"\t" not in entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        if meta.startswith(b"160000 "):
            links.add(os.fsdecode(raw_path).rstrip("/"))
    return links


def _ignored_rel_paths(root: Path, rel_paths: list[str]) -> set[str]:
    if not rel_paths:
        return set()
    # Prefix with "./" so leading ":" names (e.g. ":(notes)archive") are treated
    # literally; git check-ignore rejects --literal-pathspecs on every path.
    payload = b"\0".join(os.fsencode(f"./{p}") for p in rel_paths) + b"\0"
    proc = _git_proc(
        ["git", *GIT_SAFE_CONFIG, "-C", str(root), "check-ignore", "--stdin", "-z"],
        input=payload,
        capture_output=True,
        check=False,
        env=_git_env(),
    )
    if proc.returncode not in (0, 1):
        raise Refused("git check-ignore failed during source checkout observation")
    return {os.fsdecode(p).removeprefix("./").rstrip("/") for p in proc.stdout.split(b"\0") if p}


def _open_gitdir_target(root: Path, root_fd: int, path: str) -> int | None:
    """Open a ``gitdir:`` or ``commondir`` target only where the run already trusts the location.

    The target (made absolute lexically) must lie beneath a held anchor (the
    checkout root, its git dir or common dir) and is walked from that
    descriptor one component at a time without following links. A target
    anywhere else is never opened, stat'ed or read (Codex #2227: a pointer may
    name any directory); like a target through a symlink, an absent or
    unreadable one, it means "not a repository", never a refusal.

    This bounds the fingerprint's OWN reads. Git's untracked discovery may read the
    same pointer and check its target, as any ``git status`` there does (referee,
    Codex #2227 single-PR pass 2: narrowed, not changed).
    """
    norm = os.path.normpath(path)
    found = _anchor_for(Path(norm))
    if found is None:
        for top in {os.path.normpath(str(root)), os.path.realpath(root)}:
            if norm == top or norm.startswith(top.rstrip("/") + "/"):
                found = (root_fd, "" if norm == top else norm[len(top.rstrip("/")) + 1:])
                break
    if found is None:
        return None
    anchor_fd, rel = found
    if not rel:
        return os.dup(anchor_fd)
    try:
        parent, outcome, name, _depth = _open_parent_beneath_at(anchor_fd, _rel_components(rel))
    except Refused:
        return None
    if parent is None:
        return None
    try:
        if outcome != "ok":
            return None
        try:
            return os.open(name, _PATH_FLAGS, dir_fd=parent)
        except OSError:
            return None
    finally:
        os.close(parent)


def _probe_head_at(git_fd: int, git_path: str, root: Path, root_fd: int, strict: bool = False) -> bool:
    """True when the open directory is a git dir as git's own check sees it; never follows, blocks or refuses.

    Mirrors git's ``is_git_directory``: ``HEAD`` is a regular file holding a
    symbolic ref under ``refs/`` or an object name, and ``objects/`` and
    ``refs/`` are directories in the common dir (``commondir`` honoured, walked
    without following links). Everything is read beneath the held descriptor,
    so no pathname is resolved a second time (Codex #2227 pass 3). For a
    pointer's target, which may name any directory, any error means "not a
    repository": the directory is then fingerprinted as ordinary content, which
    binds more, never less, and never refuses (rev 109). With ``strict`` (a
    ``.git`` directory inside the checkout) unreadable metadata refuses (#2061).
    """
    try:
        head = _read_regular_at(git_fd, b"HEAD", prefix=512)
    except _NotRegularFile:
        return False
    except (OSError, Refused):
        if strict:
            raise Refused("source checkout contains unreadable git metadata") from None
        return False
    if head is None:
        return False
    text = head.strip()
    if text.startswith(b"ref: "):
        if not text[5:].startswith(b"refs/"):
            return False
    elif not (len(text) in (40, 64) and all(c in b"0123456789abcdef" for c in text)):
        return False
    common_fd = git_fd
    try:
        try:
            commondir = _read_regular_at(git_fd, b"commondir", prefix=4097)
        except (_NotRegularFile, OSError, Refused):
            return False
        if commondir is not None:
            target = commondir.rstrip(b"\n")
            if not target or len(commondir) > 4096 or b"\0" in target or b"\n" in target:
                return False
            opened = _open_gitdir_target(root, root_fd, os.path.join(git_path, os.fsdecode(target)))
            if opened is None:
                return False
            common_fd = opened
        for name in (b"objects", b"refs"):
            try:
                st = os.stat(name, dir_fd=common_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            except OSError:
                if strict:
                    raise Refused("source checkout contains unreadable git metadata") from None
                return False
            if not stat.S_ISDIR(st.st_mode):
                return False
        return True
    finally:
        if common_fd != git_fd:
            os.close(common_fd)


def _is_nested_git_repo(root: Path, root_fd: int, rel: str) -> bool:
    """Return True only when ``rel`` (under the checkout root) is a verified nested repository.

    Every path inside the checkout is opened beneath ``root_fd``, one component
    at a time without following links (#2227), so a directory swapped for a
    symlink mid-walk cannot steer the probe outside the checkout. A ``.git``
    FILE's ``gitdir:`` target counts only beneath a held anchor and is walked
    from it the same way (``_open_gitdir_target``): a target elsewhere, or
    through any symlink, means "not a nested repository", so the directory is
    fingerprinted as ordinary content (bound, never skipped). The repository check itself reads only
    beneath the held descriptors; git is never asked to resolve the pathname
    again (Codex #2227 pass 3: a component swapped between the probe and git's
    own resolution would steer it).
    """
    parent, outcome, name = _open_parent_beneath(root_fd, _rel_components(rel))
    if parent is None:
        return False
    try:
        if outcome != "ok":
            return False
        try:
            dir_fd = os.open(name, _PATH_FLAGS, dir_fd=parent)
        except FileNotFoundError:
            return False
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                return False
            raise Refused("source checkout contains unreadable directory") from None
    finally:
        os.close(parent)
    try:
        try:
            st = os.stat(b".git", dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        except OSError as exc:
            if exc.errno == errno.ENOTDIR:
                return False
            raise Refused("source checkout contains unreadable directory") from None

        # Never follow .git symlinks when checking nested repository boundaries.
        if stat.S_ISLNK(st.st_mode):
            return False
        if stat.S_ISDIR(st.st_mode):
            try:
                git_fd = os.open(b".git", _PATH_FLAGS, dir_fd=dir_fd)
            except FileNotFoundError:
                return False
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    return False
                raise Refused("source checkout contains unreadable git metadata") from None
            try:
                if not _probe_head_at(git_fd, str(root / rel / ".git"), root, root_fd, strict=True):
                    return False
            finally:
                os.close(git_fd)
        elif stat.S_ISREG(st.st_mode):
            try:
                raw_or_none = _read_regular_at(dir_fd, b".git", prefix=4097)
            except _NotRegularFile:
                return False
            if raw_or_none is None:
                return False
            raw = raw_or_none
            if len(raw) > 4096 or not raw.startswith(b"gitdir: "):
                return False
            lines = raw.splitlines()
            if len(lines) != 1:
                return False
            # Preserve exact path after "gitdir: " (do not strip trailing whitespace).
            raw_target = lines[0][len(b"gitdir: ") :]
            if not raw_target or b"\x00" in raw_target:
                return False
            target_path = os.path.join(str(root / rel), os.fsdecode(raw_target))
            target_fd = _open_gitdir_target(root, root_fd, target_path)
            if target_fd is None:
                return False
            try:
                if not _probe_head_at(target_fd, os.path.normpath(target_path), root, root_fd):
                    return False
            finally:
                os.close(target_fd)
        else:
            return False
    finally:
        os.close(dir_fd)

    return True


def _non_ignored_worktree_dirs(root: Path, nested: list[str] | None = None) -> list[str]:
    """Every non-ignored directory under root, with one check-ignore per depth (#2196).

    A symlink is never entered or probed, and is not a directory here: it is
    bound by its link text as the tracked or untracked entry git lists, so what
    its target is, or whether the target exists, never reaches the digest (#2196,
    #2227).
    """
    submodules = _gitlink_paths(root)
    root_fd = _open_dir(root)
    if root_fd is None:
        raise Refused("the source checkout disappeared while it was fingerprinted")
    try:
        return _walk_non_ignored_dirs(root, root_fd, submodules, nested)
    finally:
        os.close(root_fd)


def _walk_non_ignored_dirs(
    root: Path, root_fd: int, submodules: set[str], nested: list[str] | None = None
) -> list[str]:
    """Every non-ignored directory below the root, walked by descriptor, one check-ignore per depth.

    Each directory is opened beneath the root without following links, listed
    with ``scandir(fd)`` and closed at once, so at most a couple of descriptors
    are open whatever the checkout's width (native review, #2227). A symlink's
    target is never looked up (``is_symlink`` before
    ``is_dir(follow_symlinks=False)``), so a link into a stalled mount cannot
    block the fingerprint, and a directory swapped for a link is not entered.

    A verified nested repository is not entered; it is appended to ``nested``
    so the caller binds its working tree (Codex #2227 single-PR pass 2: git
    does not list one as untracked when the outer repository tracks files
    beside it, so the untracked listing alone would leave it unbound).
    """
    kept: list[str] = []
    frontier: list[str] = [""]
    while frontier:
        candidates: list[str] = []
        for parent_rel in frontier:
            parent_fd = _open_listing_beneath(root_fd, parent_rel)
            if parent_fd is None:
                continue  # swapped for a link or a file, or removed: git lists it as an entry
            try:
                try:
                    entries = sorted(os.scandir(parent_fd), key=lambda e: e.name)
                except OSError:
                    raise Refused("source checkout contains unreadable directory or git metadata") from None
                for entry in entries:
                    if not parent_rel and entry.name == ".git":
                        continue
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        raise Refused("source checkout contains unreadable directory or git metadata") from None
                    rel = f"{parent_rel}/{entry.name}" if parent_rel else entry.name
                    if rel not in submodules:
                        candidates.append(rel)
            finally:
                os.close(parent_fd)
        ignored = _ignored_rel_paths(root, candidates)
        frontier = []
        for rel in candidates:
            if rel in ignored:
                continue
            if _is_nested_git_repo(root, root_fd, rel):
                if nested is not None:
                    nested.append(rel)
            else:
                frontier.append(rel)
        kept.extend(frontier)
    kept.sort()
    return kept


def _open_listing_beneath(root_fd: int, rel: str) -> int | None:
    """A directory below the root, opened for listing without following any component; None if it changed."""
    if not rel:
        return os.dup(root_fd)
    parent, outcome, name, _depth = _open_parent_beneath_at(root_fd, _rel_components(rel))
    if parent is None:
        return None
    try:
        if outcome != "ok":
            return None
        try:
            return os.open(name, _DIR_FLAGS, dir_fd=parent)
        except OSError as exc:
            if isinstance(exc, FileNotFoundError) or exc.errno in (errno.ELOOP, errno.ENOTDIR):
                return None
            raise Refused("source checkout contains unreadable directory or git metadata") from None
    finally:
        os.close(parent)


# --- design B --------------------------------------------------------------


def _git_path(root: Path, name: str) -> Path:
    """Where git keeps ``name`` for this checkout, never realpath()ed.

    ``--path-format=absolute`` resolves symlinks, which would follow a planted
    link out of the git dir; the relative answer is joined to the root instead.
    """
    raw = _git_path_bytes(root, "--git-path", name)
    return raw if raw.is_absolute() else root / raw


def _git_path_bytes(root: Path, *args: str) -> Path:
    """A path git prints, kept byte for byte (``os.fsdecode``): a non-UTF-8 directory name survives."""
    return Path(os.fsdecode(_git_bytes(root, "rev-parse", *args).removesuffix(b"\n")))


def _git_dirs(root: Path) -> tuple[Path, Path]:
    git_dir = _git_path_bytes(root, "--absolute-git-dir")
    raw = _git_bytes(root, "rev-parse", "--path-format=absolute", "--git-common-dir").removesuffix(b"\n")
    # Before git 2.31 rev-parse echoes the unknown option back as a line of its own:
    # refuse by name rather than as "the git dir disappeared" (native round 2).
    if b"\n" in raw or raw.startswith(b"--path-format"):
        raise Refused("this git cannot report absolute git paths (rev-parse --path-format needs git 2.31+)")
    return git_dir, Path(os.fsdecode(raw))


def _hash_tree(digest: Any, label: str, top: Path, skip: Any = None) -> list[tuple[str, str]]:
    """Hash ``top`` and every entry beneath it, walked from its anchor; never follows a link or blocks."""
    _hash_path_entry(digest, f"{label}:.", top)
    anchor_fd, top_rel = _anchored(top)
    entries = _anchored_entries(top, skip)
    for rel, kind in entries:
        _hash_entry_beneath(digest, f"{label}:{kind}:{rel}", anchor_fd, "/".join(p for p in (top_rel, rel) if p))
    return entries


def _entry_shape(path: Path) -> bytes:
    """An entry's kind and mode, and a symlink's text; never a regular file's bytes.

    Inside the repository it is read beneath the held anchor without following
    any component. A path outside (a configured hooksPath elsewhere) is released
    content: only its own lstat and link text are taken, never its bytes.
    """
    found = _anchor_for(path)
    try:
        if found is None:
            st = os.lstat(path)
            link = os.fsencode(os.readlink(path)) if stat.S_ISLNK(st.st_mode) else b""
        else:
            anchor_fd, rel = found
            if not rel:
                st = os.fstat(anchor_fd)
                link = b""
            else:
                parts = _rel_components(rel)
                fd, outcome, name, depth = _open_parent_beneath_at(anchor_fd, parts)
                if fd is None:
                    return b"absent"
                try:
                    if outcome != "ok":
                        return outcome.encode() + b":" + b"/".join(parts[: depth + 1])
                    st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    link = os.fsencode(os.readlink(name, dir_fd=fd)) if stat.S_ISLNK(st.st_mode) else b""
                finally:
                    os.close(fd)
    except FileNotFoundError:
        return b"absent"
    except OSError:
        raise Refused("source checkout contains unreadable git metadata") from None
    shape = f"{stat.S_IFMT(st.st_mode):o}:{stat.S_IMODE(st.st_mode):o}".encode()
    if stat.S_ISLNK(st.st_mode):
        shape += b":" + link
    return shape


def _scoped_config(root: Path, own_branch: str | None) -> bytes:
    """This checkout's effective local and worktree config, as git evaluates it here.

    Includes (conditional ones too) are evaluated in this checkout's context.
    ``branch.<other>.*`` is released: it steers another branch, never this
    checkout's next command. System, global and command-line scopes are outside
    the repository. A git without ``--show-scope`` (before 2.26) fails closed.
    """
    proc = _run_git(root, ("config", "--list", "--null", "--includes", "--show-scope"), ok=(0, 1, 129))
    if proc.returncode == 129:
        raise Refused("this git cannot report config scopes (git config --show-scope needs git 2.26+)")
    fields = proc.stdout.split(b"\0")
    kept: list[bytes] = []
    for scope, entry in zip(fields[0::2], fields[1::2]):
        if scope not in (b"local", b"worktree"):
            continue
        key = entry.partition(b"\n")[0].decode("utf-8", errors="surrogateescape")
        if key.startswith("branch.") and key.count(".") >= 2:
            branch = key[len("branch."):key.rindex(".")]
            if branch != own_branch:
                continue
        kept.append(scope + b"\0" + entry)
    return b"\0".join(kept)


def _hash_inside_link_target(digest: Any, label: bytes, link: Path, inside: tuple[Path, ...]) -> None:
    """Bind a symlink's target bytes when the target is inside the repository.

    Git follows the link, so its link text alone would miss a change at the
    target. A target outside the repository is bound by the link text the
    caller already hashed and is never read (#2227 ruling c: hooks, and the
    object-substitution files under the same rule). Inside or outside is
    decided from the target AS WRITTEN, before anything is resolved: an outside
    target is never looked up at all, so what it becomes (gone, a directory, a
    link back inside) and whether its mount answers never reach the digest
    (Codex #2227 single-PR passes 1-2). A target written inside that resolves
    outside, through a further link, is bound by where it resolves. An inside
    target is streamed with no size cap and never blocks.
    """
    try:
        lexical = Path(os.path.normpath(os.path.join(link.parent, os.readlink(link))))
    except OSError:
        return  # the link itself changed: its shape is bound by the caller
    if not any(lexical.is_relative_to(top) for top in inside):
        return
    try:
        target = link.resolve(strict=True)
    except (OSError, RuntimeError):  # RuntimeError: a symlink loop on Python 3.11
        _frame(digest, label, b"absent")
        return
    if not any(target.is_relative_to(top) for top in inside):
        _frame(digest, label, b"resolves outside:" + os.fsencode(str(target)))
        return
    found = _anchor_for(target)
    if found is None or not found[1]:
        _frame(digest, label, b"<not a regular file>")
        return
    fd, outcome, name, _depth = _open_parent_beneath_at(found[0], _rel_components(found[1]))
    if fd is None:
        _frame(digest, label, b"absent")
        return
    try:
        if outcome != "ok":
            _frame(digest, label, b"<reached through a link>")  # resolved a moment ago: changed under us
            return
        _frame(digest, label, b"target")
        _hash_entry_at(digest, fd, name)
    finally:
        os.close(fd)


def _hash_hooks(digest: Any, root: Path, inside: tuple[Path, ...]) -> None:
    """The hooks directory git would run for this checkout, asked of git.

    ``--git-path hooks`` honours core.hooksPath, a relative hooksPath (resolved
    from the checkout root, as git runs hooks) and worktree config. The
    directory is read where git would read it, following a symlinked hooks
    directory, but only when that lands inside the repository; outside, it is
    bound by its path and link text and never read (#2227 ruling c, as #2211
    did for a configured hooksPath). A hook that is a symlink is bound by its
    link text, plus its target's bytes only when the target is inside.
    """
    hooks = _git_path(root, "hooks")
    _frame(digest, b"HOOKS_DIR", os.fsencode(str(hooks)))
    _frame(digest, b"HOOKS_DIR_ENTRY", _entry_shape(hooks))
    try:
        resolved = hooks.resolve(strict=True)
    except (OSError, RuntimeError):
        return  # absent or dangling: its path and shape are bound above
    if not resolved.is_dir() or not any(resolved.is_relative_to(top) for top in inside):
        return
    _frame(digest, b"HOOKS_DIR_RESOLVED", os.fsencode(str(resolved)))
    for rel, kind in _hash_tree(digest, "HOOKS", resolved):
        if kind == "L":
            _hash_inside_link_target(digest, os.fsencode("HOOK_TARGET:" + rel), resolved / rel, inside)


def _root_ref_values(root: Path, git_dir: Path) -> list[tuple[bytes, bytes]]:
    """Every root ref of this checkout by stored value (own operation state).

    Every all-caps file at the top of this checkout's own git dir, read raw,
    under either ref backend; under reftable also every name
    ``for-each-ref --include-root-refs`` lists (git 2.46+), not a fixed list.
    """
    values: list[tuple[bytes, bytes]] = []
    if _git(root, "rev-parse", "--show-ref-format").strip() == "reftable":
        proc = _run_git(root, ("for-each-ref", "--include-root-refs", "--format=%(refname) %(objectname)"),
                        ok=(0, 1, 129))
        if proc.returncode != 0:
            raise Refused("this git cannot list root refs exactly on a reftable repository; upgrade to 2.46+")
        for line in proc.stdout.splitlines():
            ref, _sep, oid = line.partition(b" ")
            if b"/" not in ref:
                values.append((b"REFTABLE:" + ref, oid))
    # The raw all-caps files too, whatever the ref backend: operation state such
    # as MERGE_MSG, SQUASH_MSG or a multi-line FETCH_HEAD stays a file under
    # reftable (Codex #2227 single-PR pass 1).
    return sorted(values) + [
        (rel.encode(), _read_git_file(git_dir / rel, f"root ref {rel}"))
        for rel, kind in _anchored_entries(git_dir, recursive=False)
        if _ROOT_REF_RE.match(rel) and kind != "D"
    ]


def _gitlink_dir_state(root: Path, rel: str) -> str:
    """How the gitlink directory ``rel`` stands, established beneath the root without
    following any component: ``ok`` (a real directory holding a ``.git``), ``absent``
    (uninitialized), or the ancestor that is not a plain directory. Nothing beyond a
    replaced ancestor is looked at (Codex #2227 single-PR pass 2)."""
    root_fd = _open_dir(root)
    if root_fd is None:
        raise Refused("the source checkout disappeared while it was fingerprinted")
    try:
        fd, outcome, name, depth = _open_parent_beneath_at(root_fd, _rel_components(rel))
        if fd is None:
            return "absent"
        try:
            if outcome != "ok":
                return f"{outcome}:{'/'.join(rel.split('/')[: depth + 1])}"
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return "absent"
            if stat.S_ISLNK(st.st_mode):
                return f"ancestor-link:{rel}"
            if not stat.S_ISDIR(st.st_mode):
                return "absent"
            sub_fd = os.open(name, _PATH_FLAGS, dir_fd=fd)
            try:
                os.stat(b".git", dir_fd=sub_fd, follow_symlinks=False)
            except FileNotFoundError:
                return "absent"
            finally:
                os.close(sub_fd)
            return "ok"
        finally:
            os.close(fd)
    except OSError:
        raise Refused(f"cannot read the source checkout's submodule {rel}") from None
    finally:
        os.close(root_fd)


def _initialized_submodules(root: Path, digest: Any = None) -> list[str]:
    paths = []
    real_root = os.path.realpath(root)
    for rel in sorted(_gitlink_paths(root)):
        sub = root / rel
        state = _gitlink_dir_state(root, rel)
        if state != "ok":
            if digest is not None and state != "absent":
                _frame(digest, b"SUBMODULE_UNREACHED", os.fsencode(f"{rel}\0{state}"))
            continue
        proc = _run_git(sub, ("rev-parse", "--show-toplevel"), ok=(0, 128))
        try:
            resolved = sub.resolve()
        except (OSError, RuntimeError):  # RuntimeError: a symlink loop on Python 3.11
            raise Refused(f"cannot resolve the source checkout's submodule {rel}") from None
        if resolved != Path(real_root) / rel:  # a component changed since the walk above
            raise Refused(f"the source checkout's submodule {rel} moved while it was fingerprinted")
        if proc.returncode == 0 and Path(os.fsdecode(proc.stdout.removesuffix(b"\n"))) == resolved:
            paths.append(rel)
    return paths


def _steering(digest: Any, root: Path, own_branch: str | None, inside: tuple[Path, ...]) -> None:
    """Config, hooks and info files for one checkout (also used per submodule)."""
    _frame(digest, b"CONFIG", _scoped_config(root, own_branch))
    _hash_hooks(digest, root, inside)
    for name in ("info/attributes", "info/exclude", "info/sparse-checkout"):
        _hash_path_entry(digest, f"INFO:{name}", _git_path(root, name))


def _substitution(digest: Any, root: Path, inside: tuple[Path, ...]) -> None:
    """What substitutes objects or history, so changes the reviewed base..HEAD diff."""
    _frame(digest, b"REPLACE", _git_bytes(root, "for-each-ref", "--format=%(objectname) %(refname)", "refs/replace/"))
    for name in ("objects/info/alternates", "objects/info/http-alternates", "info/grafts", "shallow"):
        path = _git_path(root, name)
        _hash_path_entry(digest, f"SUBST:{name}", path)
        shape = _entry_shape(path)
        if shape.startswith(b"120000:"):
            _hash_inside_link_target(digest, os.fsencode(f"SUBST_TARGET:{name}"), path, inside)
        elif shape.startswith(b"ancestor-link") and os.path.lexists(path):
            # Git reads the file through the linked directory; the link text alone
            # would not move when the file's bytes do (Codex #2227 single-PR pass 2).
            raise Refused(f"the object-substitution file {name} sits behind a symlinked directory, "
                          "so the fingerprint cannot bind it")


def _own_gitdir(digest: Any, git_dir: Path, common: Path) -> None:
    """This checkout's own git-dir state: config.worktree, rebase and sequencer state, index.

    A linked worktree owns its admin dir, minus reflogs, reftable bookkeeping
    and ``modules/`` (its submodules' stores: the ``submodules`` component binds
    what a submodule owns, and their fetches are released bookkeeping). The
    main checkout owns ``_MAIN_OWNED_NAMES`` (and its split-index files) at the
    top of the common dir; everything else there is shared or unknown and
    released. Root refs are in the ``refs`` component.
    """
    def released(rel: str) -> bool:
        return rel.split("/", 1)[0] in ("logs", "reftable", "modules")

    def config_file(rel: str) -> bool:
        # Its EFFECTIVE values are bound by the config component (minus branch.<other>.*);
        # here only its entry shape, so an other-branch key there does not refuse (pass 2).
        return rel == "config.worktree" or rel.startswith("config.worktree.")

    def owned(name: str) -> bool:
        stem = name
        for suffix in _TEMP_SUFFIXES:
            stem = stem.removesuffix(suffix)
        return stem in _MAIN_OWNED_NAMES or stem.startswith("sharedindex.")

    if git_dir != common:
        _hash_tree(digest, "GITDIR", git_dir, skip=lambda rel: released(rel) or config_file(rel)
                   or _ROOT_REF_RE.match(rel) is not None)
        for name, _kind in _anchored_entries(git_dir, recursive=False):
            if config_file(name):
                _frame(digest, f"SHAPE:{name}".encode(), _entry_shape(git_dir / name))
        return
    for name, _kind in _anchored_entries(common, recursive=False):
        if config_file(name):
            _frame(digest, f"SHAPE:{name}".encode(), _entry_shape(common / name))
        elif owned(name) and not _ROOT_REF_RE.match(name):
            _hash_tree(digest, f"OWN:{name}", common / name, skip=released)


def _head_state(root: Path, git_dir: Path) -> tuple[str, str, str | None, bytes]:
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
    proc = _run_git(root, ("symbolic-ref", "-q", "HEAD"), ok=(0, 1))
    # Only the line terminator: a branch name may end in other whitespace (U+00A0).
    head_ref = os.fsdecode(proc.stdout.removesuffix(b"\n"))
    own_branch = head_ref[len("refs/heads/"):] if head_ref.startswith("refs/heads/") else None
    digest = hashlib.sha256()
    _frame(digest, b"COMMIT", head.encode())
    _frame(digest, b"SYMREF", os.fsencode(head_ref))
    _frame(digest, b"HEAD_FILE", _read_git_file(git_dir / "HEAD", "HEAD"))
    if head_ref:
        _frame(digest, b"BRANCH", _git_bytes(root, "for-each-ref", "--format=%(objectname)", head_ref))
    return head, head_ref, own_branch, digest.digest()


def _submodule_digest(root: Path, inside: tuple[Path, ...], depth: int) -> bytes:
    digest = hashlib.sha256()
    if depth > _SUBMODULE_DEPTH:
        raise Refused("submodules nest deeper than the fingerprint follows")
    for rel in _initialized_submodules(root, digest):
        sub = root / rel
        sub_git_dir, sub_common = _git_dirs(sub)
        _frame(digest, b"SUBMODULE", os.fsencode(rel))
        _frame(digest, b"SUB_GIT_DIRS", os.fsencode(f"{sub_git_dir}\0{sub_common}"))
        # The submodule's git dirs are where git itself runs this submodule's
        # hooks and config from, so they are trusted by location like the
        # checkout's own, and read beneath their own held descriptors.
        with _Anchored(sub_git_dir, sub_common):
            head, head_ref, own_branch, _ = _head_state(sub, sub_git_dir)
            _frame(digest, b"SUB_HEAD", os.fsencode(f"{head} {head_ref}"))
            _frame(digest, b"SUB_STATUS", _git_bytes(sub, "status", "--porcelain=v1", "-z", "--untracked-files=all"))
            # Both of the submodule's dirs: a linked submodule runs its hooks from
            # its COMMON dir by default (Codex #2227 single-PR pass 2).
            sub_inside = inside + (sub_git_dir, sub_common)
            _steering(digest, sub, own_branch, sub_inside)
            _substitution(digest, sub, sub_inside)
            _frame(digest, b"SUB_NESTED", _submodule_digest(sub, sub_inside, depth + 1))
    return digest.digest()


def _is_own_linked_worktree(root: Path, root_fd: int, rel: str, common: Path) -> bool:
    """True when ``rel`` is a linked worktree of THIS repository (native round 2).

    git lists a non-ignored linked worktree placed inside the checkout as one
    untracked entry, exactly like an embedded repository. Its files are a
    sibling's work, released as ``other worktrees``. It is recognized by git's
    own two-way link: ``<rel>/.git`` is a regular file whose ``gitdir:`` names
    ``<common>/worktrees/<id>``, and that admin dir's ``gitdir`` file names
    ``<rel>/.git`` back. Both are read without following links, and anything
    else (a broken link, an unreadable file, another repository) is not one,
    so its files stay bound. Its untracked entry is still bound either way.
    """
    parent, outcome, name = _open_parent_beneath(root_fd, [*_rel_components(rel), b".git"])
    if parent is None:
        return False
    try:
        if outcome != "ok":
            return False
        try:
            pointer = _read_regular_at(parent, name, limit=4096)
        except (_NotRegularFile, OSError):
            return False
    finally:
        os.close(parent)
    if pointer is None or not pointer.startswith(b"gitdir: "):
        return False
    checkout = os.path.join(str(root), rel)
    target = os.path.normpath(os.path.join(checkout, os.fsdecode(pointer[len(b"gitdir: "):].strip())))
    admin_parent, admin_id = os.path.split(target)
    if not admin_id or admin_parent not in {
        os.path.normpath(str(common / "worktrees")), os.path.realpath(str(common / "worktrees"))
    }:
        return False
    try:
        kind, back = _read_git_entry(common / "worktrees" / admin_id / "gitdir", "linked worktree gitdir")
    except Refused:
        return False
    if kind != "file":
        return False
    # git 2.48+ may store it relative to the admin dir (worktree.useRelativePaths).
    named = os.path.normpath(os.path.join(str(common / "worktrees" / admin_id), os.fsdecode(back.strip())))
    own = os.path.join(checkout, ".git")
    return bool(back) and named in {os.path.normpath(own), os.path.realpath(own)}


def _hash_embedded_working_tree(
    digest: Any, root: Path, root_fd: int, rel: str, seen: set[bytes] | None = None
) -> None:
    """Bind the working files of an untracked embedded repository (#2227, rev 101).

    git status reports such a repository as ONE entry, but its files are this
    checkout's working tree: a write there lands where the user will run or
    commit it. Every entry beneath it is hashed with the safe walker, except any
    ``.git`` (the embedded repository's own store, released like any other).
    The OUTER repository's ignore rules decided whether this directory is listed
    at all; the embedded repository's own ignore rules are not consulted.
    """
    for entry in _embedded_entries(root_fd, rel):
        _hash_entry_beneath(digest, f"EMBEDDED:{entry}", root_fd, entry, seen)


def _embedded_entries(root_fd: int, rel: str) -> list[str]:
    """Every entry below ``rel`` except any ``.git``, walked by descriptor.

    Each directory is opened beneath the root with O_NOFOLLOW, listed with
    ``scandir(fd)`` and closed at once, so the walk holds a few descriptors
    whatever the tree's width. A symlink is listed (and later hashed by its link
    text) but its target is never looked up. An unreadable directory refuses
    and names itself (#2227 rev 101/106).
    """
    found: list[str] = []
    pending: list[str] = [rel]
    while pending:
        dir_rel = pending.pop()
        try:
            dir_fd = _open_listing_beneath(root_fd, dir_rel)
        except Refused:
            raise Refused(f"source checkout contains an unreadable directory: {dir_rel}") from None
        if dir_fd is None:
            continue  # changed mid-walk: hashed as whatever it now is
        try:
            try:
                entries = sorted(os.scandir(dir_fd), key=lambda e: e.name)
            except OSError:
                raise Refused(f"source checkout contains an unreadable directory: {dir_rel}") from None
            for entry in entries:
                if entry.name == ".git":
                    continue
                entry_rel = f"{dir_rel}/{entry.name}"
                found.append(entry_rel)
                try:
                    if not entry.is_symlink() and entry.is_dir(follow_symlinks=False):
                        pending.append(entry_rel)
                except OSError:
                    raise Refused(f"source checkout contains an unreadable entry: {entry_rel}") from None
        finally:
            os.close(dir_fd)
    return sorted(found)


def source_fingerprint(root: Path) -> dict[str, Any]:
    """Fingerprint what this review owns (design B); see the module docstring."""
    git_dir, common = _git_dirs(root)
    with _Anchored(root, git_dir, common) as anchors:
        anchors.alias(root / ".git")
        head, head_ref, own_branch, head_digest = _head_state(root, git_dir)
        status = _git_bytes(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
        inside = (root, common, git_dir)

        files = hashlib.sha256()
        root_fd = _open_dir(root)
        if root_fd is None:
            raise Refused("the source checkout disappeared while it was fingerprinted")
        seen: set[bytes] = set()
        try:
            # The root's own metadata through its fd: opening root.parent would need
            # read permission there, where search permission is enough (Codex #2227 pass 2).
            _frame(files, b"ENTRY", b"DIR:.")
            _frame(files, b"MODE", str(os.fstat(root_fd).st_mode).encode())
            _frame(files, b"DIR", b"")
            _hash_entry_beneath(files, "GIT_ENTRY:.git", root_fd, ".git")
            for rel_b in _git_bytes(root, "ls-files", "-z").split(b"\0"):
                if rel_b:
                    _hash_entry_beneath(files, f"TRACKED:{os.fsdecode(rel_b)}", root_fd, rel_b, seen)
            embedded: set[str] = set()
            for rel_b in _git_bytes(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
                if rel_b:
                    _hash_entry_beneath(files, f"UNTRACKED:{os.fsdecode(rel_b)}", root_fd, rel_b, seen)
                    rel_dir = os.fsdecode(rel_b.rstrip(b"/"))
                    if rel_b.endswith(b"/") and not _is_own_linked_worktree(root, root_fd, rel_dir, common):
                        _hash_embedded_working_tree(files, root, root_fd, rel_dir, seen)
                        embedded.add(rel_dir)
            nested: list[str] = []
            for rel_dir in _non_ignored_worktree_dirs(root, nested):
                _hash_entry_beneath(files, f"DIR:{rel_dir}", root_fd, rel_dir, seen)
            for rel_dir in nested:
                # A nested repository git did not list as untracked (the outer repository
                # tracks files in it): its directory and working tree are still this
                # checkout's files. A linked sibling worktree stays released.
                if rel_dir in embedded or _is_own_linked_worktree(root, root_fd, rel_dir, common):
                    continue
                _hash_entry_beneath(files, f"NESTED_DIR:{rel_dir}", root_fd, rel_dir, seen)
                _hash_embedded_working_tree(files, root, root_fd, rel_dir, seen)
        finally:
            os.close(root_fd)

        refs = hashlib.sha256()
        for ref_name, ref_value in _root_ref_values(root, git_dir):
            _frame(refs, ref_name, ref_value)
        # Per-worktree refs (bisect, rewrite state): by value whatever the backend,
        # and as files (a lock included) where git keeps them for this checkout.
        _frame(refs, b"PER_WORKTREE_REFS", _git_bytes(
            root, "for-each-ref", "--format=%(objectname) %(refname)", *(f"{d}/" for d in _PER_WORKTREE_REF_DIRS)))
        for ref_dir in _PER_WORKTREE_REF_DIRS:
            _hash_tree(refs, f"REFS:{ref_dir}", _git_path(root, ref_dir))
        substitution = hashlib.sha256()
        _substitution(substitution, root, inside)
        config = hashlib.sha256()
        _frame(config, b"CONFIG", _scoped_config(root, own_branch))
        # The files' kind, mode and link text (never their bytes, whose released keys
        # are filtered above), so a retarget to identical text (a planted pointer) shows.
        for config_name in ("config", "config.worktree"):
            _frame(config, os.fsencode(f"CONFIG_FILE:{config_name}"), _entry_shape(_git_path(root, config_name)))
        for info_name in ("info/attributes", "info/exclude", "info/sparse-checkout"):
            _hash_path_entry(config, f"INFO:{info_name}", _git_path(root, info_name))
        hooks = hashlib.sha256()
        _hash_hooks(hooks, root, inside)
        gitdir = hashlib.sha256()
        _own_gitdir(gitdir, git_dir, common)

        return {
            "head": head,
            "head_ref": head_ref,
            "dirty": bool(status),
            "files": files.hexdigest(),
            "index": hashlib.sha256(_git_bytes(root, "ls-files", "-s", "-z") + b"\0" + status).hexdigest(),
            "head_state": head_digest.hex(),
            "refs": refs.hexdigest(),
            "substitution": substitution.hexdigest(),
            "config": config.hexdigest(),
            "hooks": hooks.hexdigest(),
            "gitdir": gitdir.hexdigest(),
            "submodules": _submodule_digest(root, inside, 1).hex(),
        }


def changed_components(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Names of the components that differ, in a stable order, for the refusal text."""
    names = []
    for key, label in (("files", "files"), ("index", "index"), ("head_state", "HEAD"), ("head", "HEAD"),
                       ("refs", "root refs"), ("substitution", "object substitution"),
                       ("config", "config"), ("hooks", "hooks"), ("gitdir", "git-dir state"),
                       ("submodules", "submodules")):
        if before.get(key) != after.get(key) and label not in names:
            names.append(label)
    return names
