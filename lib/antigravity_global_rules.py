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
import os
import stat
import tempfile
import time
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

EXIT_OK, EXIT_DRIFT, EXIT_UNKNOWN, EXIT_NA = 0, 3, 4, 5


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


def paths(home: Path, agy_config: Path | None = None) -> tuple[Path, Path, Path, Path, Path]:
    """Return (source, target, extras, lock, companion_agents) paths."""
    base_home = home.expanduser().absolute()
    config_dir = (
        agy_config.expanduser().absolute()
        if agy_config is not None
        else base_home / ".gemini" / "config"
    )
    return (
        base_home / ".claude" / "CLAUDE.md",
        config_dir / "GEMINI.md",
        config_dir / "GEMINI.local.md",
        config_dir / ".cpp-skill-install.lock",
        config_dir / "AGENTS.md",
    )


def _symlink_between(anchor: Path, path: Path) -> Path | None:
    """Return the first symlink component strictly below ``anchor`` up to ``path``."""
    try:
        rel = path.relative_to(anchor)
    except ValueError:
        return path if os.path.islink(path) else None
    cur = anchor
    for part in rel.parts:
        cur = cur / part
        if os.path.islink(cur):
            return cur
    return None


def _read_regular_text(path: Path) -> str | None:
    """Read a regular UTF-8 file with O_NOFOLLOW; return None on any read/type error."""
    if os.path.islink(path):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as handle:
            raw = handle.read()
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)


def _read_optional_regular(path: Path) -> tuple[bool, str | None]:
    """Return (readable, text) for an optional file; absent is (True, None)."""
    if not os.path.lexists(path):
        return True, None
    text = _read_regular_text(path)
    return text is not None, text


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
    """Build the complete global rules payload, failing closed above ``max_bytes``."""
    rendered = render(source, extras)
    size = len(rendered.encode("utf-8"))
    if size > max_bytes:
        raise OversizeRuleError(size, max_bytes)
    return rendered


def parse_header(text: str) -> dict[str, str] | None:
    first, _, _ = text.partition("\n")
    if MARKER not in first:
        return None
    fields: dict[str, str] = {}
    for part in first.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep:
            fields[key.strip()] = value.strip().removesuffix("-->").strip()
    return fields if "body-sha256" in fields else None


def classify(target_text: str, expected: str) -> str:
    fields = parse_header(target_text)
    if fields is None:
        return "unmanaged"
    body = target_text.partition("\n")[2]
    if sha256(body) != fields["body-sha256"]:
        return "hand-edited"
    return "current" if target_text == expected else "stale"


def _ensure_no_symlink_dir(anchor: Path, directory: Path) -> None:
    """Create ``directory`` below ``anchor`` without traversing or creating symlinks."""
    link = _symlink_between(anchor, directory)
    if link is not None:
        raise OSError(f"symlink path refused: {link}")
    if os.path.lexists(directory):
        if not directory.is_dir():
            raise OSError(f"expected directory at {directory}")
        return
    try:
        rel = directory.relative_to(anchor)
    except ValueError:
        directory.mkdir(parents=True, exist_ok=True)
        return
    cur = anchor
    for part in rel.parts:
        cur = cur / part
        if os.path.islink(cur):
            raise OSError(f"symlink path refused: {cur}")
        if not cur.exists():
            cur.mkdir(mode=0o755)
        elif not cur.is_dir():
            raise OSError(f"expected directory at {cur}")


@contextmanager
def _advisory_lock(lock_path: Path, *, write: bool, timeout: float = 5.0) -> Iterator[bool]:
    """Acquire CPP's advisory lock at ~/.gemini/config/.cpp-skill-install.lock.

    Read-only checks never create the lock file; if it already exists, they take
    a bounded LOCK_SH. Writes take a bounded LOCK_EX with O_NOFOLLOW.
    """
    if os.path.islink(lock_path):
        raise OSError(f"lock path is a symlink: {lock_path}")
    flags = getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK | (
        (os.O_RDWR | os.O_CREAT) if write else os.O_RDONLY
    )
    try:
        fd = os.open(lock_path, flags, 0o600)
    except FileNotFoundError:
        if write:
            raise
        yield False
        return
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"lock path is not a regular file: {lock_path}")
        mode = (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, mode)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out waiting for lock {lock_path}") from exc
                time.sleep(0.01)
        yield True
    finally:
        os.close(fd)


def _write_atomic(target: Path, text: str) -> None:
    if os.path.islink(target):
        raise OSError(f"refusing to write through symlink {target}")
    encoded = text.encode("utf-8")
    # Install-time hard ceiling guard on the exact bytes about to be written.
    if len(encoded) > AGY_RULE_MAX_BYTES:
        raise OversizeRuleError(len(encoded), AGY_RULE_MAX_BYTES)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".GEMINI.md.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_backup(target: Path, text: str) -> Path:
    """Create a NEW backup file without clobbering any earlier backup."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for n in range(1000):
        backup = target.with_name(f"GEMINI.md.pre-cpp-{stamp}" + (f"-{n}" if n else ""))
        try:
            with backup.open("x", encoding="utf-8") as handle:
                handle.write(text)
            return backup
        except FileExistsError:
            continue
    raise FileExistsError(f"no free backup name for {target}")


def check(
    home: Path,
    *,
    selected: str = "auto",
    agy_config: Path | None = None,
    lock_timeout: float = 5.0,
) -> GlobalRulesOutcome:
    """Read-only check of ~/.gemini/config/GEMINI.md against ~/.claude/CLAUDE.md."""
    base_home = home.expanduser().absolute()
    source_path, target, extras_path, lock_path, companion_agents = paths(base_home, agy_config)
    config_dir = target.parent
    notes: list[str] = []
    advisories: list[str] = []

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

    if selected == "no":
        notes.append("Antigravity global rules explicitly unselected (--selected no).")
        return make("not-applicable", EXIT_NA)

    link = _symlink_between(base_home, config_dir)
    if link is not None:
        notes.append(f"symlink path refused under Option B no-symlink policy: {link}")
        return make("unknown", EXIT_UNKNOWN)

    if not os.path.lexists(config_dir):
        if selected == "auto":
            notes.append(f"{config_dir} does not exist - Antigravity is not set up on this host.")
            return make("not-applicable", EXIT_NA)
        # selected == "yes": verify source is readable before classifying absent vs oversize.
        source = _read_regular_text(source_path)
        if source is None:
            notes.append(f"cannot read {source_path}; there is no source to compare against.")
            return make("unknown", EXIT_UNKNOWN)
        rendered = render(source, None)
        exp_bytes = len(rendered.encode("utf-8"))
        if exp_bytes > AGY_RULE_MAX_BYTES:
            notes.append(str(OversizeRuleError(exp_bytes)))
            return make("oversize", EXIT_DRIFT, expected_bytes=exp_bytes)
        notes.append(f"{config_dir} is absent for explicitly selected Antigravity; run --write --selected yes.")
        return make("absent", EXIT_DRIFT, expected_bytes=exp_bytes)

    if not config_dir.is_dir():
        notes.append(f"{config_dir} exists and is not a directory.")
        return make("unknown", EXIT_UNKNOWN)

    if os.path.lexists(companion_agents):
        advisories.append(
            f"GLOBAL_AGENTS_MD: {companion_agents} exists alongside {target.name}; "
            "Antigravity loads both global files (preserved untouched; review for duplicate rules)."
        )

    source = _read_regular_text(source_path)
    if source is None:
        notes.append(f"cannot read {source_path}; there is no source to compare against.")
        return make("unknown", EXIT_UNKNOWN)

    if _symlink_between(base_home, extras_path) is not None:
        notes.append(f"symlink additions file refused: {extras_path}")
        return make("unknown", EXIT_UNKNOWN)
    readable_extras, extras = _read_optional_regular(extras_path)
    if not readable_extras:
        notes.append(f"{extras_path} exists and cannot be read; expected rules cannot be built.")
        return make("unknown", EXIT_UNKNOWN)

    rendered = render(source, extras)
    exp_bytes = len(rendered.encode("utf-8"))

    if _symlink_between(base_home, target) is not None:
        notes.append(f"symlink target refused under Option B no-symlink policy: {target}")
        return make("unknown", EXIT_UNKNOWN)

    try:
        with _advisory_lock(lock_path, write=False, timeout=lock_timeout):
            if not os.path.lexists(target):
                if exp_bytes > AGY_RULE_MAX_BYTES:
                    notes.append(str(OversizeRuleError(exp_bytes)))
                    return make("oversize", EXIT_DRIFT, expected_bytes=exp_bytes)
                notes.append(f"{target} is absent against {source_path} - run `make antigravity-global-rules`.")
                return make("absent", EXIT_DRIFT, expected_bytes=exp_bytes)
            target_text = _read_regular_text(target)
    except (OSError, TimeoutError) as exc:
        notes.append(f"cannot inspect {target}: {exc}")
        return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)

    if target_text is None:
        notes.append(f"cannot read {target} (unreadable permissions, non-regular file, or invalid UTF-8).")
        return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)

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
    base_home = home.expanduser().absolute()
    source_path, target, extras_path, lock_path, companion_agents = paths(base_home, agy_config)
    config_dir = target.parent
    notes: list[str] = []
    advisories: list[str] = []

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

    if selected == "no":
        notes.append("Antigravity global rules explicitly unselected (--selected no); nothing written.")
        return make("not-applicable", EXIT_NA)

    link = _symlink_between(base_home, config_dir)
    if link is not None:
        notes.append(f"symlink path refused under Option B no-symlink policy: {link}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    if not os.path.lexists(config_dir):
        if selected == "auto":
            notes.append(f"{config_dir} does not exist - Antigravity is not set up here; nothing written.")
            return make("not-applicable", EXIT_NA)

    source = _read_regular_text(source_path)
    if source is None:
        notes.append(f"cannot read {source_path}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    if _symlink_between(base_home, extras_path) is not None:
        notes.append(f"symlink additions file refused: {extras_path}; nothing written.")
        return make("unknown", EXIT_UNKNOWN)
    readable_extras, extras = _read_optional_regular(extras_path)
    if not readable_extras:
        notes.append(f"{extras_path} exists and cannot be read; nothing written so additions are not dropped.")
        return make("unknown", EXIT_UNKNOWN)

    # Build-time hard byte ceiling enforcement (before creating dirs/locks or writing).
    try:
        expected = build(source, extras)
    except OversizeRuleError as exc:
        notes.append(str(exc))
        return make("refused-oversize", EXIT_DRIFT, expected_bytes=exc.actual_bytes)
    exp_bytes = len(expected.encode("utf-8"))

    if os.path.lexists(config_dir) and not config_dir.is_dir():
        notes.append(f"{config_dir} exists and is not a directory; nothing written.")
        return make("unknown", EXIT_UNKNOWN)

    try:
        if not os.path.lexists(config_dir):
            _ensure_no_symlink_dir(base_home, config_dir)
    except OSError as exc:
        notes.append(f"cannot prepare {config_dir}: {exc}; nothing written.")
        return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)

    if os.path.lexists(companion_agents):
        advisories.append(
            f"GLOBAL_AGENTS_MD: {companion_agents} preserved untouched alongside {target.name}."
        )

    if _symlink_between(base_home, target) is not None:
        notes.append(f"symlink target refused under Option B no-symlink policy: {target}; nothing written.")
        return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)

    try:
        with _advisory_lock(lock_path, write=True, timeout=lock_timeout):
            backup_path: Path | None = None
            if os.path.lexists(target):
                current = _read_regular_text(target)
                if current is None:
                    notes.append(f"cannot read {target}; nothing written.")
                    return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)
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
                    backup_path = _write_backup(target, current)
            _write_atomic(target, expected)
    except OversizeRuleError as exc:
        notes.append(str(exc))
        return make("refused-oversize", EXIT_DRIFT, expected_bytes=exc.actual_bytes)
    except (OSError, TimeoutError) as exc:
        notes.append(f"cannot write {target}: {exc}")
        return make("unknown", EXIT_UNKNOWN, expected_bytes=exp_bytes)

    return make(
        "wrote",
        EXIT_OK,
        expected_bytes=exp_bytes,
        target_bytes=exp_bytes,
        backup=str(backup_path) if backup_path is not None else None,
    )
