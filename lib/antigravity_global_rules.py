"""Build and verify Antigravity Option B global rules from Claude's global CLAUDE.md (#1890).

Under ADR 0014 Option B, standalone Antigravity global rules live at
``~/.gemini/config/GEMINI.md`` (with optional host-local additions in
``~/.gemini/config/GEMINI.local.md``). User-authored ``GEMINI.md`` and
``AGENTS.md`` files are never overwritten without explicit ``--adopt``, and no
symlinks are created or followed.

Hard size enforcement: B2 probe measurements (#1887) showed a 23,800-byte rule
file loading completely while a 26,000-byte rule file silently dropped its tail
(exit 0, empty stderr) past the documented 24,000-byte per-file ceiling. This
module enforces ``AGY_RULE_MAX_BYTES = 23_800`` at BOTH build and installation
time and fails closed rather than silently truncating. The documented 20,000-token
aggregate rules budget remains unmeasured and is reported explicitly as such.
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
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MARKER = "cpp-antigravity-global-rules"
EXTRAS_HEADING = "## Antigravity-only additions"
AGY_RULE_MAX_BYTES = 23_800
AGY_DOCUMENTED_CEILING = 24_000
AGY_AGGREGATE_TOKEN_BUDGET = 20_000
MAX_LOCK_TIMEOUT = 3600.0
_MAX_READ_BYTES = 16 * 1024 * 1024
_SYSTEM_ROOT_ALIASES = frozenset({"tmp", "var", "home", "etc", "private"})

EXIT_OK, EXIT_DRIFT, EXIT_UNKNOWN, EXIT_NA = 0, 3, 4, 5

_DIR_NOFOLLOW = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
_FILE_NOFOLLOW = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)

_HEADER_RE = re.compile(
    r"^<!-- "
    + re.escape(MARKER)
    + r": built by claude-power-pack scripts/antigravity-global-rules\.py; "
    + r"source-sha256=(?P<source>[0-9a-f]{64}); "
    + r"extras-sha256=(?P<extras>[0-9a-f]{64}|none); "
    + r"body-sha256=(?P<body>[0-9a-f]{64}) -->\Z"
)


class OversizeRuleError(ValueError):
    """Raised when the built global rules exceed AGY_RULE_MAX_BYTES."""

    def __init__(self, actual_bytes: int, max_bytes: int = AGY_RULE_MAX_BYTES) -> None:
        self.actual_bytes = actual_bytes
        self.max_bytes = max_bytes
        super().__init__(
            f"global rules payload is {actual_bytes} bytes, exceeding the {max_bytes}-byte "
            f"ceiling (below AGY's {AGY_DOCUMENTED_CEILING}-byte truncation limit; "
            f"aggregate {AGY_AGGREGATE_TOKEN_BUDGET}-token budget remains unmeasured; "
            "refusing without truncation)"
        )


@dataclass(frozen=True)
class GlobalRulesOutcome:
    mode: str
    verdict: str
    exit_code: int
    source: str
    target: str
    extras: str
    expected_bytes: int | None = None
    target_bytes: int | None = None
    max_bytes: int = AGY_RULE_MAX_BYTES
    aggregate_budget_measured: bool = False
    backup: str | None = None
    notes: tuple[str, ...] = ()
    advisories: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_lock_timeout(timeout: float) -> float:
    """Require a finite lock timeout within [0, MAX_LOCK_TIMEOUT]."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout < 0
        or timeout > MAX_LOCK_TIMEOUT
    ):
        raise ValueError(
            f"lock timeout must be finite and between 0 and {int(MAX_LOCK_TIMEOUT)} seconds (got {timeout!r})"
        )
    return float(timeout)


def _normalize_absolute(path: Path) -> Path:
    expanded = Path(os.path.expanduser(str(path)))
    if not expanded.is_absolute():
        expanded = Path.cwd() / expanded
    if ".." in expanded.parts or "\0" in str(expanded):
        raise OSError(errno.EINVAL, f"unsafe path traversal or null byte: {path}")
    return expanded


def paths(home: Path, agy_config: Path | None = None) -> tuple[Path, Path, Path, Path, Path]:
    """Return (source, target, extras, lock, companion_agents) paths without resolving symlinks."""
    base_home = _normalize_absolute(home)
    config_dir = _normalize_absolute(agy_config) if agy_config is not None else base_home / ".gemini" / "config"
    return (
        base_home / ".claude" / "CLAUDE.md",
        config_dir / "GEMINI.md",
        config_dir / "GEMINI.local.md",
        config_dir / ".cpp-skill-install.lock",
        config_dir / "AGENTS.md",
    )


def _open_dir_nofollow(path: Path, *, create: bool = False) -> int:
    """Open ``path`` by walking components with O_NOFOLLOW from filesystem root.

    Permits only top-level OS root aliases (e.g. ``/var`` -> ``/private/var`` on macOS
    or ``/home`` -> ``/var/home`` on ostree Linux) when descending deeper; refuses any
    user-controlled symlinked home, parent, or target directory with ``ELOOP``.
    """
    abs_path = _normalize_absolute(path)
    parts = abs_path.parts
    if not parts or parts[0] != "/":
        raise OSError(errno.EINVAL, f"expected absolute POSIX path: {path}")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        rel_parts = parts[1:]
        for idx, part in enumerate(rel_parts):
            is_top_system_alias = (
                idx == 0 and len(rel_parts) > 1 and part in _SYSTEM_ROOT_ALIASES
            )
            flags = (os.O_RDONLY | os.O_DIRECTORY) if is_top_system_alias else _DIR_NOFOLLOW
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(part, _DIR_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _check_home_not_symlink(base_home: Path) -> str | None:
    """Return an error note if ``base_home`` itself or an ancestor below OS root is a symlink/unusable."""
    try:
        fd = _open_dir_nofollow(base_home, create=False)
    except OSError as exc:
        return f"cannot safely open home directory {base_home}: {exc}"
    os.close(fd)
    return None


def _read_regular_at(dir_fd: int, name: str) -> tuple[str, str | None, int | None, str]:
    """Read a regular UTF-8 file from ``dir_fd`` without following symlinks or blocking on FIFOs.

    Returns ``(status, text, mode, detail)`` where ``status`` is ``"ok"``, ``"absent"`` (only
    on genuine ``ENOENT``), or ``"error"`` (symlink/FIFO/permission/non-UTF-8/other OSError).
    """
    try:
        fd = os.open(name, _FILE_NOFOLLOW, dir_fd=dir_fd)
    except FileNotFoundError:
        return "absent", None, None, f"{name} does not exist"
    except OSError as exc:
        return "error", None, None, f"cannot open {name}: {exc}"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return "error", None, None, f"{name} is not a regular file"
        if info.st_size > _MAX_READ_BYTES:
            return "error", None, None, f"{name} exceeds maximum readable size ({_MAX_READ_BYTES} bytes)"
        with os.fdopen(fd, "rb", closefd=False) as handle:
            raw = handle.read(_MAX_READ_BYTES + 1)
        if len(raw) > _MAX_READ_BYTES:
            return "error", None, None, f"{name} exceeds maximum readable size ({_MAX_READ_BYTES} bytes)"
        return "ok", raw.decode("utf-8"), stat.S_IMODE(info.st_mode), ""
    except (OSError, UnicodeDecodeError) as exc:
        return "error", None, None, f"cannot read {name}: {exc}"
    finally:
        os.close(fd)


def source_status(home: Path) -> tuple[str, str | None, str]:
    """Inspect ``~/.claude/CLAUDE.md`` via O_NOFOLLOW; returns ``(status, text, detail)``.

    ``status`` is ``"ok"``, ``"absent"`` (only on genuine ``ENOENT`` of ``.claude`` or
    ``CLAUDE.md`` under a verified non-symlink home), or ``"error"`` (symlink/EACCES/FIFO/invalid UTF-8).
    """
    try:
        base_home = _normalize_absolute(home)
    except OSError as exc:
        return "error", None, str(exc)
    home_err = _check_home_not_symlink(base_home)
    if home_err is not None:
        return "error", None, home_err
    claude_dir = base_home / ".claude"
    try:
        claude_fd = _open_dir_nofollow(claude_dir, create=False)
    except FileNotFoundError:
        return "absent", None, f"{claude_dir / 'CLAUDE.md'} does not exist"
    except OSError as exc:
        return "error", None, f"cannot open {claude_dir}: {exc}"
    try:
        status, text, _mode, detail = _read_regular_at(claude_fd, "CLAUDE.md")
        return status, text, detail
    finally:
        os.close(claude_fd)


def target_status(home: Path, agy_config: Path | None = None) -> tuple[str, str]:
    """Inspect whether ``GEMINI.md`` exists via O_NOFOLLOW; returns ``(status, detail)``.

    ``status`` is ``"present"``, ``"absent"`` (only on genuine ``ENOENT`` of
    ``.gemini``/``config``/``GEMINI.md`` under a verified non-symlink home), or
    ``"error"`` (symlink/EACCES/FIFO/other OSError).
    """
    try:
        base_home = _normalize_absolute(home)
        _src, target, _ext, _lock, _agents = paths(base_home, agy_config)
    except OSError as exc:
        return "error", str(exc)
    home_err = _check_home_not_symlink(base_home)
    if home_err is not None:
        return "error", home_err
    try:
        cfg_fd = _open_dir_nofollow(target.parent, create=False)
    except FileNotFoundError:
        return "absent", f"{target} does not exist"
    except OSError as exc:
        return "error", f"cannot open {target.parent}: {exc}"
    try:
        try:
            info = os.stat(target.name, dir_fd=cfg_fd, follow_symlinks=False)
        except FileNotFoundError:
            return "absent", f"{target} does not exist"
        except OSError as exc:
            return "error", f"cannot inspect {target}: {exc}"
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            return "error", f"{target} is a symlink or non-regular file"
        return "present", ""
    finally:
        os.close(cfg_fd)


def render_body(source: str, extras: str | None) -> str:
    """Deterministic body after the generated header line."""
    parts = [
        "<!-- Generated - do not edit. Shared rules: edit ~/.claude/CLAUDE.md.",
        "     Antigravity-only rules: edit ~/.gemini/config/GEMINI.local.md.",
        "     Then run `make antigravity-global-rules` in claude-power-pack. -->",
        "",
        source.rstrip("\n"),
        "",
    ]
    if extras is not None and extras.strip():
        parts += ["", EXTRAS_HEADING, "", extras.strip("\n"), ""]
    return "\n".join(parts)


def header(source: str, extras: str | None, body: str) -> str:
    extras_sha = sha256(extras) if extras is not None else "none"
    return (
        f"<!-- {MARKER}: built by claude-power-pack scripts/antigravity-global-rules.py;"
        f" source-sha256={sha256(source)}; extras-sha256={extras_sha};"
        f" body-sha256={sha256(body)} -->\n"
    )


def render(source: str, extras: str | None) -> str:
    """Render header + body without raising on size (for diagnostics)."""
    body = render_body(source, extras)
    return header(source, extras, body) + body


def build(source: str, extras: str | None, *, max_bytes: int = AGY_RULE_MAX_BYTES) -> str:
    """Build the complete global rules payload, failing closed above ``max_bytes``.

    Callers may tighten ``max_bytes`` below ``AGY_RULE_MAX_BYTES`` (23,800 bytes)
    but may never raise it above the hard ceiling.
    """
    if type(max_bytes) is not int or max_bytes <= 0 or max_bytes > AGY_RULE_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be an integer between 1 and {AGY_RULE_MAX_BYTES} (got {max_bytes!r})"
        )
    rendered = render(source, extras)
    size = len(rendered.encode("utf-8"))
    if size > max_bytes:
        raise OversizeRuleError(size, max_bytes)
    return rendered


def parse_header(text: str) -> dict[str, str] | None:
    """Parse ONLY an exact, canonical generated header line (zero extra leading/trailing text)."""
    first, sep, _ = text.partition("\n")
    if not sep:
        return None
    match = _HEADER_RE.fullmatch(first)
    if match is None:
        return None
    return {
        "source-sha256": match.group("source"),
        "extras-sha256": match.group("extras"),
        "body-sha256": match.group("body"),
    }


def classify(target_text: str, expected: str) -> str:
    first, sep, body = target_text.partition("\n")
    if MARKER not in first:
        return "unmanaged"
    fields = parse_header(target_text)
    if fields is None or not sep:
        return "hand-edited"
    if sha256(body) != fields["body-sha256"]:
        return "hand-edited"
    return "current" if target_text == expected else "stale"


@contextmanager
def _advisory_lock_fd(cfg_fd: int, lock_name: str, *, write: bool, timeout: float = 5.0) -> Iterator[bool]:
    """Acquire CPP's advisory lock inside ``cfg_fd`` without following symlinks.

    Read-only checks never create the lock file; if it already exists, they take
    a bounded LOCK_SH. Writes take a bounded LOCK_EX with O_NOFOLLOW.
    """
    bounded = validate_lock_timeout(timeout)
    flags = getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK | (
        (os.O_RDWR | os.O_CREAT) if write else os.O_RDONLY
    )
    try:
        fd = os.open(lock_name, flags, 0o600, dir_fd=cfg_fd)
    except FileNotFoundError:
        if write:
            raise
        yield False
        return
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, f"lock path is not a regular file: {lock_name}")
        mode = (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = time.monotonic() + bounded
        while True:
            try:
                fcntl.flock(fd, mode)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out waiting for lock {lock_name}") from exc
                time.sleep(0.01)
        yield True
    finally:
        os.close(fd)


def _write_atomic_fd(cfg_fd: int, target_name: str, text: str) -> None:
    """Install-time guarded atomic write inside ``cfg_fd`` respecting process umask."""
    encoded = text.encode("utf-8")
    # Independent install-time hard ceiling guard on the exact bytes about to be written.
    if len(encoded) > AGY_RULE_MAX_BYTES:
        raise OversizeRuleError(len(encoded), AGY_RULE_MAX_BYTES)
    try:
        existing = os.stat(target_name, dir_fd=cfg_fd, follow_symlinks=False)
        if stat.S_ISLNK(existing.st_mode):
            raise OSError(errno.ELOOP, f"refusing to write through symlink {target_name}")
    except FileNotFoundError:
        pass
    tmp_name = f".{target_name}.{uuid.uuid4().hex}"
    # Mode 0o666 lets the kernel apply the process umask directly (thread-safe; never broadens umask 077).
    fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o666, dir_fd=cfg_fd)
    try:
        with os.fdopen(fd, "wb", closefd=False) as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target_name, src_dir_fd=cfg_fd, dst_dir_fd=cfg_fd)
        try:
            os.fsync(cfg_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=cfg_fd)
        except OSError:
            pass
        raise
    finally:
        os.close(fd)


def _write_atomic(target: Path, text: str) -> None:
    """Standalone guarded atomic writer (opens parent via O_NOFOLLOW and delegates to _write_atomic_fd)."""
    cfg_fd = _open_dir_nofollow(target.parent, create=False)
    try:
        _write_atomic_fd(cfg_fd, target.name, text)
    finally:
        os.close(cfg_fd)


def _write_backup_fd(cfg_fd: int, config_dir: Path, text: str, source_mode: int | None) -> Path:
    """Create a NEW backup file inside ``cfg_fd`` without clobbering or broadening permissions."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    encoded = text.encode("utf-8")
    # Never broaden beyond source permissions or process umask (kernel applies umask to open mode).
    backup_mode = (source_mode & 0o666) if source_mode is not None else 0o600
    for n in range(1000):
        name = f"GEMINI.md.pre-cpp-{stamp}" + (f"-{n}" if n else "")
        try:
            fd = os.open(
                name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                backup_mode,
                dir_fd=cfg_fd,
            )
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(fd)
        return config_dir / name
    raise FileExistsError(f"no free backup name in {config_dir}")


def _check_companion_agents(cfg_fd: int, companion_agents: Path, target_name: str, *, mode: str) -> str | None:
    try:
        os.stat(companion_agents.name, dir_fd=cfg_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        return (
            f"GLOBAL_AGENTS_MD: {companion_agents} could not be inspected alongside {target_name} "
            "(preserved untouched)."
        )
    if mode == "write":
        return f"GLOBAL_AGENTS_MD: {companion_agents} preserved untouched alongside {target_name}."
    return (
        f"GLOBAL_AGENTS_MD: {companion_agents} exists alongside {target_name}; "
        "Antigravity loads both global files (preserved untouched; review for duplicate rules)."
    )


def check(
    home: Path,
    *,
    selected: str = "auto",
    agy_config: Path | None = None,
    lock_timeout: float = 5.0,
) -> GlobalRulesOutcome:
    """Read-only check of ~/.gemini/config/GEMINI.md against ~/.claude/CLAUDE.md."""
    notes: list[str] = []
    advisories: list[str] = []
    try:
        base_home = _normalize_absolute(home)
        source_path, target, extras_path, lock_path, companion_agents = paths(base_home, agy_config)
    except OSError as exc:
        return GlobalRulesOutcome(
            mode="check",
            verdict="unknown",
            exit_code=EXIT_UNKNOWN,
            source=str(home / ".claude" / "CLAUDE.md"),
            target=str((agy_config or (home / ".gemini" / "config")) / "GEMINI.md"),
            extras=str((agy_config or (home / ".gemini" / "config")) / "GEMINI.local.md"),
            notes=(str(exc),),
        )
    config_dir = target.parent

    def make(
        verdict: str,
        code: int,
        *,
        expected_bytes: int | None = None,
        target_bytes: int | None = None,
    ) -> GlobalRulesOutcome:
        return GlobalRulesOutcome(
            mode="check",
            verdict=verdict,
            exit_code=code,
            source=str(source_path),
            target=str(target),
            extras=str(extras_path),
            expected_bytes=expected_bytes,
            target_bytes=target_bytes,
            notes=tuple(notes),
            advisories=tuple(advisories),
        )

    try:
        bounded_timeout = validate_lock_timeout(lock_timeout)
    except ValueError as exc:
        notes.append(str(exc))
        return make("unknown", EXIT_UNKNOWN)

    if selected == "no":
        notes.append("Antigravity global rules explicitly unselected (--selected no).")
        return make("not-applicable", EXIT_NA)
    if selected == "unknown":
        notes.append(
            "Antigravity selection/ownership is unknown (--selected unknown); "
            "refusing to classify as absent or not-applicable."
        )
        return make("unknown", EXIT_UNKNOWN)
    if selected not in ("auto", "yes"):
        notes.append(f"invalid Antigravity selection value {selected!r}.")
        return make("unknown", EXIT_UNKNOWN)

    home_err = _check_home_not_symlink(base_home)
    if home_err is not None:
        notes.append(home_err)
        return make("unknown", EXIT_UNKNOWN)

    cfg_fd: int | None = None
    try:
        cfg_fd = _open_dir_nofollow(config_dir, create=False)
    except FileNotFoundError:
        if selected == "auto":
            notes.append(f"{config_dir} does not exist - Antigravity is not set up on this host.")
            return make("not-applicable", EXIT_NA)
        # selected == "yes": verify source is readable before classifying absent vs oversize.
        src_status, source, src_detail = source_status(base_home)
        if src_status != "ok" or source is None:
            notes.append(f"cannot read {source_path} ({src_detail}); there is no source to compare against.")
            return make("unknown", EXIT_UNKNOWN)
        rendered = render(source, None)
        exp_bytes = len(rendered.encode("utf-8"))
        if exp_bytes > AGY_RULE_MAX_BYTES:
            notes.append(str(OversizeRuleError(exp_bytes)))
            return make("oversize", EXIT_DRIFT, expected_bytes=exp_bytes)
        notes.append(f"{config_dir} is absent for explicitly selected Antigravity; run --write --selected yes.")
        return make("absent", EXIT_DRIFT, expected_bytes=exp_bytes)
    except OSError as exc:
        notes.append(f"cannot safely inspect {config_dir}: {exc}")
        return make("unknown", EXIT_UNKNOWN)

    try:
        advisory = _check_companion_agents(cfg_fd, companion_agents, target.name, mode="check")
        if advisory is not None:
            advisories.append(advisory)

        try:
            with _advisory_lock_fd(cfg_fd, lock_path.name, write=False, timeout=bounded_timeout):
                src_status, source, src_detail = source_status(base_home)
                if src_status != "ok" or source is None:
                    notes.append(f"cannot read {source_path} ({src_detail}); there is no source to compare against.")
                    return make("unknown", EXIT_UNKNOWN)

                ext_status, extras, _ext_mode, ext_detail = _read_regular_at(cfg_fd, extras_path.name)
                if ext_status == "error":
                    notes.append(f"{extras_path} cannot be read ({ext_detail}); expected rules cannot be built.")
                    return make("unknown", EXIT_UNKNOWN)

                rendered = render(source, extras if ext_status == "ok" else None)
                exp_bytes = len(rendered.encode("utf-8"))

                tgt_status, target_text, _tgt_mode, tgt_detail = _read_regular_at(cfg_fd, target.name)
                if tgt_status == "absent":
                    if exp_bytes > AGY_RULE_MAX_BYTES:
                        notes.append(str(OversizeRuleError(exp_bytes)))
                        return make("oversize", EXIT_DRIFT, expected_bytes=exp_bytes)
                    notes.append(f"{target} is absent against {source_path} - run `make antigravity-global-rules`.")
                    return make("absent", EXIT_DRIFT, expected_bytes=exp_bytes)
                if tgt_status != "ok" or target_text is None:
                    notes.append(f"cannot read {target} ({tgt_detail}).")
                    return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)
        except (OSError, TimeoutError) as exc:
            notes.append(f"cannot inspect {target}: {exc}")
            return make("unknown", EXIT_UNKNOWN)
    finally:
        os.close(cfg_fd)

    tgt_bytes = len(target_text.encode("utf-8"))
    verdict = classify(target_text, rendered)
    if exp_bytes > AGY_RULE_MAX_BYTES or tgt_bytes > AGY_RULE_MAX_BYTES:
        actual = max(exp_bytes, tgt_bytes)
        notes.append(
            f"{OversizeRuleError(actual)} (underlying classification: {verdict}; "
            f"expected={exp_bytes}B, target={tgt_bytes}B)."
        )
        return make("oversize", EXIT_DRIFT, expected_bytes=exp_bytes, target_bytes=tgt_bytes)

    if verdict != "current":
        remedy = {
            "stale": "run `make antigravity-global-rules` in claude-power-pack to rebuild it",
            "hand-edited": "move edits into ~/.claude/CLAUDE.md or ~/.gemini/config/GEMINI.local.md, "
            "then run `make antigravity-global-rules ADOPT=1`",
            "unmanaged": "written by hand; run `make antigravity-global-rules ADOPT=1` to back it up "
            "and replace it with the synchronized rules",
        }[verdict]
        notes.append(f"{target} is {verdict} against {source_path} - {remedy}.")
    return make(
        verdict,
        EXIT_OK if verdict == "current" else EXIT_DRIFT,
        expected_bytes=exp_bytes,
        target_bytes=tgt_bytes,
    )


def write(
    home: Path,
    *,
    adopt: bool = False,
    selected: str = "auto",
    agy_config: Path | None = None,
    lock_timeout: float = 5.0,
) -> GlobalRulesOutcome:
    """Build and atomically write ~/.gemini/config/GEMINI.md with cap and adopt guards."""
    notes: list[str] = []
    advisories: list[str] = []
    try:
        base_home = _normalize_absolute(home)
        source_path, target, extras_path, lock_path, companion_agents = paths(base_home, agy_config)
    except OSError as exc:
        return GlobalRulesOutcome(
            mode="write",
            verdict="unknown",
            exit_code=EXIT_UNKNOWN,
            source=str(home / ".claude" / "CLAUDE.md"),
            target=str((agy_config or (home / ".gemini" / "config")) / "GEMINI.md"),
            extras=str((agy_config or (home / ".gemini" / "config")) / "GEMINI.local.md"),
            notes=(str(exc),),
        )
    config_dir = target.parent

    def make(
        verdict: str,
        code: int,
        *,
        expected_bytes: int | None = None,
        target_bytes: int | None = None,
        backup: str | None = None,
    ) -> GlobalRulesOutcome:
        return GlobalRulesOutcome(
            mode="write",
            verdict=verdict,
            exit_code=code,
            source=str(source_path),
            target=str(target),
            extras=str(extras_path),
            expected_bytes=expected_bytes,
            target_bytes=target_bytes,
            backup=backup,
            notes=tuple(notes),
            advisories=tuple(advisories),
        )

    try:
        bounded_timeout = validate_lock_timeout(lock_timeout)
    except ValueError as exc:
        notes.append(str(exc))
        return make("unknown", EXIT_UNKNOWN)

    if selected == "no":
        notes.append("Antigravity global rules explicitly unselected (--selected no); nothing written.")
        return make("not-applicable", EXIT_NA)
    if selected == "unknown":
        notes.append(
            "Antigravity selection/ownership is unknown (--selected unknown); nothing written."
        )
        return make("unknown", EXIT_UNKNOWN)
    if selected not in ("auto", "yes"):
        notes.append(f"invalid Antigravity selection value {selected!r}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    home_err = _check_home_not_symlink(base_home)
    if home_err is not None:
        notes.append(f"{home_err}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    cfg_fd: int | None = None
    try:
        cfg_fd = _open_dir_nofollow(config_dir, create=False)
    except FileNotFoundError:
        if selected == "auto":
            notes.append(f"{config_dir} does not exist - Antigravity is not set up here; nothing written.")
            return make("not-applicable", EXIT_NA)
        # Pre-check source before creating a brand-new config directory so oversize/unreadable fails cleanly.
        pre_status, pre_source, pre_detail = source_status(base_home)
        if pre_status != "ok" or pre_source is None:
            notes.append(f"cannot read {source_path} ({pre_detail}); nothing written.")
            return make("unknown", EXIT_UNKNOWN)
        try:
            build(pre_source, None)
        except OversizeRuleError as exc:
            notes.append(str(exc))
            return make("refused-oversize", EXIT_DRIFT, expected_bytes=exc.actual_bytes)
        try:
            cfg_fd = _open_dir_nofollow(config_dir, create=True)
        except OSError as exc:
            notes.append(f"cannot prepare {config_dir}: {exc}; nothing written.")
            return make("unknown", EXIT_UNKNOWN)
    except OSError as exc:
        notes.append(f"cannot safely open {config_dir}: {exc}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    try:
        advisory = _check_companion_agents(cfg_fd, companion_agents, target.name, mode="write")
        if advisory is not None:
            advisories.append(advisory)

        try:
            with _advisory_lock_fd(cfg_fd, lock_path.name, write=True, timeout=bounded_timeout):
                # Read source, local additions, and current target strictly INSIDE LOCK_EX.
                src_status, source, src_detail = source_status(base_home)
                if src_status != "ok" or source is None:
                    notes.append(f"cannot read {source_path} ({src_detail}); nothing written.")
                    return make("unknown", EXIT_UNKNOWN)

                ext_status, extras, _ext_mode, ext_detail = _read_regular_at(cfg_fd, extras_path.name)
                if ext_status == "error":
                    notes.append(
                        f"{extras_path} cannot be read ({ext_detail}); nothing written so additions are not dropped."
                    )
                    return make("unknown", EXIT_UNKNOWN)

                try:
                    expected = build(source, extras if ext_status == "ok" else None)
                except OversizeRuleError as exc:
                    notes.append(str(exc))
                    return make("refused-oversize", EXIT_DRIFT, expected_bytes=exc.actual_bytes)
                exp_bytes = len(expected.encode("utf-8"))

                backup_path: Path | None = None
                tgt_status, current, tgt_mode, tgt_detail = _read_regular_at(cfg_fd, target.name)
                if tgt_status == "error":
                    notes.append(f"cannot read {target} ({tgt_detail}); nothing written.")
                    return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)
                if tgt_status == "ok" and current is not None:
                    cur_bytes = len(current.encode("utf-8"))
                    verdict = classify(current, expected)
                    if verdict == "current":
                        return make("unchanged", EXIT_OK, expected_bytes=exp_bytes, target_bytes=cur_bytes)
                    if verdict in ("unmanaged", "hand-edited"):
                        if not adopt:
                            notes.append(
                                f"{target} is {verdict}; refusing to replace it. Pass --adopt "
                                "(make antigravity-global-rules ADOPT=1) to back it up and replace it."
                            )
                            return make("refused", EXIT_DRIFT, expected_bytes=exp_bytes, target_bytes=cur_bytes)
                        backup_path = _write_backup_fd(cfg_fd, config_dir, current, tgt_mode)
                _write_atomic_fd(cfg_fd, target.name, expected)
        except OversizeRuleError as exc:
            notes.append(str(exc))
            return make("refused-oversize", EXIT_DRIFT, expected_bytes=exc.actual_bytes)
        except (OSError, TimeoutError) as exc:
            notes.append(f"cannot write {target}: {exc}")
            return make("unknown", EXIT_UNKNOWN)
    finally:
        os.close(cfg_fd)

    return make(
        "wrote",
        EXIT_OK,
        expected_bytes=exp_bytes,
        target_bytes=exp_bytes,
        backup=str(backup_path) if backup_path is not None else None,
    )
