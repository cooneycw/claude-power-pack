"""Option B managed global rules for Qwen Code (`~/.qwen/QWEN.md`) (#2078).

Mirrors `~/.claude/CLAUDE.md` verbatim plus optional host-local `~/.qwen/QWEN.local.md`
into `~/.qwen/QWEN.md` under a canonical generated header, matching the verdict and
exit-code vocabulary of `scripts/codex-global-agents.py` (#1441):
- `current` (0), `stale`/`hand-edited`/`unmanaged`/`absent` (3), `unknown` (4),
  `not-applicable` (5).
- Enforces root-to-leaf descriptor-relative `O_NOFOLLOW` confinement (including
  symlinked `--home` and ancestors), non-blocking `O_RDONLY | O_NONBLOCK | O_NOFOLLOW`
  + `S_ISREG` checks (no FIFO hangs), advisory coordination lock
  (`~/.qwen/.cpp-skill-install.lock`) acquired before reading inputs or target,
  unlocked snapshot consistency re-verification, strict canonical first-line header
  validation, raw-before-normpath lexical+physical deferral checks, restrictive
  `existing_mode & 0o600` adoption backups, and umask-respecting atomic writes.
- Flags any non-empty `~/.qwen/AGENTS.md` as an informational coexistence warning
  (live `qwen 0.15.10` loads `~/.qwen/AGENTS.md` alongside `~/.qwen/QWEN.md`).
- Strictly separates static file fidelity from live Qwen runtime effectiveness.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import math
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

MARKER = "cpp-qwen-global-rules"
EXTRAS_HEADING = "## Qwen-only additions"
MAX_RULE_BYTES = 4 * 1024 * 1024

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DRIFT = 3
EXIT_UNKNOWN = 4
EXIT_NA = 5

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_HEADER_RE = re.compile(
    r"^<!-- cpp-qwen-global-rules: built by claude-power-pack scripts/qwen-global-rules\.py;"
    r" source-sha256=([0-9a-f]{64}); extras-sha256=(none|[0-9a-f]{64});"
    r" body-sha256=([0-9a-f]{64}); integrity-sha256=([0-9a-f]{64}) -->$"
)


class RulesUnknown(Exception):
    """Unexaminable, symlinked, non-regular, unreadable, or lock-contended surface."""


class RulesRefused(Exception):
    """Policy refusal (e.g., deferred surface)."""


@dataclass(frozen=True)
class QwenGlobalRulesReport:
    schema: int
    harness: str
    operation: str
    verdict: str
    action: str
    exit_code: int
    target_path: str
    source_path: str
    extras_present: bool
    coexisting_agents_md: bool
    runtime_effectiveness: str
    backup_path: str | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def render_body(source: str, extras: str | None) -> str:
    """Deterministic body after the generated header line."""
    parts = [
        "<!-- Generated - do not edit. Shared rules: edit ~/.claude/CLAUDE.md.",
        "     Qwen-only rules: edit ~/.qwen/QWEN.local.md.",
        "     Then run `make qwen-global-rules` in claude-power-pack. -->",
        "",
        source.rstrip("\n"),
        "",
    ]
    if extras is not None and extras.strip():
        parts += ["", EXTRAS_HEADING, "", extras.strip("\n"), ""]
    return "\n".join(parts)


def _integrity_sha256(source_sha: str, extras_sha: str, body_sha: str) -> str:
    return sha256_text(f"{MARKER}:{source_sha}:{extras_sha}:{body_sha}")


def make_header(source: str, extras: str | None, body: str) -> str:
    source_sha = sha256_text(source)
    extras_sha = sha256_text(extras) if extras is not None else "none"
    body_sha = sha256_text(body)
    integrity_sha = _integrity_sha256(source_sha, extras_sha, body_sha)
    return (
        f"<!-- {MARKER}: built by claude-power-pack scripts/qwen-global-rules.py;"
        f" source-sha256={source_sha}; extras-sha256={extras_sha};"
        f" body-sha256={body_sha}; integrity-sha256={integrity_sha} -->\n"
    )


def build_rules(source: str, extras: str | None) -> str:
    body = render_body(source, extras)
    return make_header(source, extras, body) + body


def classify_rules(target_text: str, expected: str) -> str:
    """Classify an existing `QWEN.md` against the expected build.

    Enforces exact canonical first-line header validation and binds `source-sha256`,
    `extras-sha256`, and `body-sha256` via `integrity-sha256`:
    - Missing marker -> `unmanaged`
    - Marker present with any edited/malformed header field (including single hex
      digit edits in `source-sha256`, `extras-sha256`, `body-sha256`, or
      `integrity-sha256`) -> `hand-edited`
    - Body digest mismatch -> `hand-edited`
    - Exact match -> `current`, otherwise -> `stale`
    """
    first, sep, body = target_text.partition("\n")
    if MARKER not in first:
        return "unmanaged"
    if not sep:
        return "hand-edited"
    match = _HEADER_RE.fullmatch(first)
    if match is None:
        return "hand-edited"
    source_sha, extras_sha, body_sha, integrity_sha = match.groups()
    if _integrity_sha256(source_sha, extras_sha, body_sha) != integrity_sha:
        return "hand-edited"
    if sha256_text(body) != body_sha:
        return "hand-edited"
    return "current" if target_text == expected else "stale"


def _validate_lock_timeout(lock_timeout: float) -> None:
    if isinstance(lock_timeout, bool) or not isinstance(lock_timeout, (int, float)):
        raise RulesUnknown("lock_timeout must be a finite number between 0 and 3600")
    if isinstance(lock_timeout, int):
        if not 0 <= lock_timeout <= 3600:
            raise RulesUnknown("lock_timeout must be finite and between 0 and 3600")
        return
    try:
        if not math.isfinite(lock_timeout) or not 0 <= lock_timeout <= 3600:
            raise RulesUnknown("lock_timeout must be finite and between 0 and 3600")
    except OverflowError as exc:
        raise RulesUnknown("lock_timeout must be finite and between 0 and 3600") from exc


def _display_path(path: Path, home: Path) -> str:
    try:
        rel = path.relative_to(home)
        return f"~/{rel.as_posix()}" if rel.parts else "~"
    except ValueError:
        return str(path)


def _validate_abs_path(path: Path, label: str) -> None:
    raw = str(path)
    if not path.is_absolute() or ".." in path.parts or "\0" in raw:
        raise RulesUnknown(f"{label} path must be absolute without traversal")


def _paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _expand_tilde(item: str, home: Path) -> str:
    if item == "~":
        return str(home)
    if item.startswith("~/"):
        return str(home) + item[1:]
    return item


def _raw_prefix_physical_paths(raw: str) -> tuple[Path, ...]:
    """Compute physical paths for raw path and its pre-normpath symlinked ancestors."""
    candidates: list[Path] = []
    p = Path(raw)
    if not p.is_absolute():
        p = Path(os.getcwd()) / p
    # Exact physical resolution (resolves symlinks before `..`)
    candidates.append(Path(os.path.realpath(str(p))))
    # Lexical normalized path (collapses `..` before symlink resolution)
    candidates.append(Path(os.path.normpath(str(p))))
    return tuple(candidates)


def _deferred_matches(item: str, home: Path, targets: tuple[Path, ...]) -> bool:
    if "\0" in item:
        raise RulesUnknown("deferred surface contains invalid NUL byte")
    raw = _expand_tilde(item, home)
    item_paths = _raw_prefix_physical_paths(raw)
    for loc in targets:
        loc_lex = Path(os.path.normpath(os.path.abspath(str(loc))))
        loc_phys = Path(os.path.realpath(str(loc)))
        for cand in item_paths:
            if _paths_overlap(cand, loc_lex) or _paths_overlap(cand, loc_phys):
                return True
    return False


def _check_deferred(home: Path, qwen_dir: Path, deferred: tuple[str, ...]) -> None:
    targets = (
        qwen_dir / "QWEN.md",
        qwen_dir / ".cpp-skill-install.lock",
        qwen_dir / "QWEN.local.md",
    )
    for item in deferred:
        if item and _deferred_matches(item, home, targets):
            raise RulesRefused("Qwen global rules surface deferred by request")


def _open_child_dir(parent_fd: int, name: str, *, create: bool, mode: int = 0o755) -> int | None:
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            return None
        try:
            os.mkdir(name, mode, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError as exc:
            raise RulesUnknown(f"cannot create directory {name!r}: {exc.strerror or type(exc).__name__}") from exc
        try:
            return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise RulesUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
            raise RulesUnknown(f"cannot open directory {name!r}: {exc.strerror or type(exc).__name__}") from exc
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise RulesUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
        raise RulesUnknown(f"cannot open directory {name!r}: {exc.strerror or type(exc).__name__}") from exc


@contextmanager
def _open_dir_confined(target: Path, *, create: bool, label: str) -> Iterator[int | None]:
    """Descend from `/` through EVERY component of `target` using `O_NOFOLLOW`."""
    _validate_abs_path(target, label)
    parts = [p for p in target.parts[1:] if p and p != "/"]
    cur_fd: int | None = None
    try:
        cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise RulesUnknown(f"cannot open filesystem root: {exc.strerror or type(exc).__name__}") from exc
    try:
        for part in parts:
            next_fd = _open_child_dir(cur_fd, part, create=create, mode=0o755)
            os.close(cur_fd)
            cur_fd = next_fd
            if cur_fd is None:
                yield None
                return
        yield cur_fd
    finally:
        if cur_fd is not None:
            os.close(cur_fd)


def _read_regular_bytes(dir_fd: int, name: str, label: str) -> tuple[bytes | None, int | None]:
    """Read a regular file non-blockingly without following symlinks (prevents FIFO hangs)."""
    try:
        fd = os.open(name, _FILE_READ_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise RulesUnknown(f"{label}: symlink target refused") from exc
        raise RulesUnknown(f"{label}: cannot open ({exc.strerror or type(exc).__name__})") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise RulesUnknown(f"{label}: non-regular file refused (FIFO/socket/device/directory)")
        if info.st_size > MAX_RULE_BYTES:
            raise RulesUnknown(f"{label}: exceeds maximum supported size ({MAX_RULE_BYTES} bytes)")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_RULE_BYTES:
                raise RulesUnknown(f"{label}: exceeds maximum supported size ({MAX_RULE_BYTES} bytes)")
            chunks.append(chunk)
        return b"".join(chunks), stat.S_IMODE(info.st_mode)
    except OSError as exc:
        raise RulesUnknown(f"{label}: read failed ({exc.strerror or type(exc).__name__})") from exc
    finally:
        os.close(fd)


def _read_regular_text(dir_fd: int, name: str, label: str) -> tuple[str | None, bytes | None, int | None]:
    raw, mode = _read_regular_bytes(dir_fd, name, label)
    if raw is None:
        return None, None, None
    try:
        return raw.decode("utf-8"), raw, mode
    except UnicodeDecodeError as exc:
        raise RulesUnknown(f"{label}: invalid UTF-8") from exc


def _stat_sig(dir_fd: int, name: str) -> tuple[int, int, int, int] | None:
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RulesUnknown(f"cannot inspect {name!r}: {exc.strerror or type(exc).__name__}") from exc
    return (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _snapshot_meta(
    claude_fd: int | None, qwen_fd: int
) -> tuple[tuple[int, int, int, int] | None, tuple[int, int, int, int] | None,
          tuple[int, int, int, int] | None, tuple[int, int, int, int] | None, bool]:
    src_sig = _stat_sig(claude_fd, "CLAUDE.md") if claude_fd is not None else None
    tgt_sig = _stat_sig(qwen_fd, "QWEN.md")
    ext_sig = _stat_sig(qwen_fd, "QWEN.local.md")
    agt_sig = _stat_sig(qwen_fd, "AGENTS.md")
    lock_present = _stat_sig(qwen_fd, ".cpp-skill-install.lock") is not None
    return (src_sig, tgt_sig, ext_sig, agt_sig, lock_present)


@contextmanager
def _coordination_lock(qwen_fd: int, *, write: bool, timeout: float = 5.0) -> Iterator[bool]:
    """Acquire `.cpp-skill-install.lock` inside `qwen_fd` before reading inputs or target."""
    _validate_lock_timeout(timeout)
    lock_name = ".cpp-skill-install.lock"
    flags = (os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK) if write else _FILE_READ_FLAGS
    try:
        if write:
            fd = os.open(lock_name, flags, 0o600, dir_fd=qwen_fd)
        else:
            fd = os.open(lock_name, flags, dir_fd=qwen_fd)
    except FileNotFoundError:
        if not write:
            yield False
            return
        raise RulesUnknown("cannot create coordination lock")
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise RulesUnknown("coordination lock symlink refused") from exc
        raise RulesUnknown(f"cannot open coordination lock: {exc.strerror or type(exc).__name__}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise RulesUnknown("coordination lock is not a regular file")
        op = (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                fcntl.flock(fd, op)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise RulesUnknown("coordination lock unavailable (busy)") from exc
                time.sleep(0.02)
            except OSError as exc:
                raise RulesUnknown(f"coordination lock error: {exc.strerror or type(exc).__name__}") from exc
        try:
            yield True
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(fd)


def _current_umask_file_mode() -> int:
    current = os.umask(0o022)
    os.umask(current)
    return (0o666 & ~current) & 0o644


def _write_atomic_file(dir_fd: int, name: str, content: bytes, *, mode: int) -> None:
    if "/" in name or "\\" in name or "\0" in name or name in ("", ".", ".."):
        raise RulesUnknown(f"unsafe filename {name!r}")
    try:
        existing = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        existing = None
    except OSError as exc:
        raise RulesUnknown(f"cannot inspect {name!r}: {exc.strerror or type(exc).__name__}") from exc
    if existing is not None:
        if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode):
            raise RulesUnknown(f"{name!r}: symlink or non-regular destination refused")

    safe_mode = mode & 0o644
    tmp_name = f".{name}.cpp-tmp-{uuid.uuid4().hex}"
    try:
        fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
    except OSError as exc:
        raise RulesUnknown(f"cannot stage {name!r}: {exc.strerror or type(exc).__name__}") from exc
    try:
        try:
            view = memoryview(content)
            written = 0
            while written < len(view):
                written += os.write(fd, view[written:])
            os.fchmod(fd, safe_mode)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
    except OSError as exc:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise RulesUnknown(f"cannot write {name!r}: {exc.strerror or type(exc).__name__}") from exc
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _write_backup(qwen_fd: int, raw: bytes, *, source_mode: int | None) -> str:
    """Create a unique pre-adoption backup preserving restrictive owner mode (`existing & 0o600`)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_mode = (source_mode & 0o600) if source_mode is not None else 0o600
    for idx in range(1000):
        name = f"QWEN.md.pre-cpp-{stamp}" + (f"-{idx}" if idx else "")
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=qwen_fd)
        except FileExistsError:
            continue
        except OSError as exc:
            raise RulesUnknown(f"cannot create backup {name!r}: {exc.strerror or type(exc).__name__}") from exc
        try:
            view = memoryview(raw)
            written = 0
            while written < len(view):
                written += os.write(fd, view[written:])
            os.fchmod(fd, backup_mode)
            os.fsync(fd)
        except OSError as exc:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(name, dir_fd=qwen_fd)
            except OSError:
                pass
            raise RulesUnknown(f"cannot write backup {name!r}: {exc.strerror or type(exc).__name__}") from exc
        else:
            os.close(fd)
            try:
                os.fsync(qwen_fd)
            except OSError:
                pass
            return name
    raise RulesUnknown("no free backup name available for QWEN.md")


def _read_inputs_locked(
    home: Path, qwen_fd: int
) -> tuple[str, str | None, str | None, bytes | None, int | None, bool]:
    """Read source, optional extras, target, and optional AGENTS.md under confinement."""
    with _open_dir_confined(home / ".claude", create=False, label="claude config dir") as claude_fd:
        if claude_fd is None:
            raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; directory is absent")
        source_text, _src_raw, _src_mode = _read_regular_text(claude_fd, "CLAUDE.md", "CLAUDE.md")
    if source_text is None:
        raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; file is absent")
    extras_text, _ext_raw, _ext_mode = _read_regular_text(qwen_fd, "QWEN.local.md", "QWEN.local.md")
    target_text, target_raw, target_mode = _read_regular_text(qwen_fd, "QWEN.md", "QWEN.md")
    agents_text, _agt_raw, _agt_mode = _read_regular_text(qwen_fd, "AGENTS.md", "AGENTS.md")
    coexisting_agents = bool(agents_text is not None and agents_text.strip())
    return source_text, extras_text, target_text, target_raw, target_mode, coexisting_agents


def _read_consistent_check(
    home: Path, qwen_fd: int, *, lock_timeout: float
) -> tuple[str, str | None, str | None, bool]:
    """Read inputs under LOCK_SH if lock exists, or via consistent snapshot if lock is absent."""
    for _attempt in range(2):
        with _coordination_lock(qwen_fd, write=False, timeout=lock_timeout) as locked:
            if locked:
                src, ext, tgt, _raw, _mode, coexisting = _read_inputs_locked(home, qwen_fd)
                return src, ext, tgt, coexisting
            with _open_dir_confined(home / ".claude", create=False, label="claude config dir") as claude_fd:
                before = _snapshot_meta(claude_fd, qwen_fd)
                if before[4]:
                    continue
                if claude_fd is None:
                    raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; directory is absent")
                src, _sraw, _smode = _read_regular_text(claude_fd, "CLAUDE.md", "CLAUDE.md")
                if src is None:
                    raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; file is absent")
                ext, _eraw, _emode = _read_regular_text(qwen_fd, "QWEN.local.md", "QWEN.local.md")
                tgt, _traw, _tmode = _read_regular_text(qwen_fd, "QWEN.md", "QWEN.md")
                agt, _araw, _amode = _read_regular_text(qwen_fd, "AGENTS.md", "AGENTS.md")
                tgt_after, _traw2, _tmode2 = _read_regular_text(qwen_fd, "QWEN.md", "QWEN.md")
                src_after, _sraw2, _smode2 = _read_regular_text(claude_fd, "CLAUDE.md", "CLAUDE.md")
                after = _snapshot_meta(claude_fd, qwen_fd)
                if not after[4] and before == after and tgt_after == tgt and src_after == src:
                    return src, ext, tgt, bool(agt is not None and agt.strip())
    raise RulesUnknown("concurrent mutation detected during read-only check")


def check_qwen_global_rules(
    home: Path,
    *,
    qwen_dir: Path | None = None,
    selected: str = "auto",
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> QwenGlobalRulesReport:
    """Report-only fidelity check for `~/.qwen/QWEN.md` against `~/.claude/CLAUDE.md`."""
    resolved_qwen = (home / ".qwen") if qwen_dir is None else qwen_dir
    target_rel = _display_path(resolved_qwen / "QWEN.md", home)
    source_rel = "~/.claude/CLAUDE.md"
    runtime_note = "unknown (static config check only; live Qwen session not probed)"
    if selected not in ("auto", "yes", "no"):
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="check", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=f"invalid selected mode {selected!r}",
        )
    if selected == "no":
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="check", verdict="not-applicable", action="not-attempted",
            exit_code=EXIT_NA, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason="Qwen global rules explicitly deselected",
        )
    try:
        _validate_lock_timeout(lock_timeout)
        _validate_abs_path(home, "home")
        _validate_abs_path(resolved_qwen, "qwen config dir")
        _check_deferred(home, resolved_qwen, deferred)
        # Validate home confinement first so symlinked --home or ancestors are always refused.
        with _open_dir_confined(home, create=False, label="home") as _home_fd:
            pass
        with _open_dir_confined(resolved_qwen, create=False, label="qwen config dir") as qwen_fd:
            if qwen_fd is None:
                if selected == "auto":
                    return QwenGlobalRulesReport(
                        schema=1, harness="qwen", operation="check", verdict="not-applicable",
                        action="not-attempted", exit_code=EXIT_NA, target_path=target_rel,
                        source_path=source_rel, extras_present=False, coexisting_agents_md=False,
                        runtime_effectiveness=runtime_note,
                        reason=(
                            f"{_display_path(resolved_qwen, home)} directory does not exist"
                            " - Qwen is not set up on this host"
                        ),
                    )
                # selected == "yes": confirm source is readable before reporting absent.
                with _open_dir_confined(home / ".claude", create=False, label="claude config dir") as claude_fd:
                    if claude_fd is None:
                        raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; directory is absent")
                    src_text, _sraw, _smode = _read_regular_text(claude_fd, "CLAUDE.md", "CLAUDE.md")
                if src_text is None:
                    raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; file is absent")
                return QwenGlobalRulesReport(
                    schema=1, harness="qwen", operation="check", verdict="absent", action="not-attempted",
                    exit_code=EXIT_DRIFT, target_path=target_rel, source_path=source_rel,
                    extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
                    reason=f"{_display_path(resolved_qwen, home)} directory is absent while explicitly selected",
                )
            source_text, extras_text, target_text, coexisting_agents = _read_consistent_check(
                home, qwen_fd, lock_timeout=lock_timeout
            )
            expected = build_rules(source_text, extras_text)
            if len(expected.encode("utf-8")) > MAX_RULE_BYTES:
                raise RulesUnknown(f"built QWEN.md exceeds maximum supported size ({MAX_RULE_BYTES} bytes)")
            if target_text is None:
                verdict = "absent"
            else:
                verdict = classify_rules(target_text, expected)
            code = EXIT_OK if verdict == "current" else EXIT_DRIFT
            reason = "" if code == EXIT_OK else f"QWEN.md is {verdict} against CLAUDE.md"
            return QwenGlobalRulesReport(
                schema=1, harness="qwen", operation="check", verdict=verdict, action="not-attempted",
                exit_code=code, target_path=target_rel, source_path=source_rel,
                extras_present=bool(extras_text is not None and extras_text.strip()),
                coexisting_agents_md=coexisting_agents, runtime_effectiveness=runtime_note,
                reason=reason,
            )
    except RulesRefused as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="check", verdict="unmanaged", action="refused",
            exit_code=EXIT_DRIFT, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=str(exc),
        )
    except RulesUnknown as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="check", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=str(exc),
        )
    except OSError as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="check", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=f"filesystem error ({exc.strerror or type(exc).__name__})",
        )


def _write_under_locked_dir(
    home: Path,
    resolved_qwen: Path,
    qwen_fd: int,
    *,
    adopt: bool,
    lock_timeout: float,
    target_rel: str,
    source_rel: str,
    runtime_note: str,
) -> QwenGlobalRulesReport:
    with _coordination_lock(qwen_fd, write=True, timeout=lock_timeout):
        source_text, extras_text, target_text, target_raw, target_mode, coexisting_agents = (
            _read_inputs_locked(home, qwen_fd)
        )
        expected = build_rules(source_text, extras_text)
        expected_bytes = expected.encode("utf-8")
        if len(expected_bytes) > MAX_RULE_BYTES:
            raise RulesUnknown(f"built QWEN.md exceeds maximum supported size ({MAX_RULE_BYTES} bytes)")
        extras_present = bool(extras_text is not None and extras_text.strip())
        backup_name: str | None = None

        if target_text is not None:
            verdict = classify_rules(target_text, expected)
            if verdict == "current":
                return QwenGlobalRulesReport(
                    schema=1, harness="qwen", operation="write", verdict="current",
                    action="unchanged", exit_code=EXIT_OK, target_path=target_rel,
                    source_path=source_rel, extras_present=extras_present,
                    coexisting_agents_md=coexisting_agents, runtime_effectiveness=runtime_note,
                )
            if verdict in ("unmanaged", "hand-edited"):
                if not adopt:
                    return QwenGlobalRulesReport(
                        schema=1, harness="qwen", operation="write", verdict=verdict,
                        action="refused", exit_code=EXIT_DRIFT, target_path=target_rel,
                        source_path=source_rel, extras_present=extras_present,
                        coexisting_agents_md=coexisting_agents, runtime_effectiveness=runtime_note,
                        reason=f"QWEN.md is {verdict}; pass --adopt to back up and replace",
                    )
                if target_raw is not None:
                    backup_name = _write_backup(qwen_fd, target_raw, source_mode=target_mode)

        umask_mode = _current_umask_file_mode()
        write_mode = (target_mode & umask_mode) if target_mode is not None else umask_mode
        _write_atomic_file(qwen_fd, "QWEN.md", expected_bytes, mode=write_mode)
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="current",
            action="wrote", exit_code=EXIT_OK, target_path=target_rel,
            source_path=source_rel, extras_present=extras_present,
            coexisting_agents_md=coexisting_agents, runtime_effectiveness=runtime_note,
            backup_path=_display_path(resolved_qwen / backup_name, home) if backup_name is not None else None,
        )


def write_qwen_global_rules(
    home: Path,
    *,
    qwen_dir: Path | None = None,
    adopt: bool = False,
    selected: str = "auto",
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> QwenGlobalRulesReport:
    """Build and atomically write `~/.qwen/QWEN.md` under `~/.qwen/.cpp-skill-install.lock`."""
    resolved_qwen = (home / ".qwen") if qwen_dir is None else qwen_dir
    target_rel = _display_path(resolved_qwen / "QWEN.md", home)
    source_rel = "~/.claude/CLAUDE.md"
    runtime_note = "unknown (static config write only; live Qwen session not probed)"
    if selected not in ("auto", "yes", "no"):
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=f"invalid selected mode {selected!r}",
        )
    if selected == "no":
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="not-applicable", action="not-attempted",
            exit_code=EXIT_NA, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason="Qwen global rules explicitly deselected",
        )
    try:
        _validate_lock_timeout(lock_timeout)
        _validate_abs_path(home, "home")
        _validate_abs_path(resolved_qwen, "qwen config dir")
        _check_deferred(home, resolved_qwen, deferred)
        with _open_dir_confined(home, create=False, label="home") as _home_fd:
            pass
        # Open existing qwen dir first so LOCK_EX is acquired BEFORE reading CLAUDE.md
        # whenever the directory already exists (including --selected yes).
        with _open_dir_confined(resolved_qwen, create=False, label="qwen config dir") as existing_qwen_fd:
            if existing_qwen_fd is not None:
                return _write_under_locked_dir(
                    home,
                    resolved_qwen,
                    existing_qwen_fd,
                    adopt=adopt,
                    lock_timeout=lock_timeout,
                    target_rel=target_rel,
                    source_rel=source_rel,
                    runtime_note=runtime_note,
                )
        if selected != "yes":
            return QwenGlobalRulesReport(
                schema=1, harness="qwen", operation="write", verdict="not-applicable",
                action="not-attempted", exit_code=EXIT_NA, target_path=target_rel,
                source_path=source_rel, extras_present=False, coexisting_agents_md=False,
                runtime_effectiveness=runtime_note,
                reason=(
                    f"{_display_path(resolved_qwen, home)} directory does not exist"
                    " - Qwen is not set up here; nothing written"
                ),
            )
        # Only when qwen dir is genuinely absent (ENOENT) under --selected yes:
        # preflight source readability before creating the directory.
        with _open_dir_confined(home / ".claude", create=False, label="claude config dir") as pre_claude_fd:
            if pre_claude_fd is None:
                raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; directory is absent")
            pre_src, _psraw, _psmode = _read_regular_text(pre_claude_fd, "CLAUDE.md", "CLAUDE.md")
            if pre_src is None:
                raise RulesUnknown("cannot read ~/.claude/CLAUDE.md; file is absent")
        with _open_dir_confined(resolved_qwen, create=True, label="qwen config dir") as created_qwen_fd:
            if created_qwen_fd is None:
                raise RulesUnknown(f"cannot create {_display_path(resolved_qwen, home)} directory")
            return _write_under_locked_dir(
                home,
                resolved_qwen,
                created_qwen_fd,
                adopt=adopt,
                lock_timeout=lock_timeout,
                target_rel=target_rel,
                source_rel=source_rel,
                runtime_note=runtime_note,
            )
    except RulesRefused as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="unmanaged", action="refused",
            exit_code=EXIT_DRIFT, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=str(exc),
        )
    except RulesUnknown as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=str(exc),
        )
    except OSError as exc:
        return QwenGlobalRulesReport(
            schema=1, harness="qwen", operation="write", verdict="unknown", action="not-attempted",
            exit_code=EXIT_UNKNOWN, target_path=target_rel, source_path=source_rel,
            extras_present=False, coexisting_agents_md=False, runtime_effectiveness=runtime_note,
            reason=f"filesystem error ({exc.strerror or type(exc).__name__})",
        )


def render_human(report: QwenGlobalRulesReport, *, quiet: bool = False) -> str:
    if quiet:
        return f"QWEN_GLOBAL_RULES: {report.verdict}"
    lines: list[str] = []
    qwen_dir_disp = report.target_path.rsplit("/", 1)[0] if "/" in report.target_path else "~/.qwen"
    if report.coexisting_agents_md:
        lines.append(
            f"NOTE: {qwen_dir_disp}/AGENTS.md is non-empty and loads alongside {report.target_path}"
            " in Qwen Code 0.15.10; review for duplicate or conflicting rules."
        )
    if report.backup_path:
        lines.append(f"BACKUP: {report.backup_path}")
    if report.operation == "write":
        if report.action == "wrote":
            suffix = f" + {qwen_dir_disp}/QWEN.local.md" if report.extras_present else ""
            lines.append(f"WROTE: {report.target_path} from {report.source_path}{suffix}")
        elif report.reason:
            lines.append(f"NOTE: {report.reason}")
        lines.append(f"QWEN_GLOBAL_RULES_WRITE: {report.action}")
        lines.append(f"QWEN_GLOBAL_RULES: {report.verdict}")
    else:
        if report.reason and report.verdict != "current":
            lines.append(f"NOTE: {report.reason}")
        lines.append(f"QWEN_GLOBAL_RULES: {report.verdict}")
    return "\n".join(lines)
