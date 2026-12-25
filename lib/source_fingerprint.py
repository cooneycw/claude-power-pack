"""Source fingerprint for read-only reviews (#2227, design B).

One implementation behind ``lib/claude_run.py`` and ``lib/agy_run.py``: each
runner fingerprints the source checkout before and after the model runs, and
refuses when the two differ (the "observation" layer).

What it claims, in its own words: THIS checkout's files, index, HEAD, config
and hooks did not change during the run. It never claims that the repository
did not change. The rule is to bind what changes what this checkout's next
ordinary git command reads or runs, plus this checkout's own in-progress
operation, and to release what matters only to another checkout or to an
explicit later operation someone else starts.

Named consequence (documented in docs/scripts/claude-run.md and agy-run.md): a
sandbox-escaped write that plants a sibling worktree's hook, rewrites another
branch, or edits rr-cache, the LFS store or another checkout's state is NOT
detected. Those steer other checkouts or later operations, not this checkout's
next command.

Structure (agy design reads 1 and 2 of #2227, adopted in revs 116, 117 and 122):

* Git is asked only for metadata (``rev-parse``, ``symbolic-ref``,
  ``for-each-ref``, ``config --list``, ``ls-files -s``, ``check-ignore``). Git's
  working-tree discovery never runs: no ``status``, no ``ls-files --others``,
  no ``diff``. None of the calls made runs a filter, textconv, external diff
  or hook, and there is no git traversal for Python to predict.
* Every filesystem read goes through ONE primitive, ``_Tree``: a directory
  held open by descriptor, read beneath without following any link and never
  blocking. It walks the non-ignored working tree itself and hashes untracked
  files directly. Nothing else in this module touches the filesystem; a test
  parses the module and fails on any such call outside ``_Tree``.
* Bound git metadata must be PLAIN: regular files and real directories, the
  root ``.git`` and every walked ``.gitignore`` included. A symlink, a FIFO or
  other special file, or an unreadable entry there refuses by name, with its
  remedy. Working-tree symlinks stay bound by their link text.
* A ``.git`` entry in the walked tree that is neither the root's nor a
  registered submodule's refuses. A submodule's git dir is established by
  descriptor before git is asked about it: a real directory under the parent's
  ``modules/``, reached without a symlink and without lexical normalization,
  and the same directories git reports (device and inode).
* Git runs with the checkout's own environment minus the variables that
  redirect it to another repository or file set (``_GIT_ENV_STRIP``).

Threat boundary, stated plainly: static traps planted before the run are
refused, and changes made during the run are detected afterwards. A concurrent
same-user process that swaps paths WHILE a git subprocess runs is NOT
defended: git takes pathnames. The one check kept around git is that each
submodule's directory, git dir and common dir are the same directories (device
and inode) after git ran as before.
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

#: Every fingerprint git call carries these. Not core.hooksPath=/dev/null (rev
#: 123): the hooks component asks git where its hooks are, and that override
#: would make the answer /dev/null; none of the calls below runs a hook anyway.
GIT_SAFE_CONFIG = (
    "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
    "-c", "submodule.recurse=false", "-c", "protocol.allow=never",
)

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
#: both layouts (Codex #2227 single-PR pass 3). NOTES_MERGE_WORKTREE is a
#: ``git notes merge`` in progress (Codex structural pass 1 H9).
_MAIN_OWNED_NAMES = frozenset({"index", "rebase-merge", "rebase-apply", "sequencer", "NOTES_MERGE_WORKTREE"})
_TEMP_SUFFIXES = (".lock", ".new")
#: config.worktree and its lock: bound by entry shape (its effective values are in ``config``).
_CONFIG_WORKTREE_NAMES = frozenset({"config.worktree", "config.worktree.lock"})
#: Top-level git-dir names released in both layouts: reflogs, reftable
#: bookkeeping, submodules' stores (the ``submodules`` component binds what a
#: submodule owns), and git's fsmonitor daemon state (a socket and a cookie dir).
_GITDIR_RELEASED = frozenset({"logs", "reftable", "modules"})
_FSMONITOR_PREFIX = "fsmonitor--daemon"
#: The most of a ``.git`` file or ``commondir`` the fingerprint reads. Git reads
#: the whole file; anything longer than this refuses rather than being guessed at.
_POINTER_LIMIT = 1 << 16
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
        "tracked entries, untracked non-ignored entries and the non-ignored directory set, all found and read "
        "by the path-safe walker (git's own discovery never runs)"
    ),
    "index": "the index entries (ls-files -s); the index file's bytes are in gitdir",
    "head_state": "HEAD's commit, the symbolic ref git reports, the HEAD file's bytes, and that branch's value",
    "refs": "every root ref of this checkout (ORIG_HEAD, MERGE_HEAD and friends): its own operation state",
    "substitution": "refs/replace/* by value, objects/info/alternates and http-alternates, info/grafts, shallow",
    "config": (
        "effective local, worktree and command-scope config (GIT_CONFIG_COUNT/KEY_n/VALUE_n) with includes, "
        "as git evaluates it here, minus "
        "branch.<other>.*; the config files' shape; info/attributes, info/exclude and info/sparse-checkout"
    ),
    "hooks": (
        "the hooks directory git would run (rev-parse --git-path hooks) when it is inside the repository, "
        "as plain files: no hook may be a symlink"
    ),
    "gitdir": (
        "this checkout's own git-dir state, by one partition of the git dir's top-level entries: a linked "
        "worktree's admin dir except logs/, reftable/ and modules/; the main checkout's index, rebase-merge, "
        "rebase-apply, sequencer, NOTES_MERGE_WORKTREE and split-index files, with their locks"
    ),
    "submodules": (
        "each initialized submodule's files and index (walked as for the checkout itself), git dirs, HEAD, "
        "config, hooks and substitution, recursively; and an uninitialized submodule directory's contents"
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
        "locks, fsmonitor--daemon state, and a submodule's objects, refs, logs, FETCH_HEAD and git-dir state"
    ),
    "unknown common-dir names": (
        "a directory such as team-hooks/ git does not read unless configured; once core.hooksPath names it, "
        "it is this checkout's hooks directory and bound"
    ),
    "outside hooks directory": (
        "a core.hooksPath naming a directory outside the repository (a global ~/.githooks, a shared "
        "directory, /dev/null) is bound by its path only, never read"
    ),
}

#: What refuses instead of being bound, with the remedy each refusal names. A
#: test pins this table and that every key is in docs/scripts/claude-run.md.
REFUSES: dict[str, str] = {
    "not plain": (
        "a symlink, FIFO or other special file in bound git metadata (the root .git, config files, info "
        "files, object substitution, root refs, this checkout's git-dir state) or a walked .gitignore: "
        "replace it with a regular file or a real directory (a .git symlink with a gitdir: file)"
    ),
    "symlinked hook": (
        "any hook that is a symlink, or a symlinked hooks directory: point core.hooksPath at a tracked "
        "directory of regular files"
    ),
    "stray .git": (
        "a .git in the working tree that is neither the checkout's own nor a registered submodule's (an "
        "untracked embedded repository, a linked worktree in a non-ignored directory, a .git above tracked "
        "files): add its directory to .gitignore, register it as a submodule, or move it out"
    ),
    "submodule unverified": (
        "a submodule whose git dir is not a real directory under its parent's modules/ reached without a "
        "symlink, or which git reports differently: run git submodule absorbgitdirs, or deinitialize it"
    ),
    "submodule moved": "a submodule directory or git dir replaced while git ran: re-run once nothing else writes there",
    "non-canonical path": (
        "git names a bound path with . or .. components (core.hooksPath = tools/../hooks): give it a "
        "canonical path"
    ),
    "unreadable": "an unreadable directory or file the fingerprint must read: make it readable, or ignore it",
    "git": (
        "git failed, timed out, or is older than 2.31: run git status in the checkout to see why, "
        "replace any FIFO git would read, or upgrade git"
    ),
    "descriptors": (
        "the fingerprint ran out of file descriptors (it holds 2 to 3 per initialized submodule): raise the "
        "open-file limit, or review from a checkout with fewer initialized submodules"
    ),
    "dirty unknown": (
        "a filter driver the dirty check cannot disable by name (its name holds '='): rename the driver"
    ),
}


class FingerprintRefused(Exception):
    """The checkout could not be fingerprinted safely; the run refuses."""


# The moved part-1 helpers raise ``Refused``; here it is this module's own type.
Refused = FingerprintRefused


class _Unreadable(FingerprintRefused):
    """An entry the fingerprint must read cannot be read (a refusal of its own kind)."""


_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _refusal(problem: str, remedy: str, kind: type[FingerprintRefused] = FingerprintRefused) -> FingerprintRefused:
    """One refusal: what is wrong, then the remedy, on one line (rev 117). The only builder.

    A path in ``problem`` is repository-controlled: a control character in it (a newline
    in a directory name) is escaped, so the refusal stays one line with its remedy on it
    (Codex #2227 structural pass 1 MEDIUM).
    """
    shown = _CONTROL_RE.sub(lambda match: f"\\x{ord(match.group()):02x}", problem)
    return kind(f"{shown}. Remedy: {remedy}")


_REMEDY_PLAIN = "replace it with a regular file or a real directory, or remove it, then re-run"
_REMEDY_DOTGIT_LINK = "replace the .git symlink with a gitdir: file, then re-run"
_REMEDY_HOOK = (
    "point core.hooksPath at a tracked directory of regular files instead of symlinking hooks, then re-run"
)
_REMEDY_UNREADABLE = "make it readable, or add it to .gitignore, then re-run"
_REMEDY_GIT = "run git status in the source checkout to see the error, then re-run"
_REMEDY_RACE = "re-run once nothing else is writing to the source checkout"
_REMEDY_STRAY = (
    "add its directory to .gitignore, register it as a submodule, or move it out of the checkout, then re-run"
)
_REMEDY_CANONICAL = "give it a canonical path (no . or .. components), then re-run"
_KIND_TEXT = {
    "link": "a symlink", "special": "a FIFO, socket or device", "ancestor-link": "reached through a symlink",
    "ancestor-notdir": "reached through a non-directory", "dir": "a directory", "file": "a file",
}
_LISTING_KIND = {"L": "link", "S": "special", "D": "dir", "F": "file"}


def _not_plain(component: str, where: str, kind: str, remedy: str = _REMEDY_PLAIN) -> FingerprintRefused:
    return _refusal(f"bound git metadata is not plain: {component} {where} is {_KIND_TEXT.get(kind, kind)}", remedy)


def _stray_git(rel: str) -> FingerprintRefused:
    return _refusal(f"a .git in the working tree is neither the checkout's own nor a submodule's: {rel}",
                    _REMEDY_STRAY)


def _unverified_submodule(rel: str, why: str) -> FingerprintRefused:
    return _refusal(
        f"submodule {rel} could not be verified ({why})",
        f"run git submodule absorbgitdirs, or git submodule deinit {rel}, then re-run",
    )


def _git_env() -> dict[str, str]:
    """This process's environment minus ``_GIT_ENV_STRIP``, with optional locks off: the
    environment both runners' own git uses too, so the two never see different repositories."""
    env = {key: value for key, value in os.environ.items() if key not in _GIT_ENV_STRIP}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _fingerprint_env() -> dict[str, str]:
    """``_git_env`` plus ``GIT_NO_LAZY_FETCH=1``, for the fingerprint's own metadata calls only.

    The runners' diff and snapshot read objects, and in a partial clone they must still
    fetch a missing blob on demand (native review MEDIUM), so the flag is not theirs.
    """
    env = _git_env()
    env["GIT_NO_LAZY_FETCH"] = "1"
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

    ``subprocess.run(timeout=)`` kills git alone. Git can spawn children of its
    own (a config include helper, a credential helper), and a child blocked on a FIFO outlives
    that kill. So the call gets its own group, and the WHOLE group is killed
    on a timeout and on any exception, while git is still unreaped. There is no sweep
    after a normal exit: git is reaped by then, so its group id can belong to an
    unrelated process (native review LOW), and none of these metadata calls spawns a
    helper that could outlive it.
    ``_ignored`` takes the callers' ``capture_output``/``check``: output is
    always captured and the exit status is always the caller's to judge.
    """
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE,  # closed by communicate(); DEVNULL would open a path
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, process_group=0,
        )
    except OSError as exc:
        refusal = _out_of_descriptors(exc)
        if refusal is not None:
            raise refusal from None
        raise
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
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _run_git(root: Path, args: tuple[str, ...], ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[bytes]:
    proc = _git_proc(
        ["git", *GIT_SAFE_CONFIG, "-C", str(root), *args],
        capture_output=True,
        check=False,
        env=_fingerprint_env(),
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



_REMEDY_DESCRIPTORS = (
    "raise the open-file limit, or review from a checkout with fewer initialized submodules, then re-run"
)


def _out_of_descriptors(exc: OSError) -> FingerprintRefused | None:
    """The named refusal for running out of descriptors, or None for any other error.

    The fingerprint holds 2 to 3 descriptors per initialized submodule (its directory,
    git dir and, when separate, common dir) for the whole call, plus one per walked
    depth. No cap is imposed (rev 124 Q2); EMFILE or ENFILE at any open refuses by
    name instead of reading as "unreadable" or a traceback.
    """
    if exc.errno in (errno.EMFILE, errno.ENFILE):
        return _refusal("the fingerprint ran out of file descriptors", _REMEDY_DESCRIPTORS)
    return None

class _Tree:
    """A directory held open by descriptor: the ONE way this module reads the filesystem.

    Every read below it walks one component at a time without following any
    link (O_NOFOLLOW), never opens a FIFO, socket or device, and reads a file
    only once fstat proves it is the regular file just looked at, so nothing
    blocks and nothing outside the tree is reached. ``keys`` are the absolute
    paths this tree answers for (as git named it, and its realpath);
    ``_locate`` maps git's answers onto them by plain prefix, with no
    filesystem call and no normalization. A test parses this module and fails on
    any filesystem call outside this class.
    """

    def __init__(self, fd: int, path: Path, label: str, keys: set[str]) -> None:
        self.fd = fd
        self.path = path
        self.label = label
        self.keys = keys

    # -- descriptors ------------------------------------------------------------
    # Every descriptor this module opens comes through these three, so running out
    # of descriptors is one named refusal wherever it happens (rev 124 Q2).

    @staticmethod
    def _open(*args: Any, **kwargs: Any) -> int:
        try:
            return os.open(*args, **kwargs)
        except OSError as exc:
            refusal = _out_of_descriptors(exc)
            if refusal is not None:
                raise refusal from None
            raise

    @staticmethod
    def _dup(fd: int) -> int:
        try:
            return os.dup(fd)
        except OSError as exc:
            refusal = _out_of_descriptors(exc)
            if refusal is not None:
                raise refusal from None
            raise

    @staticmethod
    def _scandir(fd: int) -> Any:
        try:
            return os.scandir(fd)
        except OSError as exc:
            refusal = _out_of_descriptors(exc)
            if refusal is not None:
                raise refusal from None
            raise

    # -- opening and identity -------------------------------------------------

    @classmethod
    def at(cls, path: Path, label: str) -> _Tree:
        """Open a directory the run trusts by location: the checkout root, or a git dir git named."""
        try:
            fd = _Tree._open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            raise _refusal(f"the source checkout's {label} could not be opened", _REMEDY_UNREADABLE) from None
        return cls(fd, path, label, {os.path.normpath(str(path)), os.path.realpath(path)})

    def child(self, rel: str, label: str,
              failed: Callable[[], FingerprintRefused] | None = None) -> _Tree:
        """A real directory beneath this one, opened without following any component.

        A failure reads as a race by default; ``failed`` names a static cause instead (a
        submodule pointer that never resolved, a submodule directory that cannot be read).
        """
        parent, outcome, name, _depth = self._walk(_rel_components(rel))
        if parent is None or outcome != "ok":
            if parent is not None:
                os.close(parent)
            if failed is not None:
                raise failed()
            raise _refusal(f"the source checkout's {label} moved while it was fingerprinted", _REMEDY_RACE)
        try:
            fd = _Tree._open(name, _DIR_FLAGS, dir_fd=parent)
        except OSError:
            if failed is not None:
                raise failed() from None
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

    def identity(self) -> tuple[int, int]:
        """This held directory's device and inode."""
        held = os.fstat(self.fd)
        return held.st_dev, held.st_ino

    def literal_identity(self, target: str) -> tuple[int, int] | None:
        """Device and inode of the directory a relative pointer names, walked LITERALLY from here.

        Every component, ``..`` included, is opened as a directory without
        following a link, so git's own ``../..`` works and a symlinked
        component fails (None). The climb itself is never trusted: the caller
        compares the result with a descriptor reached by descending only from
        a held tree (rev 123 ruling 1d).
        """
        fd = _Tree._dup(self.fd)
        try:
            for part in os.fsencode(target).split(b"/"):
                if part in (b"", b"."):
                    continue
                try:
                    nxt = _Tree._open(part, _PATH_FLAGS, dir_fd=fd)
                except OSError:
                    return None
                os.close(fd)
                fd = nxt
            st = os.fstat(fd)
            return st.st_dev, st.st_ino
        finally:
            os.close(fd)

    # -- walking --------------------------------------------------------------

    def _walk(self, parts: list[bytes]) -> tuple[int | None, str, bytes, int]:
        """Open each intermediate directory without following links.

        Returns ``(fd, outcome, name, depth)``, ``depth`` the index of ``name``
        in ``parts``. On ``ok`` the fd holds the final component ``name``. On
        ``ancestor-link`` or ``ancestor-notdir`` the ancestor ``name`` is a
        symlink or a non-directory and the fd is ITS parent: nothing beyond it
        is reached. On ``missing`` the fd is None. The caller closes the fd.
        """
        fd = _Tree._dup(self.fd)
        for depth, part in enumerate(parts[:-1]):
            try:
                nxt = _Tree._open(part, _PATH_FLAGS, dir_fd=fd)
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
            fd = _Tree._open(name, _FILE_FLAGS, dir_fd=dir_fd)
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
                dir_fd = _Tree._open(name, _DIR_FLAGS, dir_fd=parent)
            except OSError as exc:
                if lenient and (isinstance(exc, FileNotFoundError) or exc.errno in (errno.ELOOP, errno.ENOTDIR)):
                    return None
                raise self._unreadable(rel) from None
            finally:
                os.close(parent)
        else:
            dir_fd = _Tree._dup(self.fd)
        try:
            rows: list[tuple[str, str]] = []
            try:
                for entry in sorted(_Tree._scandir(dir_fd), key=lambda e: e.name):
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



def _canonical(path: str) -> bool:
    """Whether ``path`` has no ``.`` or ``..`` component: then lexical equals physical
    along any prefix the walker opens without following a link (rev 121 item 2)."""
    return not any(part in (".", "..") for part in path.split("/"))


def _locate(trees: tuple[_Tree, ...], path: str | Path) -> tuple[_Tree, str] | None:
    """The held tree nearest above ``path`` and the path below it, by plain prefix.

    No lexical normalization: a ``.`` or ``..`` component in what git reports
    refuses, because git resolves it physically, through any symlink before it,
    and a normalized spelling could name a different file (Codex structural
    pass 1 H1/H7). Doubled slashes are the only thing collapsed.
    """
    text = re.sub(r"/{2,}", "/", str(path))
    if len(text) > 1:
        text = text.rstrip("/")
    if not _canonical(text):
        raise _refusal(f"git names a bound path with . or .. components: {text}", _REMEDY_CANONICAL)
    best: tuple[int, _Tree, str] | None = None
    for tree in trees:
        for key in tree.keys:
            rel = _under(text, key)
            if rel is not None and (best is None or len(key) > best[0]):
                best = (len(key), tree, rel)
    return None if best is None else (best[1], best[2])


class _Checkout:
    """One checkout (the reviewed one, or a submodule), established before git is asked about it."""

    def __init__(self, path: Path, root: _Tree, git: _Tree, common: _Tree, trees: tuple[_Tree, ...]) -> None:
        self.path = path
        self.root = root
        self.git = git
        self.common = common
        self.trees = trees
        self.tracked: list[bytes] = []
        self.gitlinks: dict[str, str] = {}
        self.uninitialized: list[str] = []
        self.submodules: list[tuple[str, _Checkout]] = []
        self.reported: list[Path] = []  # git's top level, git dir and common dir, as it named them

    def metadata(self, name: str, component: str) -> tuple[_Tree, str]:
        """Where git keeps ``name`` for this checkout, as a held tree; outside the repository refuses."""
        path = _git_path(self.path, name)
        found = _locate(self.trees, path)
        if found is None:
            raise _refusal(f"git keeps {component} {name} outside the repository", _REMEDY_PLAIN)
        return found


# --- git's answers -----------------------------------------------------------


def _git_path(root: Path, name: str) -> Path:
    """Where git keeps ``name`` for this checkout, as git spells it (a relative answer is relative to ``root``)."""
    raw = _git_path_bytes(root, "--git-path", name)
    return raw if raw.is_absolute() else root / raw


def _git_path_bytes(root: Path, *args: str) -> Path:
    """A path git prints, kept byte for byte (``os.fsdecode``): a non-UTF-8 directory name survives."""
    return Path(os.fsdecode(_git_bytes(root, "rev-parse", *args).removesuffix(b"\n")))


def _git_dirs(root: Path) -> tuple[Path, Path, Path]:
    """Git's top level, git dir and common dir for ``root``, absolute, in one call."""
    raw = _git_bytes(root, "rev-parse", "--path-format=absolute", "--show-toplevel", "--absolute-git-dir",
                     "--git-common-dir")
    lines = raw.removesuffix(b"\n").split(b"\n")
    # Before git 2.31 rev-parse echoes the unknown option back as a line of its own:
    # refuse by name rather than as "the git dir disappeared" (native round 2).
    if len(lines) != 3 or lines[0].startswith(b"--path-format"):
        raise _refusal("this git cannot report absolute git paths (rev-parse --path-format needs git 2.31+)",
                       "upgrade git to 2.31 or later")
    top, git_dir, common_dir = (Path(os.fsdecode(line)) for line in lines)
    return top, git_dir, common_dir


def _index_entries(root: Path) -> tuple[bytes, list[bytes], dict[str, str]]:
    """``ls-files -s -z`` as git prints it, the tracked paths, and the gitlinks (path to recorded commit)."""
    raw = _git_bytes(root, "ls-files", "-s", "-z")
    tracked: list[bytes] = []
    links: dict[str, str] = {}
    for entry in raw.split(b"\0"):
        if not entry or b"\t" not in entry:
            continue
        meta, path = entry.split(b"\t", 1)
        tracked.append(path)
        if meta.startswith(b"160000 "):
            links[os.fsdecode(path).rstrip("/")] = meta.split(b" ")[1].decode()
    return raw, tracked, links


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
        env=_fingerprint_env(),
    )
    if proc.returncode not in (0, 1):
        raise _refusal("git check-ignore failed during source checkout observation", _REMEDY_GIT)
    return {os.fsdecode(p).removeprefix("./").rstrip("/") for p in proc.stdout.split(b"\0") if p}


def _config_list(root: Path, *, scoped: bool) -> list[tuple[bytes, bytes]]:
    """``config --list --null --includes`` as (scope, entry) pairs; scope empty without ``scoped``."""
    args = ("config", "--list", "--null", "--includes") + (("--show-scope",) if scoped else ())
    # Exit 1 is not "no config": every repository has core.* keys, so a failure here
    # refuses rather than becoming an empty measurement (Codex #2227 structural pass 1).
    proc = _run_git(root, args, ok=(0, 129))
    if proc.returncode == 129:
        raise _refusal("this git cannot report config scopes (git config --show-scope needs git 2.26+)",
                       "upgrade git to 2.31 or later")
    fields = proc.stdout.split(b"\0")
    if scoped:
        return list(zip(fields[0::2], fields[1::2]))
    return [(b"", entry) for entry in fields if entry]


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
    kept: list[bytes] = []
    for scope, entry in _config_list(root, scoped=True):
        if scope not in (b"local", b"worktree", b"command"):
            continue
        key = entry.partition(b"\n")[0].decode("utf-8", errors="surrogateescape")
        if key.startswith("branch.") and key.count(".") >= 2:
            branch = key[len("branch."):key.rindex(".")]
            if branch != own_branch:
                continue
        kept.append(scope + b"\0" + entry)
    return b"\0".join(kept)


# --- establishing a checkout, by descriptor, before git is asked about it ------


def _pointer_target(data: bytes, where: str, rel: str) -> str:
    """The path in a ``.git`` file or ``commondir``, as git's reader takes it.

    Git strips trailing line terminators (any run of ``\\n`` and ``\\r``) and
    keeps the rest byte for byte. A record that cannot be classified exactly (a
    terminator or NUL inside, nothing left, or over ``_POINTER_LIMIT``) refuses:
    git might still follow it (Codex structural pass 1 H5).
    """
    if len(data) > _POINTER_LIMIT:
        raise _unverified_submodule(rel, f"{where} is too large to classify")
    target = data.rstrip(b"\r\n")
    if not target or any(byte in target for byte in (b"\0", b"\n", b"\r")):
        raise _unverified_submodule(rel, f"{where} cannot be classified")
    return os.fsdecode(target)


def _held_gitdir(anchors: tuple[_Tree, ...], start: _Tree, target: str, label: str, rel: str) -> _Tree:
    """The git (or common) dir a submodule's pointer names, held by descriptor.

    It must be a real directory under one of ``anchors``' ``modules/``. An
    absolute pointer must be canonical and start with an anchor's own path; a
    relative one is walked literally from ``start`` (``..`` included, no link
    followed, so git's own ``../..`` works and a symlinked component fails), and
    the result must be the SAME directory (device and inode) as the one reached
    by descending only from the anchor (rev 123 ruling 1d). Lexical joining only
    picks the candidate; identity decides.
    """
    if os.path.isabs(target):
        if not _canonical(target.rstrip("/")):
            raise _unverified_submodule(rel, "its git dir pointer is not canonical")
        candidates = [re.sub(r"/{2,}", "/", target).rstrip("/")]
        literal = None
    else:
        literal = start.literal_identity(target)
        if literal is None:
            raise _unverified_submodule(rel, "its git dir pointer passes through a symlink or a missing directory")
        candidates = [os.path.normpath(os.path.join(key, target)) for key in start.keys]
    for candidate in candidates:
        for anchor in anchors:
            for key in anchor.keys:
                sub = _under(candidate, key)
                if not sub or not sub.startswith("modules/"):
                    continue
                tree = anchor.child(sub, label, lambda: _unverified_submodule(
                    rel, "its git dir pointer names a directory that cannot be opened under its parent's modules"))
                if literal is None or tree.identity() == literal:
                    return tree
                tree.__exit__()
                raise _unverified_submodule(rel, "its git dir pointer names another directory than its parent's")
    raise _unverified_submodule(rel, "its git dir is not under its parent's modules directory")


def _open_checkout(path: Path, root: _Tree, stack: contextlib.ExitStack) -> _Checkout:
    """The reviewed checkout: its root ``.git`` must be plain; its git dirs are git's answer (by location)."""
    dotgit = root.peek(".git")
    if dotgit.kind == "link":
        raise _not_plain("files", root.where(".git"), "link", _REMEDY_DOTGIT_LINK)
    if dotgit.kind not in ("dir", "file"):
        raise _not_plain("files", root.where(".git"), dotgit.kind)
    _top, git_dir, common_dir = _git_dirs(path)
    git = stack.enter_context(_Tree.at(git_dir, "git dir"))
    common = git
    if os.path.normpath(str(common_dir)) not in git.keys:
        common = stack.enter_context(_Tree.at(common_dir, "common dir"))
    return _Checkout(path, root, git, common, (root, git, common))


def _open_submodule(parent: _Checkout, rel: str, stack: contextlib.ExitStack, depth: int) -> _Checkout | None:
    """An initialized submodule, its root, git and common dir held before git is asked about it
    (Codex structural pass 1 H2/H3); None when uninitialized or not a directory."""
    root = parent.root
    found = root.peek(rel)
    if found.kind == "ancestor-link":
        raise _unverified_submodule(rel, "it is reached through a symlink")
    if found.kind != "dir":
        return None  # absent, a file or a link: git does not enter it; its TRACKED entry is bound
    dotgit = root.peek(_join(rel, ".git"), prefix=_POINTER_LIMIT + 1)
    if dotgit.kind == "absent":
        parent.uninitialized.append(rel)  # bound with the working-tree walker (rev 117 ruling 7)
        return None
    if dotgit.kind not in ("dir", "file"):
        raise _not_plain("submodules", root.where(_join(rel, ".git")), dotgit.kind, _REMEDY_DOTGIT_LINK
                         if dotgit.kind == "link" else _REMEDY_PLAIN)
    if depth >= _SUBMODULE_DEPTH:
        raise _refusal("submodules nest deeper than the fingerprint follows", "flatten the submodule nesting")
    label = f"submodule {rel}"
    sub_root = stack.enter_context(root.child(rel, label, lambda: _refusal(
        f"source checkout contains an unreadable entry: {label} directory", _REMEDY_UNREADABLE, _Unreadable)))
    anchors = (parent.git, parent.common)
    if dotgit.kind == "dir":
        git = stack.enter_context(sub_root.child(".git", f"{label} git dir"))
    else:
        if not dotgit.data.startswith(b"gitdir: "):
            raise _unverified_submodule(rel, "its .git file is not a gitdir pointer")
        target = _pointer_target(dotgit.data[len(b"gitdir: "):], ".git", rel)
        git = stack.enter_context(_held_gitdir(anchors, sub_root, target, f"{label} git dir", rel))
    common = git
    pointer = git.read_plain("commondir", "submodules", limit=_POINTER_LIMIT)
    if pointer is not None:
        target = _pointer_target(pointer, "commondir", rel)
        common = stack.enter_context(_held_gitdir(anchors, git, target, f"{label} common dir", rel))
    if git.read_plain("HEAD", "submodules", limit=4096) is None:
        raise _unverified_submodule(rel, "its git dir has no HEAD")
    sub = _Checkout(parent.path / rel, sub_root, git, common, (sub_root, git, common, *parent.trees))
    # Only now is git asked about the submodule: its answers must be the held directories.
    proc = _run_git(sub.path, ("rev-parse", "--path-format=absolute", "--show-toplevel", "--absolute-git-dir",
                               "--git-common-dir"), ok=(0, 128))
    lines = [Path(os.fsdecode(line)) for line in proc.stdout.removesuffix(b"\n").split(b"\n")]
    if proc.returncode != 0 or len(lines) != 3:
        raise _unverified_submodule(rel, "git does not report it as a repository")
    sub.reported = lines
    if not (sub_root.same_as(lines[0]) and git.same_as(lines[1]) and common.same_as(lines[2])):
        raise _unverified_submodule(rel, "git reports other directories than the ones established")
    return sub


def _establish(checkout: _Checkout, stack: contextlib.ExitStack, depth: int) -> None:
    """The index, then every submodule, recursively, each held before git runs in it."""
    _raw, checkout.tracked, checkout.gitlinks = _index_entries(checkout.path)
    for rel in sorted(checkout.gitlinks):
        sub = _open_submodule(checkout, rel, stack, depth)
        if sub is not None:
            checkout.submodules.append((rel, sub))
            _establish(sub, stack, depth + 1)


def _verify_unmoved(checkout: _Checkout) -> None:
    """Each submodule's directory, git dir and common dir are still the ones git was pointed at."""
    for rel, sub in checkout.submodules:
        top, git_dir, common_dir = sub.reported
        if not (sub.root.same_as(top) and sub.git.same_as(git_dir) and sub.common.same_as(common_dir)):
            raise _refusal(f"submodule {rel} changed while git ran", _REMEDY_RACE)
        _verify_unmoved(sub)


# --- the working tree, walked by the one reader ---------------------------------


def _walk(checkout: _Checkout, top: str = "", *, filtered: bool = True) -> tuple[list[str], list[str]]:
    """The non-ignored directories and untracked entries below ``top``, walked by ``_Tree``.

    One ``check-ignore --stdin`` per depth decides what is ignored (an ignored
    directory is never entered); a symlink is never entered; a submodule is its
    own checkout. Every ``.gitignore`` in a walked directory must be a regular
    file before git reads it, and any ``.git`` other than the root's refuses (rev
    122): that one rule replaces predicting where git's own discovery would go.
    Without ``filtered`` (an uninitialized submodule's contents) nothing is ignored.
    """
    root = checkout.root
    tracked = {os.fsdecode(path) for path in checkout.tracked}
    dirs: list[str] = []
    untracked: list[str] = []
    frontier = [top]
    while frontier:
        candidates: list[tuple[str, str]] = []
        for parent in frontier:
            for name, kind in root.listing(parent) or []:
                rel = _join(parent, name)
                if name == ".git":
                    if not parent:
                        continue  # the root's own, bound as GIT_ENTRY
                    raise _stray_git(rel)
                if name == ".gitignore" and kind != "F":
                    raise _not_plain("files", root.where(rel), _LISTING_KIND[kind])
                if rel in checkout.gitlinks:
                    continue  # a submodule: its TRACKED entry here, its contents in ``submodules``
                candidates.append((rel, kind))
        ignored = _ignored_rel_paths(checkout.path, [r for r, _k in candidates if r not in tracked]) if filtered \
            else set()
        frontier = []
        for rel, kind in candidates:
            if rel in ignored:
                continue
            if kind == "D":
                dirs.append(rel)
                frontier.append(rel)
            elif rel not in tracked:
                untracked.append(rel)
    return sorted(dirs), sorted(untracked)


def _non_ignored_worktree_dirs(root: Path) -> list[str]:
    """The non-ignored working-tree directories of ``root``, as ``_walk`` finds them (#2196's
    per-depth batching contract, kept by name for its test)."""
    with contextlib.ExitStack() as stack:
        checkout = _open_checkout(root, stack.enter_context(_Tree.at(root, "checkout")), stack)
        checkout.tracked, checkout.gitlinks = _index_entries(root)[1:]
        return _walk(checkout)[0]


def _check_tracked_ancestors(checkout: _Checkout, walked: set[str]) -> None:
    """A tracked file below an IGNORED directory is still this checkout's: no ``.git`` may sit above it."""
    seen = set(walked)
    for path in checkout.tracked:
        parts = os.fsdecode(path).split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            ancestor = "/".join(parts[:depth])
            if ancestor in seen:
                continue
            seen.add(ancestor)
            if checkout.root.peek(_join(ancestor, ".git")).kind in ("file", "dir", "link", "special"):
                raise _stray_git(_join(ancestor, ".git"))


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
    only (rev 117 ruling 2). Inside, it must be plain: a hook that is a symlink,
    or a symlinked hooks directory, refuses (rev 121 withdrew every hook-link
    exception).
    """
    hooks = _git_path(checkout.path, "hooks")
    _frame(digest, b"HOOKS_DIR", os.fsencode(str(hooks)))
    found = _locate(checkout.trees, hooks)
    if found is None:
        _frame(digest, b"HOOKS_RELEASED", b"outside the repository")
        return
    tree, rel = found
    tree.plain(digest, "HOOKS", rel, "hooks", remedy=_REMEDY_HOOK)


def _substitution(digest: Any, checkout: _Checkout) -> None:
    """What substitutes objects or history, so changes the reviewed base..HEAD diff."""
    _frame(digest, b"REPLACE", _git_bytes(checkout.path, "for-each-ref", "--format=%(objectname) %(refname)",
                                          "refs/replace/"))
    for name in ("objects/info/alternates", "objects/info/http-alternates", "info/grafts", "shallow"):
        tree, rel = checkout.metadata(name, "substitution")
        tree.plain(digest, f"SUBST:{name}", rel, "substitution")


def _main_owned(name: str) -> bool:
    if name.startswith("sharedindex."):
        return True
    return any(name == base or name in (base + suffix for suffix in _TEMP_SUFFIXES) for base in _MAIN_OWNED_NAMES)


def _gitdir_class(name: str, kind: str, *, linked: bool) -> str:
    """The ONE partition of a git dir's top-level entries (rev 122): refs, config-shape,
    released or gitdir. A test pins it over every (name class, entry kind) pair.

    ``kind`` is a listing letter (D, F, L, S). Root refs are the all-caps
    non-directories (the ``refs`` component reads them, so a link or FIFO there
    refuses as not plain); an all-caps DIRECTORY such as NOTES_MERGE_WORKTREE is
    operation state like any other name. A linked worktree owns its whole admin
    dir; the main checkout owns only ``_MAIN_OWNED_NAMES`` among a common dir
    every other checkout shares.
    """
    if name in _CONFIG_WORKTREE_NAMES:
        return "config-shape"
    if _ROOT_REF_RE.match(name) and kind != "D":
        return "refs"
    if name in _GITDIR_RELEASED or name.startswith(_FSMONITOR_PREFIX):
        return "released"
    if linked or _main_owned(name):
        return "gitdir"
    return "released"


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
    linked = checkout.git is not checkout.common
    for name, kind in checkout.git.listing("") or []:
        if _gitdir_class(name, kind, linked=linked) == "refs":
            checkout.git.plain(digest, f"ROOT_REF:{name}", name, "refs")
    _frame(digest, b"PER_WORKTREE_REFS", _git_bytes(
        root, "for-each-ref", "--format=%(objectname) %(refname)", *(f"{d}/" for d in _PER_WORKTREE_REF_DIRS)))
    for ref_dir in _PER_WORKTREE_REF_DIRS:
        tree, rel = checkout.metadata(ref_dir, "refs")
        tree.plain(digest, f"REFS:{ref_dir}", rel, "refs")


def _own_gitdir(digest: Any, checkout: _Checkout) -> None:
    """This checkout's own git-dir state, by ``_gitdir_class`` over its git dir's top-level entries:
    the linked admin dir, or the main checkout's owned names in the common dir (root refs are in
    ``refs``; config.worktree is bound by shape, its effective values in ``config``)."""
    linked = checkout.git is not checkout.common
    tree = checkout.git
    for name in sorted(_CONFIG_WORKTREE_NAMES):
        _frame(digest, f"SHAPE:{name}".encode(), tree.shape(name, "gitdir"))
    for name, kind in tree.listing("") or []:
        if _gitdir_class(name, kind, linked=linked) == "gitdir":
            tree.plain(digest, f"OWN:{name}", name, "gitdir")


def _files(digest: Any, checkout: _Checkout) -> None:
    root = checkout.root
    seen: set[bytes] = set()
    # The root's own metadata through its fd: opening its parent would need read
    # permission there, where search permission is enough (Codex #2227 pass 2).
    _frame(digest, b"ENTRY", b"DIR:.")
    _frame(digest, b"MODE", str(root.peek("").mode).encode())
    _frame(digest, b"DIR", b"")
    root.worktree_entry(digest, "GIT_ENTRY:.git", ".git")
    dirs, untracked = _walk(checkout)
    _check_tracked_ancestors(checkout, set(dirs))
    for rel_b in checkout.tracked:
        root.worktree_entry(digest, f"TRACKED:{os.fsdecode(rel_b)}", rel_b, seen)
    for rel in untracked:
        root.worktree_entry(digest, f"UNTRACKED:{rel}", rel, seen)
    for rel in dirs:
        root.worktree_entry(digest, f"DIR:{rel}", rel, seen)


#: What a submodule binds: its files and index (rev 122: the same walk as the root's),
#: HEAD, config, hooks and substitution. Its root refs and git-dir state are released,
#: as before (#2196 pass 2 HIGH: a submodule's FETCH_HEAD and fetch state were bound).
_SUBMODULE_COMPONENTS = ("files", "index", "head_state", "config", "hooks", "substitution", "submodules")


def _components(checkout: _Checkout, *, submodule: bool = False) -> tuple[str, str, dict[str, str]]:
    """HEAD, its symbolic ref and every component digest of one checkout (the root, or with
    ``submodule`` a submodule's ``_SUBMODULE_COMPONENTS``).

    Config and the info files are read (and proven plain) before the walk asks
    check-ignore anything.
    """
    head, head_ref, own_branch, head_digest = _head_state(checkout)
    out: dict[str, str] = {"head_state": head_digest.hex()}
    builders: tuple[tuple[str, Callable[[Any], None]], ...] = (
        ("config", lambda d: _config(d, checkout, own_branch)),
        ("hooks", lambda d: _hooks(d, checkout)),
        ("substitution", lambda d: _substitution(d, checkout)),
        ("refs", lambda d: _refs(d, checkout)),
        ("gitdir", lambda d: _own_gitdir(d, checkout)),
        ("files", lambda d: _files(d, checkout)),
    )
    for name, build in builders:
        if submodule and name not in _SUBMODULE_COMPONENTS:
            continue
        digest = hashlib.sha256()
        build(digest)
        out[name] = digest.hexdigest()
    out["index"] = hashlib.sha256(_index_entries(checkout.path)[0]).hexdigest()
    out["submodules"] = _submodule_digest(checkout).hex()
    return head, head_ref, out


def _submodule_digest(checkout: _Checkout) -> bytes:
    digest = hashlib.sha256()
    for rel in checkout.uninitialized:
        # An uninitialized submodule's directory is working tree no git command
        # lists: its whole contents are bound (rev 117 ruling 7).
        checkout.root.worktree_entry(digest, f"UNINITIALIZED:{rel}", rel)
        dirs, entries = _walk(checkout, rel, filtered=False)
        for entry in sorted(dirs + entries):
            checkout.root.worktree_entry(digest, f"UNINITIALIZED:{entry}", entry)
    for rel, sub in checkout.submodules:
        head, head_ref, components = _components(sub, submodule=True)
        _frame(digest, b"SUBMODULE", os.fsencode(f"{rel}\0{head}\0{head_ref}"))
        _frame(digest, b"SUB_GIT_DIRS", os.fsencode(f"{sub.reported[1]}\0{sub.reported[2]}"))
        for name in _SUBMODULE_COMPONENTS:
            _frame(digest, f"SUB_{name}".encode(), components[name].encode())
    return digest.digest()


def source_fingerprint(root: Path) -> dict[str, Any]:
    """Fingerprint what this review owns (design B); see the module docstring."""
    with contextlib.ExitStack() as stack:
        root_tree = stack.enter_context(_Tree.at(root, "checkout"))
        checkout = _open_checkout(root, root_tree, stack)
        _establish(checkout, stack, 1)
        head, head_ref, components = _components(checkout)
        _verify_unmoved(checkout)
        return {"head": head, "head_ref": head_ref, **components}


# --- dirty: the runners' pre-launch precondition, never a digest -----------------

#: ``filter.<name>.<key>`` keys that run or require a driver.
_FILTER_KEY_RE = re.compile(rb"\Afilter\.(.+)\.(clean|smudge|process|required)\Z", re.DOTALL)


def _filter_overrides(root: Path) -> tuple[str, ...]:
    """``-c`` overrides that switch off every filter driver config names (all scopes, includes too).

    Git has no wildcard for ``filter.*.clean``, so each name is disabled by
    name. A name ``-c`` cannot spell (it holds ``=``) refuses as dirty unknown
    rather than leaving its program able to run (rev 123 ruling 1a).
    """
    names: set[bytes] = set()
    for _scope, entry in _config_list(root, scoped=False):
        match = _FILTER_KEY_RE.match(entry.partition(b"\n")[0])
        if match:
            names.add(match.group(1))
    overrides: list[str] = []
    for name in sorted(names):
        text = os.fsdecode(name)
        if "=" in text:
            raise _refusal(f"the dirty check cannot disable filter driver {text!r} by name", "rename the driver")
        for key in ("clean", "smudge", "process"):
            overrides += ["-c", f"filter.{text}.{key}="]
        overrides += ["-c", f"filter.{text}.required=false"]
    return tuple(overrides)


def _dirty(checkout: _Checkout) -> bool:
    root = checkout.path
    _dirs, untracked = _walk(checkout)
    if untracked:
        return True
    off = _filter_overrides(root)
    # Tree against index (no working file read), then status for the working tree
    # with every filter off. status refreshes stat data in memory only (optional
    # locks are off, so the index is never written) and compares content, so a
    # touched-but-unchanged file is clean; it runs no textconv, external diff or
    # hook, fsmonitor is off, and submodules are judged below, by their own walk.
    if _run_git(root, (*off, "diff-index", "--cached", "--quiet", "--ignore-submodules=all", "HEAD", "--"),
                ok=(0, 1)).returncode == 1:
        return True
    status = _git_bytes(root, *off, "status", "--porcelain", "-z", "--untracked-files=no",
                        "--ignore-submodules=all")
    if status:
        return True
    for rel, sub in checkout.submodules:
        if _git(sub.path, "rev-parse", "--verify", "HEAD^{commit}").strip() != checkout.gitlinks[rel] or _dirty(sub):
            return True
    return False


def checkout_dirty(root: Path) -> bool:
    """Whether the checkout has untracked or uncommitted changes (submodules included).

    The runners' pre-launch precondition for a code review (rev 123 ruling 1a):
    computed outside every digest, never compared, never run after the model.
    It runs no filter, textconv, external diff, fsmonitor or hook program. A
    stat-dirty file under a clean filter (LFS, eol) reads dirty, because the
    filter that would normalize it is off; running ``git status`` once refreshes
    the index.
    """
    with contextlib.ExitStack() as stack:
        root_tree = stack.enter_context(_Tree.at(root, "checkout"))
        checkout = _open_checkout(root, root_tree, stack)
        _establish(checkout, stack, 1)
        for name in ("info/exclude",):
            tree, rel = checkout.metadata(name, "config")
            tree.plain(hashlib.sha256(), f"INFO:{name}", rel, "config")
        dirty = _dirty(checkout)
        _verify_unmoved(checkout)
        return dirty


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
