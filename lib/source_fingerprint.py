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

Structure (agy design review of #2227, adopted in rev 116/117):

* Bound git metadata must be PLAIN: regular files and real directories. A
  symlink, a FIFO or other special file, or an unreadable entry there refuses
  by name, with its remedy, instead of being bound by some per-location rule.
  Working-tree symlinks stay bound by their link text, as before.
* Every filesystem read goes through ONE primitive, ``_Tree``: a directory
  held open by descriptor, read beneath without following any link and never
  blocking. Nothing else in this module touches the filesystem; a test parses
  the module and fails on any such call outside ``_Tree``.
* Before git runs its untracked discovery (``status``, ``ls-files --others``),
  a pre-scan walks the same non-ignored directories git will and refuses a
  ``.git`` pointer that leaves the checkout, so git never follows one.
* Git runs with the checkout's own environment minus the variables that
  redirect it to another repository or file set (``_GIT_ENV_STRIP``): the
  configuration this checkout actually runs under is measured, and no ambient
  override changes which repository, index or object store that is.

Threat boundary, stated plainly: static traps planted before the run are
refused, and changes made during the run are detected afterwards. A concurrent
same-user process that swaps paths WHILE a git subprocess runs is NOT
defended: git takes pathnames. The one check kept around git is that each
submodule directory is the same directory (device and inode) after git ran as
before.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any, Callable, NamedTuple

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
#: What the MAIN checkout owns at the top of the common dir (the same state a
#: linked worktree keeps in its admin dir). Exact names only: an unknown name
#: there, such as config.worktree.backup, is shared or unknown and released in
#: both layouts (Codex #2227 single-PR pass 3).
_MAIN_OWNED_NAMES = frozenset({"index", "rebase-merge", "rebase-apply", "sequencer"})
_TEMP_SUFFIXES = (".lock", ".new")
#: config.worktree and its lock: bound by entry shape (its effective values are in ``config``).
#: git's built-in fsmonitor daemon state (a socket and a cookie directory), never bound.
_FSMONITOR_PREFIX = "fsmonitor--daemon"
_CONFIG_WORKTREE_NAMES = frozenset({"config.worktree", "config.worktree.lock"})
#: The environment git runs with (rev 117 ruling 6). Everything else, every
#: ``GIT_*`` override above all, is dropped; XDG_CONFIG_HOME stays because git
#: reads global config from it, and dropping it would change what is measured.
#: The variables stripped from git's environment (rev 120 overruled rev 117's
#: allowlist): each REDIRECTS git to another repository or file set, so with it
#: set the fingerprint would measure something other than this checkout. Every
#: other variable is kept - GIT_CONFIG_COUNT/KEY_n/VALUE_n, GIT_CONFIG_GLOBAL,
#: GIT_CONFIG_SYSTEM, LD_LIBRARY_PATH - because it is the configuration this
#: checkout runs under (effective config is bound). Both runners' own git uses
#: this same environment (_git_env), so the two never see different repositories.
_GIT_ENV_STRIP = frozenset({
    "GIT_DIR",                           # another repository's git dir
    "GIT_WORK_TREE",                     # another working tree
    "GIT_INDEX_FILE",                    # another index
    "GIT_OBJECT_DIRECTORY",              # another object store
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",  # extra object stores, unbound by info/alternates
    "GIT_COMMON_DIR",                    # another common dir (refs, config, hooks)
    "GIT_NAMESPACE",                     # another ref namespace
    "GIT_GRAFT_FILE",                    # another graft file, unbound by info/grafts
    "GIT_CONFIG",                        # the legacy single config file, replacing the repository's
    "GIT_CONFIG_PARAMETERS",             # git's internal -c channel, set by a parent git
    "GIT_DIFF_OPTS",                     # diff output options the runners parse
    "GIT_EXTERNAL_DIFF",                 # a program run for every diff
})


#: What the fingerprint binds, by component, with why. A test pins both tables
#: and that every key is documented in docs/scripts/claude-run.md and agy-run.md;
#: widening RELEASED is a reviewed change, never a quiet one.
BOUND: dict[str, str] = {
    "files": (
        "tracked entries, untracked non-ignored entries (and the working files of an untracked embedded "
        "repository, minus its .git), the non-ignored directory set, and the contents of an uninitialized "
        "submodule directory, read with the path-safe walker"
    ),
    "index": "the index (ls-files -s) and status",
    "head_state": "HEAD's commit, the symbolic ref git reports, the HEAD file's bytes, and that branch's value",
    "refs": "every root ref of this checkout (ORIG_HEAD, MERGE_HEAD and friends): its own operation state",
    "substitution": "refs/replace/* by value, objects/info/alternates and http-alternates, info/grafts, shallow",
    "config": (
        "effective local, worktree and command-scope config (GIT_CONFIG_COUNT/KEY_n/VALUE_n) with includes, "
        "as git evaluates it here, minus "
        "branch.<other>.*; the config files' shape; info/attributes, info/exclude and info/sparse-checkout"
    ),
    "hooks": (
        "the hooks directory git would run (rev-parse --git-path hooks) when it is inside the repository; "
        "a hook symlink by its link text plus the bytes it names in the working tree, or by its text alone "
        "when it names a plain sibling file in the same hooks directory"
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
        "locks, fsmonitor--daemon state, and a submodule's objects, refs, logs and FETCH_HEAD"
    ),
    "unknown common-dir names": (
        "a directory such as team-hooks/ git does not read unless configured; once core.hooksPath names it, "
        "it is this checkout's hooks directory and bound"
    ),
    "embedded .git": "an untracked embedded repository's own store (its working files stay bound)",
    "outside hooks directory": (
        "a core.hooksPath naming a directory outside the repository (a global ~/.githooks, a shared "
        "directory, /dev/null) is bound by its path only, never read"
    ),
}

#: What refuses instead of being bound, with the remedy each refusal names. A
#: test pins this table and that every key is in docs/scripts/claude-run.md.
REFUSES: dict[str, str] = {
    "not plain": (
        "a symlink, FIFO or other special file in bound git metadata (hooks, info files, config files, "
        "object substitution, root refs, this checkout's git-dir state): replace it with a regular file or a "
        "real directory, or remove it"
    ),
    "symlinked hook": (
        "a hook symlink whose link text is absolute, or lands outside the working tree or inside a git dir "
        "(other than a bare sibling name in the same hooks directory): "
        "point core.hooksPath at a tracked directory instead"
    ),
    "outside pointer": (
        "a .git file, .git symlink or commondir in the checkout that leads outside it: add that directory to "
        ".gitignore, or move its repository inside the checkout"
    ),
    "submodule unverified": (
        "a submodule git cannot confirm, or one whose git dir lies outside the repository: run "
        "git -C <path> status to see why, or deinitialize it"
    ),
    "submodule moved": "a submodule directory replaced while git ran: re-run once nothing else writes there",
    "unreadable": "an unreadable directory or file the fingerprint must read: make it readable, or ignore it",
    "git": (
        "git failed, timed out, or is older than 2.31: run git status in the checkout to see why, "
        "replace any FIFO git would read, or upgrade git"
    ),
}


class FingerprintRefused(Exception):
    """The checkout could not be fingerprinted safely; the run refuses."""


# The moved part-1 helpers raise ``Refused``; here it is this module's own type.
Refused = FingerprintRefused


class _Unreadable(FingerprintRefused):
    """An entry the fingerprint must read cannot be read (a refusal of its own kind)."""


def _refusal(problem: str, remedy: str, kind: type[FingerprintRefused] = FingerprintRefused) -> FingerprintRefused:
    """One refusal: what is wrong, then the remedy, on one line (rev 117). The only builder."""
    return kind(f"{problem}. Remedy: {remedy}")


_REMEDY_PLAIN = "replace it with a regular file or a real directory, or remove it, then re-run"
_REMEDY_HOOK = "point core.hooksPath at a tracked directory instead of symlinking hooks, then re-run"
_REMEDY_UNREADABLE = "make it readable, or add it to .gitignore, then re-run"
_REMEDY_GIT = "run git status in the source checkout to see the error, then re-run"
_REMEDY_RACE = "re-run once nothing else is writing to the source checkout"
_KIND_TEXT = {
    "link": "a symlink", "special": "a FIFO, socket or device", "ancestor-link": "reached through a symlink",
    "ancestor-notdir": "reached through a non-directory", "dir": "a directory", "file": "a file",
}


def _not_plain(component: str, where: str, kind: str, remedy: str = _REMEDY_PLAIN) -> FingerprintRefused:
    return _refusal(f"bound git metadata is not plain: {component} {where} is {_KIND_TEXT.get(kind, kind)}", remedy)


def _outside_pointer(where: str) -> FingerprintRefused:
    return _refusal(
        f"a .git pointer in the checkout leads outside it: {where}",
        "add that directory to .gitignore, or move its repository inside the checkout, then re-run",
    )


def _unverified_submodule(rel: str, why: str) -> FingerprintRefused:
    return _refusal(
        f"submodule {rel} could not be verified ({why})",
        f"run git -C {rel} status to see why, or git submodule deinit {rel}, then re-run",
    )


def _git_env() -> dict[str, str]:
    """This process's environment minus ``_GIT_ENV_STRIP``, with optional locks off."""
    env = {key: value for key, value in os.environ.items() if key not in _GIT_ENV_STRIP}
    env["GIT_OPTIONAL_LOCKS"] = "0"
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


#: Seconds one fingerprint git call may take before the run refuses (#2227).
#: Measured 2026-12-24: the slowest single call over a 150,000-file checkout was
#: 12.3 s with 16 competing CPU-bound processes (10.2 s with cold caches), and
#: 0.07 s on this repository. A FIFO where git expects a file (CHERRY_PICK_HEAD,
#: REVERT_HEAD, index, config, info/exclude, sequencer/todo, or a FIFO a
#: submodule's config include names) makes git itself wait forever; this bound
#: turns that into a refusal that names itself.
GIT_TIMEOUT_SECONDS = 120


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
        raise _refusal(
            f"git did not answer within {GIT_TIMEOUT_SECONDS} s (git {verb}); a slow host, or a FIFO "
            "where git expects a file in the source checkout",
            "replace the FIFO with a regular file, or re-run on a less loaded host",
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
        raise _refusal(f"git {_git_verb(['git', *args])} failed (exit {proc.returncode})", _REMEDY_GIT)
    return proc


def _git_bytes(root: Path, *args: str) -> bytes:
    return _run_git(root, args).stdout


def _git(root: Path, *args: str) -> str:
    return _git_bytes(root, *args).decode(errors="replace")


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
        raise _refusal("source checkout listed a non-canonical path", _REMEDY_GIT)
    return parts


def _join(rel: str, name: str) -> str:
    return f"{rel}/{name}" if rel else name


def _under(path: str, top: str) -> str | None:
    """``path`` relative to ``top`` ("" for ``top`` itself), lexically; None when outside."""
    top = top.rstrip("/") or "/"
    if path == top:
        return ""
    prefix = top if top.endswith("/") else top + "/"
    return path[len(prefix):] if path.startswith(prefix) else None


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
#: A directory that is only traversed, stat'ed or opened beneath: O_PATH needs
#: search permission alone, where O_RDONLY needs read (native review, #2227).
#: A symlink still fails with ENOTDIR. Where O_PATH is absent, _DIR_FLAGS.
_PATH_FLAGS = (
    os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) if hasattr(os, "O_PATH") else _DIR_FLAGS
)
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
_READ_CHUNK = 1 << 20


class _Peek(NamedTuple):
    """One entry as it stands: ``kind`` is absent, file, dir, link, special,
    ancestor-link or ancestor-notdir; ``data`` a file's leading bytes (when
    asked), a link's text, or the offending ancestor prefix; ``mode`` its mode."""

    kind: str
    data: bytes = b""
    mode: int = 0


class _Tree:
    """A directory held open by descriptor: the ONE way this module reads the filesystem.

    Every read below it walks one component at a time without following any
    link (O_NOFOLLOW), never opens a FIFO, socket or device, and reads a file
    only once fstat proves it is the regular file just looked at, so nothing
    blocks and nothing outside the tree is reached. ``keys`` are the absolute
    paths this tree answers for (as git named it, its realpath, and any alias
    proven to be the same directory); ``_locate`` maps git's answers onto them
    lexically, with no filesystem call. A test parses this module and fails on
    any filesystem call outside this class.
    """

    def __init__(self, fd: int, path: Path, label: str, keys: set[str]) -> None:
        self.fd = fd
        self.path = path
        self.label = label
        self.keys = keys

    # -- opening and identity -------------------------------------------------

    @classmethod
    def at(cls, path: Path, label: str) -> _Tree:
        """Open a directory the run trusts by location: the checkout root, or a git dir git named."""
        try:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            raise _refusal(f"the source checkout's {label} could not be opened", _REMEDY_UNREADABLE) from None
        return cls(fd, path, label, {os.path.normpath(str(path)), os.path.realpath(path)})

    def child(self, rel: str, label: str) -> _Tree:
        """A real directory beneath this one, opened without following any component."""
        parent, outcome, name, _depth = self._walk(_rel_components(rel))
        if parent is None or outcome != "ok":
            if parent is not None:
                os.close(parent)
            raise _refusal(f"the source checkout's {label} moved while it was fingerprinted", _REMEDY_RACE)
        try:
            fd = os.open(name, _DIR_FLAGS, dir_fd=parent)
        except OSError:
            raise _refusal(f"the source checkout's {label} moved while it was fingerprinted", _REMEDY_RACE) from None
        finally:
            os.close(parent)
        return _Tree(fd, self.path / rel, label, {os.path.normpath(os.path.join(key, rel)) for key in self.keys})

    def __enter__(self) -> _Tree:
        return self

    def __exit__(self, *_exc: object) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def where(self, rel: str) -> str:
        return f"{self.label} {rel}" if rel else self.label

    def key_for(self, rel: str) -> str:
        return os.path.normpath(os.path.join(str(self.path), rel)) if rel else os.path.normpath(str(self.path))

    def keys_for(self, rel: str) -> set[str]:
        return {os.path.normpath(os.path.join(key, rel)) if rel else key for key in self.keys}

    def same_as(self, path: Path) -> bool:
        """Whether ``path`` names this very directory now (device and inode)."""
        try:
            now = os.stat(path)
        except OSError:
            return False
        held = os.fstat(self.fd)
        return stat.S_ISDIR(now.st_mode) and (now.st_dev, now.st_ino) == (held.st_dev, held.st_ino)

    def alias(self, path: Path) -> None:
        """Also answer for ``path`` when it names this very directory (a symlinked ``.git``)."""
        if self.same_as(path):
            self.keys.add(os.path.normpath(str(path)))

    # -- walking --------------------------------------------------------------

    def _walk(self, parts: list[bytes]) -> tuple[int | None, str, bytes, int]:
        """Open each intermediate directory without following links.

        Returns ``(fd, outcome, name, depth)``, ``depth`` the index of ``name``
        in ``parts``. On ``ok`` the fd holds the final component ``name``. On
        ``ancestor-link`` or ``ancestor-notdir`` the ancestor ``name`` is a
        symlink or a non-directory and the fd is ITS parent: nothing beyond it
        is reached. On ``missing`` the fd is None. The caller closes the fd.
        """
        fd = os.dup(self.fd)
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
                        raise self._unreadable(os.fsdecode(b"/".join(parts[: depth + 1]))) from None
                    return fd, ("ancestor-link" if stat.S_ISLNK(st.st_mode) else "ancestor-notdir"), part, depth
                os.close(fd)
                raise self._unreadable(os.fsdecode(b"/".join(parts[: depth + 1]))) from None
            os.close(fd)
            fd = nxt
        return fd, "ok", parts[-1], len(parts) - 1

    def _unreadable(self, rel: str) -> FingerprintRefused:
        return _refusal(f"source checkout contains an unreadable entry: {self.where(rel)}", _REMEDY_UNREADABLE,
                        _Unreadable)

    def peek(self, rel: str, *, prefix: int | None = None) -> _Peek:
        """What ``rel`` is, never following, opening or blocking on anything but a proven regular file."""
        if not rel:
            return _Peek("dir", b"", os.fstat(self.fd).st_mode)
        parts = _rel_components(rel)
        fd, outcome, name, depth = self._walk(parts)
        if fd is None:
            return _Peek("absent")
        try:
            if outcome != "ok":
                return _Peek(outcome, b"/".join(parts[: depth + 1]))
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return _Peek("absent")
            except OSError:
                raise self._unreadable(rel) from None
            if stat.S_ISLNK(st.st_mode):
                try:
                    return _Peek("link", os.fsencode(os.readlink(name, dir_fd=fd)), st.st_mode)
                except OSError:
                    raise self._unreadable(rel) from None
            if stat.S_ISDIR(st.st_mode):
                return _Peek("dir", b"", st.st_mode)
            if not stat.S_ISREG(st.st_mode):
                return _Peek("special", b"", st.st_mode)
            if prefix is None:
                return _Peek("file", b"", st.st_mode)
            data = self._read_at(fd, name, st, rel, prefix=prefix)
            return _Peek("absent") if data is None else _Peek("file", data, st.st_mode)
        finally:
            os.close(fd)

    def _read_at(
        self, dir_fd: int, name: bytes, before: os.stat_result, rel: str, *, prefix: int | None = None,
        digest: Any = None,
    ) -> bytes | None:
        """Read the regular file ``name`` lstat()ed as ``before``: its first ``prefix``
        bytes, or with ``digest`` all of it streamed as one framed FILE field.
        None when it vanished; a swap for anything else refuses."""
        try:
            fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENXIO, errno.EISDIR, errno.ENOTDIR):
                raise _refusal(f"source checkout file was replaced while it was read: {self.where(rel)}",
                               _REMEDY_RACE) from None
            raise self._unreadable(rel) from None
        try:
            after = os.fstat(fd)
            if not stat.S_ISREG(after.st_mode) or (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino):
                raise _refusal(f"source checkout file was replaced while it was read: {self.where(rel)}",
                               _REMEDY_RACE)
            if digest is not None:
                # The same bytes _frame(b"FILE", data) would hash, streamed: the
                # length comes from fstat and must match what was read.
                digest.update(len(b"FILE").to_bytes(8, "big") + b"FILE")
                digest.update(after.st_size.to_bytes(8, "big"))
                seen = 0
                while True:
                    chunk = os.read(fd, _READ_CHUNK)
                    if not chunk:
                        break
                    seen += len(chunk)
                    if seen > after.st_size:
                        break
                    digest.update(chunk)
                if seen != after.st_size:
                    raise _refusal(f"source checkout file changed size while it was read: {self.where(rel)}",
                                   _REMEDY_RACE)
                return b""
            chunks: list[bytes] = []
            total = 0
            while prefix is None or total < prefix:
                chunk = os.read(fd, _READ_CHUNK if prefix is None else min(_READ_CHUNK, prefix - total))
                if not chunk:
                    break
                total += len(chunk)
                chunks.append(chunk)
            return b"".join(chunks)
        except OSError:
            raise self._unreadable(rel) from None
        finally:
            os.close(fd)

    def _stream(self, digest: Any, rel: str) -> None:
        """Hash a regular file's bytes, streamed (no size cap); it must still be one."""
        fd, outcome, name, _depth = self._walk(_rel_components(rel))
        if fd is None or outcome != "ok":
            if fd is not None:
                os.close(fd)
            raise _refusal(f"source checkout file was replaced while it was read: {self.where(rel)}", _REMEDY_RACE)
        try:
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError:
                raise _refusal(f"source checkout file was replaced while it was read: {self.where(rel)}",
                               _REMEDY_RACE) from None
            if not stat.S_ISREG(st.st_mode) or self._read_at(fd, name, st, rel, digest=digest) is None:
                raise _refusal(f"source checkout file was replaced while it was read: {self.where(rel)}",
                               _REMEDY_RACE)
        finally:
            os.close(fd)

    def listing(self, rel: str, *, lenient: bool = False) -> list[tuple[str, str]] | None:
        """The entries of the directory ``rel`` as ``(name, kind)``: D directory, L
        link, F regular file, S anything else; links are never followed. With
        ``lenient``, a ``rel`` that is no longer a real directory gives None."""
        if rel:
            parent, outcome, name, _depth = self._walk(_rel_components(rel))
            if parent is None or outcome != "ok":
                if parent is not None:
                    os.close(parent)
                if lenient:
                    return None
                raise self._unreadable(rel)
            try:
                dir_fd = os.open(name, _DIR_FLAGS, dir_fd=parent)
            except OSError as exc:
                if lenient and (isinstance(exc, FileNotFoundError) or exc.errno in (errno.ELOOP, errno.ENOTDIR)):
                    return None
                raise self._unreadable(rel) from None
            finally:
                os.close(parent)
        else:
            dir_fd = os.dup(self.fd)
        try:
            rows: list[tuple[str, str]] = []
            try:
                for entry in sorted(os.scandir(dir_fd), key=lambda e: e.name):
                    if entry.is_symlink():
                        kind = "L"
                    elif entry.is_dir(follow_symlinks=False):
                        kind = "D"
                    elif entry.is_file(follow_symlinks=False):
                        kind = "F"
                    else:
                        kind = "S"
                    rows.append((entry.name, kind))
            except OSError:
                raise self._unreadable(rel) from None
            return rows
        finally:
            os.close(dir_fd)

    # -- bound git metadata: plain only ----------------------------------------

    def plain(
        self, digest: Any, tag: str, rel: str, component: str, *,
        skip: Callable[[str], bool] | None = None,
        on_link: Callable[[str, bytes], None] | None = None,
        remedy: str = _REMEDY_PLAIN,
    ) -> None:
        """Hash bound metadata at ``rel``: absent, a regular file (mode and bytes,
        streamed), or a real directory (recursively). Anything else refuses by
        name; ``on_link(rel, text)`` may instead take a symlink below the top.
        ``skip(sub)`` prunes an entry, ``sub`` relative to ``rel``."""
        pending: list[tuple[str, str]] = [(rel, "")]
        while pending:
            cur, sub = pending.pop()
            label = os.fsencode(f"{tag}:{sub}" if sub else tag)
            found = self.peek(cur)
            if found.kind == "absent":
                _frame(digest, label, b"ABSENT")
                continue
            if found.kind == "link" and sub and on_link is not None:
                _frame(digest, label, b"LINK")
                on_link(cur, found.data)
                continue
            if found.kind not in ("file", "dir"):
                raise _not_plain(component, self.where(cur), found.kind, remedy)
            _frame(digest, label, f"{found.kind}:{stat.S_IMODE(found.mode):o}".encode())
            if found.kind == "file":
                self._stream(digest, cur)
                continue
            entries = self.listing(cur) or []
            for name, _kind in reversed(entries):
                child = _join(sub, name)
                if skip is not None and skip(child):
                    continue
                pending.append((_join(cur, name), child))

    def read_plain(self, rel: str, component: str, *, limit: int) -> bytes | None:
        """A bound metadata file's bytes (at most ``limit``); None when absent."""
        found = self.peek(rel, prefix=limit + 1)
        if found.kind == "absent":
            return None
        if found.kind != "file":
            raise _not_plain(component, self.where(rel), found.kind)
        if len(found.data) > limit:
            raise _refusal(f"{component} {self.where(rel)} is larger than {limit} bytes", _REMEDY_PLAIN)
        return found.data

    def shape(self, rel: str, component: str) -> bytes:
        """A bound metadata entry's kind and mode, never its bytes; anything but plain refuses."""
        found = self.peek(rel)
        if found.kind == "absent":
            return b"absent"
        if found.kind not in ("file", "dir"):
            raise _not_plain(component, self.where(rel), found.kind)
        return f"{found.kind}:{stat.S_IMODE(found.mode):o}".encode()

    # -- the working tree: links by text --------------------------------------

    def worktree_entry(self, digest: Any, label: str, rel: str | bytes, seen: set[bytes] | None = None) -> None:
        """Fingerprint a working-tree entry: type, mode, and bytes or link text (#2227).

        A symlinked or non-directory ancestor is recorded by its full prefix (so
        ``a/a/file`` tells the outer ``a`` from the inner one) and hashed as the
        entry it is, once per ``seen`` set; the walk stops there, so no byte
        outside the checkout reaches the digest. A FIFO, socket or device is
        recorded by type and mode and never opened.
        """
        _frame(digest, b"ENTRY", label.encode("utf-8", errors="surrogateescape"))
        parts = _rel_components(rel)
        fd, outcome, name, depth = self._walk(parts)
        if fd is None:
            _frame(digest, b"MISSING", b"")
            return
        rel_text = os.fsdecode(b"/".join(parts))
        try:
            if outcome != "ok":
                prefix = b"/".join(parts[: depth + 1])
                _frame(digest, outcome.upper().encode(), prefix)
                if seen is not None:
                    if prefix in seen:
                        _frame(digest, b"SEEN", b"")  # hashed in full at its first descendant
                        return
                    seen.add(prefix)
                rel_text = os.fsdecode(prefix)
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                _frame(digest, b"MISSING", b"")
                return
            except OSError:
                raise self._unreadable(rel_text) from None
            _frame(digest, b"MODE", str(st.st_mode).encode())
            if stat.S_ISLNK(st.st_mode):
                try:
                    _frame(digest, b"LINK", os.fsencode(os.readlink(name, dir_fd=fd)))
                except OSError:
                    raise self._unreadable(rel_text) from None
            elif stat.S_ISREG(st.st_mode):
                if self._read_at(fd, name, st, rel_text, digest=digest) is None:
                    raise _refusal(f"source checkout file was replaced while it was read: {rel_text}", _REMEDY_RACE)
            elif stat.S_ISDIR(st.st_mode):
                _frame(digest, b"DIR", b"")
            else:
                _frame(digest, b"OTHER", b"")  # FIFO, socket or device: type and mode only, never opened
        finally:
            os.close(fd)

    def worktree_entries(self, rel: str) -> list[str]:
        """Every entry below ``rel`` except any ``.git``; links listed, never followed."""
        found: list[str] = []
        pending = [rel]
        while pending:
            dir_rel = pending.pop()
            entries = self.listing(dir_rel, lenient=True)
            if entries is None:
                continue  # changed mid-walk: hashed as whatever it now is
            for name, kind in entries:
                if name == ".git":
                    continue
                entry_rel = _join(dir_rel, name)
                found.append(entry_rel)
                if kind == "D":
                    pending.append(entry_rel)
        return sorted(found)


def _locate(trees: tuple[_Tree, ...], path: str | Path) -> tuple[_Tree, str] | None:
    """The held tree nearest above ``path`` and the path below it, decided lexically."""
    norm = os.path.normpath(str(path))
    best: tuple[int, _Tree, str] | None = None
    for tree in trees:
        for key in tree.keys:
            rel = _under(norm, key)
            if rel is not None and (best is None or len(key) > best[0]):
                best = (len(key), tree, rel)
    return None if best is None else (best[1], best[2])


class _Checkout:
    """One checkout (the reviewed one, or a submodule), established before git's discovery runs."""

    def __init__(self, path: Path, root: _Tree, git: _Tree, common: _Tree, trees: tuple[_Tree, ...]) -> None:
        self.path = path
        self.root = root
        self.git = git
        self.common = common
        self.trees = trees
        self.dirs: list[str] = []
        self.nested: list[str] = []
        self.own_worktrees: set[str] = set()
        self.uninitialized: list[str] = []
        self.submodules: list[tuple[str, _Checkout]] = []

    def metadata(self, name: str, component: str) -> tuple[_Tree, str]:
        """Where git keeps ``name`` for this checkout, as a held tree; outside the repository refuses."""
        path = _git_path(self.path, name)
        found = _locate(self.trees, path)
        if found is None:
            raise _refusal(f"git keeps {component} {name} outside the repository", _REMEDY_PLAIN)
        return found


# --- git's answers -----------------------------------------------------------


def _git_path(root: Path, name: str) -> Path:
    """Where git keeps ``name`` for this checkout, as git spells it (relative answers joined lexically)."""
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
        raise _refusal("this git cannot report absolute git paths (rev-parse --path-format needs git 2.31+)",
                       "upgrade git to 2.31 or later")
    return git_dir, Path(os.fsdecode(raw))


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
        raise _refusal("git check-ignore failed during source checkout observation", _REMEDY_GIT)
    return {os.fsdecode(p).removeprefix("./").rstrip("/") for p in proc.stdout.split(b"\0") if p}


def _scoped_config(root: Path, own_branch: str | None) -> bytes:
    """This checkout's effective local and worktree config, as git evaluates it here.

    Includes (conditional ones too) are evaluated in this checkout's context.
    ``branch.<other>.*`` is released: it steers another branch, never this
    checkout's next command. The command scope is config supplied by the
    environment the fingerprint keeps (``GIT_CONFIG_COUNT``/``KEY_n``/``VALUE_n``,
    rev 120), so it is the configuration this checkout runs under and bound.
    System and global files are outside the repository and released (a global
    core.hooksPath still moves the hooks directory, which ``hooks`` binds by path).
    A git without ``--show-scope`` (before 2.26) fails closed.
    """
    proc = _run_git(root, ("config", "--list", "--null", "--includes", "--show-scope"), ok=(0, 1, 129))
    if proc.returncode == 129:
        raise _refusal("this git cannot report config scopes (git config --show-scope needs git 2.26+)",
                       "upgrade git to 2.31 or later")
    fields = proc.stdout.split(b"\0")
    kept: list[bytes] = []
    for scope, entry in zip(fields[0::2], fields[1::2]):
        if scope not in (b"local", b"worktree", b"command"):
            continue
        key = entry.partition(b"\n")[0].decode("utf-8", errors="surrogateescape")
        if key.startswith("branch.") and key.count(".") >= 2:
            branch = key[len("branch."):key.rindex(".")]
            if branch != own_branch:
                continue
        kept.append(scope + b"\0" + entry)
    return b"\0".join(kept)


# --- the pre-scan: what git's discovery will touch, before it runs ------------


def _probe_gitdir(trees: tuple[_Tree, ...], tree: _Tree, rel: str) -> bool:
    """Whether the directory at ``rel`` is a git dir as git's ``is_git_directory`` sees it.

    ``HEAD`` is a regular file holding a symbolic ref under ``refs/`` or an
    object name, and ``objects/`` and ``refs/`` are directories in the common
    dir (``commondir`` honoured). Git follows a link anywhere in that, so a link
    refuses here; a ``commondir`` leading outside the held trees refuses too.
    """
    head = tree.peek(_join(rel, "HEAD"), prefix=512)
    if head.kind in ("link", "ancestor-link"):
        raise _outside_pointer(tree.where(_join(rel, "HEAD")))
    if head.kind == "special":
        raise _not_plain("files", tree.where(_join(rel, "HEAD")), head.kind)
    if head.kind != "file":
        return False
    text = head.data.strip()
    if text.startswith(b"ref: "):
        if not text[5:].startswith(b"refs/"):
            return False
    elif not (len(text) in (40, 64) and all(c in b"0123456789abcdef" for c in text)):
        return False
    common, common_rel = tree, rel
    pointer = tree.peek(_join(rel, "commondir"), prefix=4097)
    if pointer.kind in ("link", "ancestor-link"):
        raise _outside_pointer(tree.where(_join(rel, "commondir")))
    if pointer.kind == "special":
        raise _not_plain("files", tree.where(_join(rel, "commondir")), pointer.kind)
    if pointer.kind == "file":
        target = pointer.data.rstrip(b"\n")
        if not target or len(pointer.data) > 4096 or b"\0" in target or b"\n" in target:
            return False
        found = _locate(trees, os.path.join(tree.key_for(rel), os.fsdecode(target)))
        if found is None:
            raise _outside_pointer(tree.where(_join(rel, "commondir")))
        common, common_rel = found
    for name in ("objects", "refs"):
        kind = common.peek(_join(common_rel, name)).kind
        if kind in ("link", "ancestor-link"):
            raise _outside_pointer(common.where(_join(common_rel, name)))
        if kind != "dir":
            return False
    return True


def _gitdir_pointer(data: bytes) -> bytes | None:
    """The target of a ``.git`` file's single ``gitdir:`` line, or None when git would not read it as one."""
    if len(data) > 4096 or not data.startswith(b"gitdir: "):
        return None
    lines = data.splitlines()
    if len(lines) != 1:
        return None
    target = lines[0][len(b"gitdir: "):]  # exact: a trailing space is part of the path
    return target if target and b"\0" not in target else None


def _is_own_worktree(checkout: _Checkout, rel: str, admin: str) -> bool:
    """Whether ``rel`` is a linked worktree of THIS repository: git's own two-way
    link (``<rel>/.git`` names ``<common>/worktrees/<id>``, whose ``gitdir`` names
    ``<rel>/.git`` back; git 2.48+ may write the back link relative)."""
    parts = admin.split("/")
    if len(parts) != 2 or parts[0] != "worktrees":
        return False
    back = checkout.common.peek(_join(admin, "gitdir"), prefix=4097)
    if back.kind != "file" or not back.data.strip():
        return False
    named = os.path.normpath(os.path.join(checkout.common.key_for(admin), os.fsdecode(back.data.strip())))
    return named in checkout.root.keys_for(_join(rel, ".git"))


def _classify_dir(checkout: _Checkout, rel: str) -> str:
    """What git's discovery makes of the directory ``rel``: none, repo or own (worktree).

    A ``.git`` symlink, or a ``.git`` file whose pointer leaves the checkout and
    its git dirs, refuses: git would follow it (rev 117 ruling 5).
    """
    root = checkout.root
    dotgit = root.peek(_join(rel, ".git"), prefix=4097)
    where = _join(rel, ".git")
    if dotgit.kind in ("absent", "ancestor-link", "ancestor-notdir"):
        return "none"
    if dotgit.kind == "link":
        raise _outside_pointer(where)
    if dotgit.kind == "special":
        raise _not_plain("files", root.where(where), dotgit.kind)
    if dotgit.kind == "dir":
        return "repo" if _probe_gitdir(checkout.trees, root, where) else "none"
    target = _gitdir_pointer(dotgit.data)
    if target is None:
        return "none"
    found = _locate(checkout.trees, os.path.join(root.key_for(rel), os.fsdecode(target)))
    if found is None:
        raise _outside_pointer(where)
    tree, tree_rel = found
    if tree is checkout.common and _is_own_worktree(checkout, rel, tree_rel):
        return "own"
    return "repo" if _probe_gitdir(checkout.trees, tree, tree_rel) else "none"


def _prescan(checkout: _Checkout, gitlinks: set[str], *, strict: bool) -> None:
    """Walk every non-ignored directory git's untracked discovery will, one check-ignore per depth.

    A symlink is never entered (it is bound by its link text as the entry git
    lists). A nested repository or own linked worktree is not entered, as git
    does not enter it; an ignored directory is not entered either. In the
    reviewed checkout an unreadable directory refuses (#2061: its files are
    bound). In a submodule, bound by its status rather than its bytes, one is
    skipped: git cannot follow a pointer it cannot read either (#2061 P3-F3).
    """
    frontier = [""]
    while frontier:
        candidates: list[str] = []
        for parent in frontier:
            try:
                entries = checkout.root.listing(parent, lenient=True) or []
            except _Unreadable:
                if strict:
                    raise
                continue
            for name, kind in entries:
                if kind != "D" or (not parent and name == ".git"):
                    continue
                rel = _join(parent, name)
                if rel not in gitlinks:
                    candidates.append(rel)
        ignored = _ignored_rel_paths(checkout.path, candidates)
        frontier = []
        for rel in candidates:
            if rel in ignored:
                continue
            try:
                kind = _classify_dir(checkout, rel)
            except _Unreadable:
                if strict:
                    raise
                continue
            if kind == "none":
                frontier.append(rel)
                continue
            checkout.nested.append(rel)
            if kind == "own":
                checkout.own_worktrees.add(rel)
        checkout.dirs.extend(frontier)
    checkout.dirs.sort()


def _prepare(path: Path, root: _Tree, outer: tuple[_Tree, ...], stack: contextlib.ExitStack, depth: int) -> _Checkout:
    """Open one checkout's trees, verify its submodules and pre-scan it, all before git's discovery runs."""
    git_dir, common_dir = _git_dirs(path)
    if outer and (_locate(outer + (root,), git_dir) is None or _locate(outer + (root,), common_dir) is None):
        raise _unverified_submodule(root.label.removeprefix("submodule "), "its git dir lies outside the repository")
    prefix = f"{root.label} " if outer else ""
    git = stack.enter_context(_Tree.at(git_dir, f"{prefix}git dir"))
    common = git
    if os.path.normpath(str(common_dir)) not in git.keys:
        common = stack.enter_context(_Tree.at(common_dir, f"{prefix}common dir"))
    if root.peek(".git").kind == "link":  # a symlinked .git: bound by its link text, git's answer is the handle
        git.alias(path / ".git")
    checkout = _Checkout(path, root, git, common, (root, git, common, *outer))
    gitlinks = _gitlink_paths(path)
    for rel in sorted(gitlinks):
        _prepare_submodule(checkout, rel, stack, depth)
    _prescan(checkout, gitlinks, strict=not outer)
    return checkout


def _prepare_submodule(checkout: _Checkout, rel: str, stack: contextlib.ExitStack, depth: int) -> None:
    root = checkout.root
    found = root.peek(rel)
    if found.kind == "ancestor-link":
        raise _unverified_submodule(rel, "it is reached through a symlink")
    if found.kind != "dir":
        return  # absent, a file or a link: git does not enter it; its TRACKED entry is bound
    dotgit = root.peek(_join(rel, ".git"), prefix=4097)
    if dotgit.kind == "absent":
        checkout.uninitialized.append(rel)  # bound with the working-tree walker (rev 117 ruling 7)
        return
    if dotgit.kind == "file":
        target = _gitdir_pointer(dotgit.data)
        if target is None:
            raise _unverified_submodule(rel, "its .git file is not a gitdir pointer")
        if _locate(checkout.trees, os.path.join(root.key_for(rel), os.fsdecode(target))) is None:
            raise _outside_pointer(_join(rel, ".git"))
    elif dotgit.kind == "link":
        raise _outside_pointer(_join(rel, ".git"))
    elif dotgit.kind != "dir":
        raise _not_plain("submodules", root.where(_join(rel, ".git")), dotgit.kind)
    if depth >= _SUBMODULE_DEPTH:
        raise _refusal("submodules nest deeper than the fingerprint follows", "flatten the submodule nesting")
    sub_tree = stack.enter_context(root.child(rel, f"submodule {rel}"))
    proc = _run_git(checkout.path / rel, ("rev-parse", "--show-toplevel"), ok=(0, 128))
    top = os.path.normpath(os.fsdecode(proc.stdout.removesuffix(b"\n")))
    if proc.returncode != 0 or top not in sub_tree.keys:
        raise _unverified_submodule(rel, "git does not report it as its own top level")
    checkout.submodules.append((rel, _prepare(checkout.path / rel, sub_tree, checkout.trees, stack, depth + 1)))


def _non_ignored_worktree_dirs(root: Path) -> list[str]:
    """Every non-ignored directory of the checkout, as the pre-scan walks it (#2196)."""
    with contextlib.ExitStack() as stack:
        tree = stack.enter_context(_Tree.at(root, "checkout"))
        return list(_prepare(root, tree, (), stack, 1).dirs)


def _verify_unmoved(checkout: _Checkout) -> None:
    """Each submodule directory is still the directory git was pointed at (device and inode)."""
    for rel, sub in checkout.submodules:
        if not sub.root.same_as(checkout.path / rel):
            raise _refusal(f"submodule {rel} changed while git ran", _REMEDY_RACE)
        _verify_unmoved(sub)


# --- the components ------------------------------------------------------------


def _head_state(checkout: _Checkout) -> tuple[str, str, str | None, bytes]:
    root = checkout.path
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
    proc = _run_git(root, ("symbolic-ref", "-q", "HEAD"), ok=(0, 1))
    # Only the line terminator: a branch name may end in other whitespace (U+00A0).
    head_ref = os.fsdecode(proc.stdout.removesuffix(b"\n"))
    own_branch = head_ref[len("refs/heads/"):] if head_ref.startswith("refs/heads/") else None
    digest = hashlib.sha256()
    _frame(digest, b"COMMIT", head.encode())
    _frame(digest, b"SYMREF", os.fsencode(head_ref))
    head_file = checkout.git.read_plain("HEAD", "head_state", limit=4096)
    _frame(digest, b"HEAD_FILE", b"absent" if head_file is None else b"file\0" + head_file)
    if head_ref:
        _frame(digest, b"BRANCH", _git_bytes(root, "for-each-ref", "--format=%(objectname)", head_ref))
    return head, head_ref, own_branch, digest.digest()


def _config(digest: Any, checkout: _Checkout, own_branch: str | None) -> None:
    """Effective config, the config files' shape (never their bytes, whose released keys
    are filtered), and the info files git reads for this checkout."""
    _frame(digest, b"CONFIG", _scoped_config(checkout.path, own_branch))
    for name in ("config", "config.worktree"):
        tree, rel = checkout.metadata(name, "config")
        _frame(digest, os.fsencode(f"CONFIG_FILE:{name}"), tree.shape(rel, "config"))
    for name in ("info/attributes", "info/exclude", "info/sparse-checkout"):
        tree, rel = checkout.metadata(name, "config")
        tree.plain(digest, f"INFO:{name}", rel, "config")


def _hooks(digest: Any, checkout: _Checkout) -> None:
    """The hooks directory git would run for this checkout, asked of git.

    ``--git-path hooks`` honours core.hooksPath, a relative hooksPath and
    worktree config. Outside the repository it is released, bound by its path
    only (rev 117 ruling 2). Inside, it must be plain, with one exception (ruling
    1): a hook symlink whose link text, joined lexically to its directory, lands
    in the working tree and in no git dir is bound by that text plus the plain
    bytes it names there. And (rev 120) a dispatcher layout: a hook symlink whose
    text is a bare sibling name in the same hooks directory is bound by its text,
    its target being a plain file this listing already binds. Any other hook
    symlink refuses.
    """
    hooks = _git_path(checkout.path, "hooks")
    _frame(digest, b"HOOKS_DIR", os.fsencode(str(hooks)))
    found = _locate(checkout.trees, hooks)
    if found is None:
        _frame(digest, b"HOOKS_RELEASED", b"outside the repository")
        return
    tree, rel = found
    git_keys = checkout.git.keys | checkout.common.keys | checkout.root.keys_for(".git")

    def on_link(link_rel: str, text: bytes) -> None:
        where = tree.where(link_rel)
        name = os.fsdecode(text)
        if (os.path.dirname(link_rel) == rel and name not in ("", ".", "..") and "/" not in name
                and "\0" not in name):
            # A bare sibling name: the target must be a plain file in this same
            # directory, which tree.plain binds by its bytes as its own entry.
            if tree.peek(os.path.join(rel, name) if rel else name).kind != "file":
                raise _not_plain("hooks", where, "link", _REMEDY_HOOK)
            _frame(digest, b"HOOK_SIBLING_LINK", os.fsencode(link_rel) + b"\0" + text)
            return
        if os.path.isabs(name):
            raise _not_plain("hooks", where, "link", _REMEDY_HOOK)
        lexical = os.path.normpath(os.path.join(os.path.dirname(tree.key_for(link_rel)), os.fsdecode(text)))
        in_tree = _locate((checkout.root,), lexical)
        if in_tree is None or not in_tree[1] or any(_under(lexical, key) is not None for key in git_keys):
            raise _not_plain("hooks", where, "link", _REMEDY_HOOK)
        _frame(digest, b"HOOK_LINK", text)
        checkout.root.plain(digest, f"HOOK_TARGET:{link_rel}", in_tree[1], "hooks", remedy=_REMEDY_HOOK)

    tree.plain(digest, "HOOKS", rel, "hooks", on_link=on_link, remedy=_REMEDY_HOOK)


def _substitution(digest: Any, checkout: _Checkout) -> None:
    """What substitutes objects or history, so changes the reviewed base..HEAD diff."""
    _frame(digest, b"REPLACE", _git_bytes(checkout.path, "for-each-ref", "--format=%(objectname) %(refname)",
                                          "refs/replace/"))
    for name in ("objects/info/alternates", "objects/info/http-alternates", "info/grafts", "shallow"):
        tree, rel = checkout.metadata(name, "substitution")
        tree.plain(digest, f"SUBST:{name}", rel, "substitution")


def _refs(digest: Any, checkout: _Checkout) -> None:
    """Every root ref of this checkout by stored value, streamed, under either ref
    backend; under reftable also every name ``for-each-ref --include-root-refs``
    lists (git 2.46+). Then the per-worktree refs, by value and as files."""
    root = checkout.path
    if _git(root, "rev-parse", "--show-ref-format").strip() == "reftable":
        proc = _run_git(root, ("for-each-ref", "--include-root-refs", "--format=%(refname) %(objectname)"),
                        ok=(0, 1, 129))
        if proc.returncode != 0:
            raise _refusal("this git cannot list root refs exactly on a reftable repository",
                           "upgrade git to 2.46 or later")
        for line in sorted(proc.stdout.splitlines()):
            ref, _sep, oid = line.partition(b" ")
            if b"/" not in ref:
                _frame(digest, b"REFTABLE:" + ref, oid)
    # The raw all-caps files too, whatever the ref backend: operation state such
    # as MERGE_MSG, SQUASH_MSG or a multi-line FETCH_HEAD stays a file under
    # reftable (Codex #2227 single-PR pass 1).
    for name, kind in checkout.git.listing("") or []:
        if _ROOT_REF_RE.match(name) and kind != "D":
            checkout.git.plain(digest, f"ROOT_REF:{name}", name, "refs")
    _frame(digest, b"PER_WORKTREE_REFS", _git_bytes(
        root, "for-each-ref", "--format=%(objectname) %(refname)", *(f"{d}/" for d in _PER_WORKTREE_REF_DIRS)))
    for ref_dir in _PER_WORKTREE_REF_DIRS:
        tree, rel = checkout.metadata(ref_dir, "refs")
        tree.plain(digest, f"REFS:{ref_dir}", rel, "refs")


def _main_owned(name: str) -> bool:
    if name.startswith("sharedindex."):
        return True
    return any(name == base or name in (base + suffix for suffix in _TEMP_SUFFIXES) for base in _MAIN_OWNED_NAMES)


def _own_gitdir(digest: Any, checkout: _Checkout) -> None:
    """This checkout's own git-dir state: config.worktree, rebase and sequencer state, index.

    A linked worktree owns its admin dir, minus reflogs, reftable bookkeeping
    and ``modules/`` (its submodules' stores: the ``submodules`` component binds
    what a submodule owns). The main checkout owns ``_MAIN_OWNED_NAMES`` (with
    their locks and split-index files) at the top of the common dir; every other
    name there is shared or unknown and released. Root refs are in ``refs``;
    config.worktree is bound by shape (its effective values are in ``config``).
    """
    def released(sub: str) -> bool:
        return sub.split("/", 1)[0] in ("logs", "reftable", "modules")

    def linked_released(sub: str) -> bool:
        # git's fsmonitor daemon keeps a socket and a cookie dir in each worktree's
        # git dir; the main layout releases them as unowned names, so this one does too.
        return released(sub) or sub.split("/", 1)[0].startswith(_FSMONITOR_PREFIX)

    if checkout.git is not checkout.common:
        checkout.git.plain(digest, "GITDIR", "", "gitdir", skip=lambda sub: linked_released(sub)
                           or sub in _CONFIG_WORKTREE_NAMES or _ROOT_REF_RE.match(sub) is not None)
        for name in sorted(_CONFIG_WORKTREE_NAMES):
            _frame(digest, f"SHAPE:{name}".encode(), checkout.git.shape(name, "gitdir"))
        return
    for name, _kind in checkout.common.listing("") or []:
        if name in _CONFIG_WORKTREE_NAMES:
            _frame(digest, f"SHAPE:{name}".encode(), checkout.common.shape(name, "gitdir"))
        elif _main_owned(name) and not _ROOT_REF_RE.match(name):
            checkout.common.plain(digest, f"OWN:{name}", name, "gitdir", skip=released)


def _files(digest: Any, checkout: _Checkout) -> None:
    root = checkout.root
    path = checkout.path
    seen: set[bytes] = set()
    # The root's own metadata through its fd: opening its parent would need read
    # permission there, where search permission is enough (Codex #2227 pass 2).
    _frame(digest, b"ENTRY", b"DIR:.")
    _frame(digest, b"MODE", str(root.peek("").mode).encode())
    _frame(digest, b"DIR", b"")
    root.worktree_entry(digest, "GIT_ENTRY:.git", ".git")
    for rel_b in _git_bytes(path, "ls-files", "-z").split(b"\0"):
        if rel_b:
            root.worktree_entry(digest, f"TRACKED:{os.fsdecode(rel_b)}", rel_b, seen)
    embedded: set[str] = set()
    for rel_b in _git_bytes(path, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if rel_b:
            root.worktree_entry(digest, f"UNTRACKED:{os.fsdecode(rel_b)}", rel_b, seen)
            rel_dir = os.fsdecode(rel_b.rstrip(b"/"))
            if rel_b.endswith(b"/") and rel_dir not in checkout.own_worktrees:
                # git lists an untracked embedded repository as ONE entry, but its
                # files are this checkout's working tree (rev 101); its .git is released.
                for entry in root.worktree_entries(rel_dir):
                    root.worktree_entry(digest, f"EMBEDDED:{entry}", entry, seen)
                embedded.add(rel_dir)
    for rel_dir in checkout.dirs:
        root.worktree_entry(digest, f"DIR:{rel_dir}", rel_dir, seen)
    for rel_dir in checkout.nested:
        # A nested repository git did not list as untracked (the outer repository
        # tracks files in it): its working tree is still this checkout's files.
        # A linked sibling worktree stays released.
        if rel_dir in embedded or rel_dir in checkout.own_worktrees:
            continue
        root.worktree_entry(digest, f"NESTED_DIR:{rel_dir}", rel_dir, seen)
        for entry in root.worktree_entries(rel_dir):
            root.worktree_entry(digest, f"EMBEDDED:{entry}", entry, seen)


def _submodule_digest(checkout: _Checkout) -> bytes:
    digest = hashlib.sha256()
    for rel in checkout.uninitialized:
        # An uninitialized submodule's directory is working tree git's discovery
        # never lists: bound with the working-tree walker (rev 117 ruling 7).
        checkout.root.worktree_entry(digest, f"UNINITIALIZED:{rel}", rel)
        for entry in checkout.root.worktree_entries(rel):
            checkout.root.worktree_entry(digest, f"UNINITIALIZED:{entry}", entry)
    for rel, sub in checkout.submodules:
        _frame(digest, b"SUBMODULE", os.fsencode(rel))
        _frame(digest, b"SUB_GIT_DIRS", os.fsencode(f"{sub.git.path}\0{sub.common.path}"))
        head, head_ref, own_branch, _ = _head_state(sub)
        _frame(digest, b"SUB_HEAD", os.fsencode(f"{head} {head_ref}"))
        _frame(digest, b"SUB_STATUS", _git_bytes(sub.path, "status", "--porcelain=v1", "-z", "--untracked-files=all"))
        _config(digest, sub, own_branch)
        _hooks(digest, sub)
        _substitution(digest, sub)
        _frame(digest, b"SUB_NESTED", _submodule_digest(sub))
    return digest.digest()


def source_fingerprint(root: Path) -> dict[str, Any]:
    """Fingerprint what this review owns (design B); see the module docstring."""
    with contextlib.ExitStack() as stack:
        root_tree = stack.enter_context(_Tree.at(root, "checkout"))
        # Everything git's discovery will touch is established first (rev 117 ruling 5).
        checkout = _prepare(root, root_tree, (), stack, 1)
        head, head_ref, own_branch, head_digest = _head_state(checkout)
        status = _git_bytes(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")

        files = hashlib.sha256()
        _files(files, checkout)
        refs = hashlib.sha256()
        _refs(refs, checkout)
        substitution = hashlib.sha256()
        _substitution(substitution, checkout)
        config = hashlib.sha256()
        _config(config, checkout, own_branch)
        hooks = hashlib.sha256()
        _hooks(hooks, checkout)
        gitdir = hashlib.sha256()
        _own_gitdir(gitdir, checkout)
        submodules = _submodule_digest(checkout).hex()
        index = hashlib.sha256(_git_bytes(root, "ls-files", "-s", "-z") + b"\0" + status).hexdigest()
        _verify_unmoved(checkout)

        return {
            "head": head,
            "head_ref": head_ref,
            "dirty": bool(status),
            "files": files.hexdigest(),
            "index": index,
            "head_state": head_digest.hex(),
            "refs": refs.hexdigest(),
            "substitution": substitution.hexdigest(),
            "config": config.hexdigest(),
            "hooks": hooks.hexdigest(),
            "gitdir": gitdir.hexdigest(),
            "submodules": submodules,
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
