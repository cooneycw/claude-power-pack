"""Antigravity (AGY) global MCP key-scoped merge, drift, and nonce-backed health (#1891).

Implements ADR 0014 Wave 2.2 over measured `agy 1.5.30` `~/.gemini/config/mcp_config.json`:
- Option B key-scoped merges under `~/.gemini/config/.cpp-skill-install.lock`.
- Preserves all foreign top-level keys and foreign `mcpServers` entries untouched.
- Enforces measured transport policy (`stdio` and Streamable HTTP via `serverUrl`;
  rejects legacy `/sse` and legacy `url` entries as `unsupported-transport`).
- Enforces `O_NOFOLLOW` confinement, non-blocking regular-file checks (no FIFO hangs),
  duplicate-key and depth-capped JSON parsing, lexical+physical deferred-path matching,
  and restrictive `0600` creation/backup permissions.
- Keeps static config fidelity strictly separate from nonce-backed live health.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import http.client
import json
import os
import re
import stat
import subprocess
import time
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit

EXIT_CURRENT = 0
EXIT_DRIFT = 1
EXIT_USAGE = 2
EXIT_UNKNOWN = 4
EXIT_NOT_APPLICABLE = 5

MAX_CONFIG_BYTES = 4 * 1024 * 1024
MAX_JSON_DEPTH = 64

DEFAULT_SECOND_OPINION_URL = "http://127.0.0.1:8080"
_SAFE_PATH_SEGMENTS = frozenset({"mcp", "sse", "api", "v1", "v2", "v3"})
_SAFE_FLAG = re.compile(r"--?[a-z][a-z0-9-]*")

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


class McpConfigUnknown(Exception):
    """Unexaminable, corrupt, symlinked, non-regular, unreadable, or locked MCP surface."""


class McpConfigRefused(Exception):
    """Policy refusal (e.g., deferred surface or invalid desired transport)."""


@dataclass(frozen=True)
class ServerStatus:
    name: str
    state: str
    transport: str
    endpoint: str
    reason: str
    owned: bool


@dataclass(frozen=True)
class AgyMcpReport:
    schema: int
    harness: str
    operation: str
    verdict: str
    exit_code: int
    config_path: str
    health: str
    servers: tuple[ServerStatus, ...]
    foreign_entries_preserved: int
    foreign_top_level_keys: tuple[str, ...]
    backup_path: str | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LiveHealthResult:
    server: str
    transport: str
    healthy: bool
    expected_nonce: str
    observed_nonce: str | None
    detail: str


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON object key {key!r}")
        out[key] = value
    return out


def _exceeds_json_depth(value: Any, limit: int = MAX_JSON_DEPTH) -> bool:
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > limit:
            return True
        if isinstance(current, dict):
            for child in current.values():
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
        elif isinstance(current, list):
            for child in current:
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
    return False


def _parse_json_object(raw: bytes, label: str) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise McpConfigUnknown(f"{label}: invalid UTF-8") from exc
    try:
        parsed = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
    except RecursionError as exc:
        raise McpConfigUnknown(f"{label}: JSON nesting exceeds limit ({MAX_JSON_DEPTH})") from exc
    except ValueError as exc:
        raise McpConfigUnknown(f"{label}: invalid JSON ({exc})") from exc
    if not isinstance(parsed, dict):
        raise McpConfigUnknown(f"{label}: root must be a JSON object")
    if _exceeds_json_depth(parsed):
        raise McpConfigUnknown(f"{label}: JSON nesting exceeds limit ({MAX_JSON_DEPTH})")
    return parsed


def canonical_entry_sha256(entry: Mapping[str, Any]) -> str:
    payload = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _redact_url(url: str) -> str:
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return "<redacted url>"
    netloc = (u.hostname or "") + (f":{port}" if port else "")
    if u.username or u.password:
        netloc = "<redacted>@" + netloc
    path = "/".join(seg if (not seg or seg in _SAFE_PATH_SEGMENTS) else "<redacted>"
                    for seg in u.path.split("/"))
    return urlunsplit((u.scheme, netloc, path, "<redacted>" if u.query else "", ""))


def redact_server_entry(entry: object) -> str:
    """Redacted endpoint summary; never emits env values, headers, or credentials."""
    if not isinstance(entry, dict):
        return "<invalid>"
    if isinstance(entry.get("command"), str):
        cmd = entry["command"]
        shown = [cmd if "://" not in cmd and "=" not in cmd else "<redacted>"]
        args = entry.get("args")
        if isinstance(args, list):
            shown += [a if isinstance(a, str) and _SAFE_FLAG.fullmatch(a) else "<redacted>" for a in args]
        return "stdio " + " ".join(shown)
    for key in ("serverUrl", "url"):
        val = entry.get(key)
        if isinstance(val, str):
            return f"http {_redact_url(val)}"
    return "<unclassified>"


def classify_transport(entry: object) -> tuple[str, str]:
    """Validate one `mcpServers.<name>` entry against the measured `agy 1.5.30` policy.

    Returns `(transport_kind, reason)` where `transport_kind` is one of:
    `"stdio"`, `"streamable-http"`, or `"unsupported-transport"`.
    """
    if not isinstance(entry, dict):
        return "unsupported-transport", "MCP server entry must be a JSON object"
    raw_type = entry.get("type")
    if raw_type is not None:
        if not isinstance(raw_type, str):
            return "unsupported-transport", "MCP server 'type' field must be a string"
        if raw_type.strip().lower() == "sse":
            return "unsupported-transport", "legacy SSE transport ('type: sse') is unsupported on AGY"
        if raw_type.strip().lower() not in ("stdio", "http", "streamable-http"):
            return "unsupported-transport", f"unsupported MCP transport type {raw_type!r}"

    has_cmd = "command" in entry
    has_server_url = "serverUrl" in entry
    has_legacy_url = "url" in entry

    if has_legacy_url:
        legacy_val = entry.get("url")
        if isinstance(legacy_val, str):
            try:
                path_segs = [s.lower() for s in urlsplit(legacy_val).path.split("/") if s]
            except ValueError:
                path_segs = []
            if path_segs and path_segs[-1] == "sse":
                return "unsupported-transport", "legacy SSE (/sse) transport is unsupported on AGY"
        return "unsupported-transport", "legacy 'url' key; AGY 1.5.30 Streamable HTTP requires 'serverUrl'"

    if has_cmd and has_server_url:
        return "unsupported-transport", "ambiguous MCP entry mixes stdio 'command' and HTTP 'serverUrl'"

    if has_cmd:
        cmd = entry.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
            return "unsupported-transport", "stdio 'command' must be a non-empty string"
        args = entry.get("args")
        if args is not None and (not isinstance(args, list) or not all(isinstance(a, str) for a in args)):
            return "unsupported-transport", "stdio 'args' must be a list of strings"
        env = entry.get("env")
        if env is not None and (
            not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())
        ):
            return "unsupported-transport", "stdio 'env' must be a string-to-string object"
        disabled = entry.get("disabled")
        if disabled is not None and not isinstance(disabled, bool):
            return "unsupported-transport", "'disabled' must be a boolean"
        return "stdio", ""

    if has_server_url:
        url = entry.get("serverUrl")
        if not isinstance(url, str) or not url.strip():
            return "unsupported-transport", "Streamable HTTP 'serverUrl' must be a non-empty string"
        try:
            parsed = urlsplit(url)
            _ = parsed.port
        except ValueError:
            return "unsupported-transport", "malformed Streamable HTTP 'serverUrl'"
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return "unsupported-transport", "Streamable HTTP 'serverUrl' requires http(s) scheme and hostname"
        path_segs = [s.lower() for s in parsed.path.split("/") if s]
        if "sse" in path_segs:
            return "unsupported-transport", "legacy SSE (/sse) transport is unsupported on AGY"
        headers = entry.get("headers")
        if headers is not None and (
            not isinstance(headers, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())
        ):
            return "unsupported-transport", "Streamable HTTP 'headers' must be a string-to-string object"
        disabled = entry.get("disabled")
        if disabled is not None and not isinstance(disabled, bool):
            return "unsupported-transport", "'disabled' must be a boolean"
        return "streamable-http", ""

    return "unsupported-transport", "MCP entry missing valid stdio 'command' or Streamable HTTP 'serverUrl'"


def default_desired_servers(
    names: tuple[str, ...] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Standard CPP-managed AGY MCP registrations (stdio + Streamable HTTP only)."""
    source_env = os.environ if env is None else env
    raw_base = (source_env.get("SECOND_OPINION_URL") or DEFAULT_SECOND_OPINION_URL).strip().rstrip("/")
    so_url = raw_base if raw_base.endswith("/mcp") else f"{raw_base}/mcp"
    catalog: dict[str, dict[str, Any]] = {
        "second-opinion": {
            "disabled": False,
            "serverUrl": so_url,
        },
        "playwright": {
            "args": ["-y", "@playwright/mcp@latest"],
            "command": "npx",
            "disabled": False,
        },
    }
    if names is None:
        return catalog
    selected: dict[str, dict[str, Any]] = {}
    for name in names:
        if name not in catalog:
            raise McpConfigRefused(f"unknown default CPP MCP server {name!r}; expected one of {sorted(catalog)}")
        selected[name] = catalog[name]
    return selected


def _paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _deferred_matches(item: str, home: Path, targets: tuple[Path, ...]) -> bool:
    """Compare deferred surface against targets using BOTH lexical and physical paths."""
    if item == "~":
        raw = str(home)
    elif item.startswith("~/"):
        raw = str(home) + item[1:]
    else:
        raw = item
    item_lex = Path(os.path.normpath(os.path.abspath(raw)))
    item_phys = Path(os.path.realpath(raw))
    for loc in targets:
        loc_lex = Path(os.path.normpath(os.path.abspath(str(loc))))
        loc_phys = Path(os.path.realpath(str(loc)))
        if _paths_overlap(item_lex, loc_lex) or _paths_overlap(item_phys, loc_phys):
            return True
    return False


def _check_deferred(home: Path, deferred: tuple[str, ...]) -> None:
    config_dir = home / ".gemini" / "config"
    targets = (
        config_dir / "mcp_config.json",
        config_dir / ".cpp-skill-install.lock",
        config_dir / ".cpp-managed",
    )
    for item in deferred:
        if item and _deferred_matches(item, home, targets):
            raise McpConfigRefused(f"AGY MCP surface deferred by request ({item!r})")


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
            raise McpConfigUnknown(f"cannot create directory {name!r}: {exc}") from exc
        try:
            return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise McpConfigUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
            raise McpConfigUnknown(f"cannot open directory {name!r}: {exc}") from exc
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
        raise McpConfigUnknown(f"cannot open directory {name!r}: {exc}") from exc


@contextmanager
def _open_config_dir(home: Path, *, create: bool) -> Iterator[int | None]:
    """Open `<home>/.gemini/config` descending with O_NOFOLLOW below `home`."""
    if not home.is_absolute() or ".." in home.parts or "\0" in str(home):
        raise McpConfigUnknown("home path must be absolute without traversal")
    try:
        home_fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        if not create:
            yield None
            return
        try:
            home.mkdir(parents=True, exist_ok=True)
            home_fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
        except OSError as exc:
            raise McpConfigUnknown(f"cannot open home directory: {exc}") from exc
    except OSError as exc:
        raise McpConfigUnknown(f"cannot open home directory: {exc}") from exc

    gemini_fd: int | None = None
    config_fd: int | None = None
    try:
        gemini_fd = _open_child_dir(home_fd, ".gemini", create=create, mode=0o755)
        if gemini_fd is None:
            yield None
            return
        config_fd = _open_child_dir(gemini_fd, "config", create=create, mode=0o755)
        yield config_fd
    finally:
        for fd in (config_fd, gemini_fd, home_fd):
            if fd is not None:
                os.close(fd)


def _read_regular_file(dir_fd: int, name: str, label: str) -> tuple[bytes | None, int | None]:
    """Read a regular file non-blockingly without following symlinks (prevents FIFO hangs)."""
    try:
        fd = os.open(name, _FILE_READ_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown(f"{label}: symlink target refused") from exc
        raise McpConfigUnknown(f"{label}: cannot open ({exc})") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise McpConfigUnknown(f"{label}: non-regular file refused (FIFO/socket/device/directory)")
        if info.st_size > MAX_CONFIG_BYTES:
            raise McpConfigUnknown(f"{label}: exceeds maximum supported size ({MAX_CONFIG_BYTES} bytes)")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_CONFIG_BYTES:
                raise McpConfigUnknown(f"{label}: exceeds maximum supported size ({MAX_CONFIG_BYTES} bytes)")
            chunks.append(chunk)
        return b"".join(chunks), stat.S_IMODE(info.st_mode)
    except OSError as exc:
        raise McpConfigUnknown(f"{label}: read failed ({exc})") from exc
    finally:
        os.close(fd)


def _write_atomic_file(dir_fd: int, name: str, content: bytes, mode: int = 0o600) -> None:
    if "/" in name or "\\" in name or "\0" in name or name in ("", ".", ".."):
        raise McpConfigUnknown(f"unsafe filename {name!r}")
    try:
        existing = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        existing = None
    except OSError as exc:
        raise McpConfigUnknown(f"cannot inspect {name!r}: {exc}") from exc
    if existing is not None:
        if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode):
            raise McpConfigUnknown(f"{name!r}: symlink or non-regular destination refused")

    safe_mode = mode & 0o644
    tmp_name = f".{name}.cpp-tmp-{uuid.uuid4().hex}"
    fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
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
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


@contextmanager
def _coordination_lock(config_fd: int, *, write: bool, timeout: float = 5.0) -> Iterator[None]:
    """Acquire CPP coordination lock `.cpp-skill-install.lock` inside `config_fd`."""
    lock_name = ".cpp-skill-install.lock"
    flags = (os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK) if write else _FILE_READ_FLAGS
    try:
        if write:
            fd = os.open(lock_name, flags, 0o600, dir_fd=config_fd)
        else:
            fd = os.open(lock_name, flags, dir_fd=config_fd)
    except FileNotFoundError:
        if not write:
            yield
            return
        raise
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown("coordination lock symlink refused") from exc
        raise McpConfigUnknown(f"cannot open coordination lock: {exc}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise McpConfigUnknown("coordination lock is not a regular file")
        op = (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                fcntl.flock(fd, op)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise McpConfigUnknown("coordination lock unavailable (busy)") from exc
                time.sleep(0.02)
        try:
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(fd)


def _read_ownership(config_fd: int) -> dict[str, dict[str, str]]:
    managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=False)
    if managed_fd is None:
        return {}
    try:
        raw, _mode = _read_regular_file(managed_fd, "mcp-ownership.json", "mcp-ownership.json")
    finally:
        os.close(managed_fd)
    if raw is None:
        return {}
    doc = _parse_json_object(raw, "mcp-ownership.json")
    if doc.get("schema") != 1 or doc.get("producer") != "claude-power-pack" or doc.get("harness") != "antigravity":
        raise McpConfigUnknown("mcp-ownership.json: invalid schema or producer")
    entries = doc.get("entries")
    if not isinstance(entries, dict):
        raise McpConfigUnknown("mcp-ownership.json: entries must be an object")
    validated: dict[str, dict[str, str]] = {}
    for name, row in entries.items():
        if not isinstance(name, str) or not isinstance(row, dict):
            raise McpConfigUnknown("mcp-ownership.json: malformed entry")
        sha = row.get("sha256")
        transport = row.get("transport")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha) or not isinstance(transport, str):
            raise McpConfigUnknown(f"mcp-ownership.json: malformed digest for {name!r}")
        validated[name] = {"sha256": sha, "transport": transport}
    return validated


def _write_ownership(config_fd: int, entries: Mapping[str, Mapping[str, str]]) -> None:
    managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=True, mode=0o700)
    if managed_fd is None:
        raise McpConfigUnknown("cannot create .cpp-managed directory")
    try:
        doc = {
            "entries": {k: dict(v) for k, v in sorted(entries.items())},
            "harness": "antigravity",
            "producer": "claude-power-pack",
            "schema": 1,
        }
        payload = (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf-8")
        _write_atomic_file(managed_fd, "mcp-ownership.json", payload, mode=0o600)
    finally:
        os.close(managed_fd)


def _write_backup(config_fd: int, raw: bytes) -> str:
    managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=True, mode=0o700)
    if managed_fd is None:
        raise McpConfigUnknown("cannot create .cpp-managed directory for backup")
    try:
        backups_fd = _open_child_dir(managed_fd, "backups", create=True, mode=0o700)
        if backups_fd is None:
            raise McpConfigUnknown("cannot create backups directory")
        try:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            name = f"mcp_config.{stamp}.{uuid.uuid4().hex[:8]}.json"
            _write_atomic_file(backups_fd, name, raw, mode=0o600)
            return f".cpp-managed/backups/{name}"
        finally:
            os.close(backups_fd)
    finally:
        os.close(managed_fd)


def _extract_mcp_servers(doc: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    foreign_top = tuple(sorted(k for k in doc if k != "mcpServers"))
    raw_servers = doc.get("mcpServers")
    if raw_servers is None:
        return {}, foreign_top
    if not isinstance(raw_servers, dict):
        raise McpConfigUnknown("mcp_config.json: 'mcpServers' must be a JSON object")
    return dict(raw_servers), foreign_top


def _aggregate_verdict(statuses: tuple[ServerStatus, ...]) -> tuple[str, int]:
    states = {s.state for s in statuses}
    if "unknown" in states:
        return "unknown", EXIT_UNKNOWN
    for bad in ("unsupported-transport", "unmanaged", "hand-edited", "stale", "absent"):
        if bad in states:
            return bad, EXIT_DRIFT
    if not statuses:
        return "not-applicable", EXIT_NOT_APPLICABLE
    return "current", EXIT_CURRENT


def _evaluate_servers(
    actual_servers: Mapping[str, Any],
    desired: Mapping[str, Mapping[str, Any]],
    owned: Mapping[str, Mapping[str, str]],
) -> tuple[tuple[ServerStatus, ...], int]:
    managed_names = sorted(set(desired) | set(owned))
    foreign_count = sum(1 for name in actual_servers if name not in desired and name not in owned)
    statuses: list[ServerStatus] = []
    for name in managed_names:
        is_owned = name in owned
        if name not in actual_servers:
            statuses.append(ServerStatus(
                name=name,
                state="stale" if is_owned else "absent",
                transport="none",
                endpoint="<absent>",
                reason=(
                    "owned CPP MCP entry missing from mcp_config.json"
                    if is_owned
                    else "expected CPP MCP entry absent"
                ),
                owned=is_owned,
            ))
            continue
        actual = actual_servers[name]
        transport, transport_reason = classify_transport(actual)
        redacted = redact_server_entry(actual)
        if transport == "unsupported-transport":
            statuses.append(ServerStatus(
                name=name,
                state="unsupported-transport",
                transport=transport,
                endpoint=redacted,
                reason=transport_reason,
                owned=is_owned,
            ))
            continue
        if name in desired:
            want = desired[name]
            want_sha = canonical_entry_sha256(want)
            actual_sha = canonical_entry_sha256(actual)
            if not is_owned:
                statuses.append(ServerStatus(
                    name=name,
                    state="unmanaged",
                    transport=transport,
                    endpoint=redacted,
                    reason=(
                        "existing unowned entry matches desired bytes; merge to record ownership"
                        if actual_sha == want_sha
                        else "existing unowned entry collides with CPP server name; pass --agy-adopt to replace"
                    ),
                    owned=False,
                ))
            elif actual_sha != owned[name]["sha256"]:
                statuses.append(ServerStatus(
                    name=name,
                    state="hand-edited",
                    transport=transport,
                    endpoint=redacted,
                    reason="owned MCP entry was modified outside CPP; pass --agy-adopt to overwrite with backup",
                    owned=True,
                ))
            elif actual_sha != want_sha:
                statuses.append(ServerStatus(
                    name=name,
                    state="stale",
                    transport=transport,
                    endpoint=redacted,
                    reason="owned MCP entry differs from current desired CPP registration",
                    owned=True,
                ))
            else:
                statuses.append(ServerStatus(
                    name=name,
                    state="current",
                    transport=transport,
                    endpoint=redacted,
                    reason="matches desired CPP registration",
                    owned=True,
                ))
        else:
            # Owned previously, not in current requested subset; validate integrity + transport.
            actual_sha = canonical_entry_sha256(actual)
            if actual_sha != owned[name]["sha256"]:
                statuses.append(ServerStatus(
                    name=name,
                    state="hand-edited",
                    transport=transport,
                    endpoint=redacted,
                    reason="owned MCP entry was modified outside CPP",
                    owned=True,
                ))
            else:
                statuses.append(ServerStatus(
                    name=name,
                    state="current",
                    transport=transport,
                    endpoint=redacted,
                    reason="owned MCP entry intact",
                    owned=True,
                ))
    return tuple(statuses), foreign_count


def _validate_desired_specs(desired: Mapping[str, Mapping[str, Any]]) -> None:
    if not desired:
        raise McpConfigRefused("desired MCP server set is empty")
    for name, spec in desired.items():
        if not isinstance(name, str) or not name.strip():
            raise McpConfigRefused("MCP server name must be a non-empty string")
        kind, reason = classify_transport(spec)
        if kind == "unsupported-transport":
            raise McpConfigRefused(f"desired server {name!r} violates transport policy: {reason}")


def check_agy_mcp(
    home: Path,
    desired: Mapping[str, Mapping[str, Any]],
    *,
    selected: bool = False,
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> AgyMcpReport:
    """Read-only static fidelity and transport-policy check for `~/.gemini/config/mcp_config.json`."""
    config_rel = "~/.gemini/config/mcp_config.json"
    health_note = "unknown (static config check only; live server not probed)"
    try:
        _validate_desired_specs(desired)
        _check_deferred(home, deferred)
        with _open_config_dir(home, create=False) as config_fd:
            if config_fd is None:
                if selected:
                    statuses = tuple(
                        ServerStatus(
                            name=name,
                            state="absent",
                            transport="none",
                            endpoint="<absent>",
                            reason="~/.gemini/config/mcp_config.json is absent",
                            owned=False,
                        )
                        for name in sorted(desired)
                    )
                    return AgyMcpReport(
                        schema=1, harness="antigravity", operation="check", verdict="absent",
                        exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
                        servers=statuses, foreign_entries_preserved=0, foreign_top_level_keys=(),
                        reason="AGY config directory is absent",
                    )
                return AgyMcpReport(
                    schema=1, harness="antigravity", operation="check", verdict="not-applicable",
                    exit_code=EXIT_NOT_APPLICABLE, config_path=config_rel, health=health_note,
                    servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
                    reason="no AGY installation or managed MCP ledger present",
                )
            with _coordination_lock(config_fd, write=False, timeout=lock_timeout):
                raw_cfg, _mode = _read_regular_file(config_fd, "mcp_config.json", "mcp_config.json")
                owned = _read_ownership(config_fd)
                if raw_cfg is None and not owned and not selected:
                    return AgyMcpReport(
                        schema=1, harness="antigravity", operation="check", verdict="not-applicable",
                        exit_code=EXIT_NOT_APPLICABLE, config_path=config_rel, health=health_note,
                        servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
                        reason="mcp_config.json and CPP MCP ledger are absent",
                    )
                if raw_cfg is None:
                    doc: dict[str, Any] = {}
                else:
                    doc = _parse_json_object(raw_cfg, "mcp_config.json")
                actual_servers, foreign_top = _extract_mcp_servers(doc)
                statuses, foreign_count = _evaluate_servers(actual_servers, desired, owned)
                verdict, code = _aggregate_verdict(statuses)
                return AgyMcpReport(
                    schema=1, harness="antigravity", operation="check", verdict=verdict,
                    exit_code=code, config_path=config_rel, health=health_note,
                    servers=statuses, foreign_entries_preserved=foreign_count,
                    foreign_top_level_keys=foreign_top,
                    reason="" if code == 0 else f"AGY MCP static check verdict: {verdict}",
                )
    except McpConfigRefused as exc:
        return AgyMcpReport(
            schema=1, harness="antigravity", operation="check", verdict="unmanaged",
            exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
            reason=str(exc),
        )
    except McpConfigUnknown as exc:
        return AgyMcpReport(
            schema=1, harness="antigravity", operation="check", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
            reason=str(exc),
        )


def merge_agy_mcp(
    home: Path,
    desired: Mapping[str, Mapping[str, Any]],
    *,
    adopt: frozenset[str] = frozenset(),
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> AgyMcpReport:
    """Option B key-scoped merge into `~/.gemini/config/mcp_config.json` under coordination lock."""
    config_rel = "~/.gemini/config/mcp_config.json"
    health_note = "unknown (static config merge only; live server not probed)"
    try:
        _validate_desired_specs(desired)
        _check_deferred(home, deferred)
        with _open_config_dir(home, create=True) as config_fd:
            if config_fd is None:
                raise McpConfigUnknown("cannot open or create ~/.gemini/config")
            with _coordination_lock(config_fd, write=True, timeout=lock_timeout):
                raw_cfg, existing_mode = _read_regular_file(config_fd, "mcp_config.json", "mcp_config.json")
                owned = _read_ownership(config_fd)
                doc = {} if raw_cfg is None else _parse_json_object(raw_cfg, "mcp_config.json")
                actual_servers, foreign_top = _extract_mcp_servers(doc)

                new_servers = dict(actual_servers)
                new_owned = dict(owned)
                backup_rel: str | None = None
                mutated_config = False
                mutated_ledger = False

                for name in sorted(desired):
                    spec = dict(desired[name])
                    kind, _ = classify_transport(spec)
                    want_sha = canonical_entry_sha256(spec)
                    if name not in actual_servers:
                        new_servers[name] = spec
                        new_owned[name] = {"sha256": want_sha, "transport": kind}
                        mutated_config = True
                        mutated_ledger = True
                        continue

                    actual = actual_servers[name]
                    actual_sha = canonical_entry_sha256(actual) if isinstance(actual, dict) else ""
                    if name not in owned:
                        if isinstance(actual, dict) and actual_sha == want_sha:
                            # Exact-match legacy entry: record ownership without touching bytes.
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_ledger = True
                        elif name in adopt:
                            if backup_rel is None and raw_cfg is not None:
                                backup_rel = _write_backup(config_fd, raw_cfg)
                            new_servers[name] = spec
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_config = True
                            mutated_ledger = True
                        # else: leave unowned collision untouched; reported as unmanaged below
                    else:
                        if actual_sha != owned[name]["sha256"]:
                            if name in adopt:
                                if backup_rel is None and raw_cfg is not None:
                                    backup_rel = _write_backup(config_fd, raw_cfg)
                                new_servers[name] = spec
                                new_owned[name] = {"sha256": want_sha, "transport": kind}
                                mutated_config = True
                                mutated_ledger = True
                            # else: leave hand-edited entry untouched; reported as hand-edited below
                        elif actual_sha != want_sha:
                            new_servers[name] = spec
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_config = True
                            mutated_ledger = True

                if mutated_config:
                    out_doc = dict(doc)
                    out_doc["mcpServers"] = new_servers
                    payload = (json.dumps(out_doc, sort_keys=True, indent=2) + "\n").encode("utf-8")
                    target_mode = (existing_mode & 0o644) if existing_mode is not None else 0o600
                    _write_atomic_file(config_fd, "mcp_config.json", payload, mode=target_mode)
                if mutated_ledger:
                    _write_ownership(config_fd, new_owned)

                statuses, foreign_count = _evaluate_servers(new_servers, desired, new_owned)
                verdict, code = _aggregate_verdict(statuses)
                return AgyMcpReport(
                    schema=1, harness="antigravity", operation="merge", verdict=verdict,
                    exit_code=code, config_path=config_rel, health=health_note,
                    servers=statuses, foreign_entries_preserved=foreign_count,
                    foreign_top_level_keys=foreign_top, backup_path=backup_rel,
                    reason="" if code == 0 else f"AGY MCP merge completed with unresolved drift: {verdict}",
                )
    except McpConfigRefused as exc:
        return AgyMcpReport(
            schema=1, harness="antigravity", operation="merge", verdict="unmanaged",
            exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
            reason=str(exc),
        )
    except McpConfigUnknown as exc:
        return AgyMcpReport(
            schema=1, harness="antigravity", operation="merge", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys=(),
            reason=str(exc),
        )


def _extract_nonce_from_rpc(response: Mapping[str, Any]) -> str | None:
    result = response.get("result")
    if not isinstance(result, dict):
        return None
    if isinstance(result.get("nonce"), str):
        return result["nonce"]
    content = result.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                text = item["text"]
                match = re.search(r"nonce=([A-Za-z0-9_-]+)", text)
                if match:
                    return match.group(1)
    return None


def verify_stdio_nonce(
    server: str,
    entry: Mapping[str, Any],
    *,
    tool_name: str,
    expected_nonce: str,
    timeout: float = 10.0,
) -> LiveHealthResult:
    """Execute a real JSON-RPC stdio initialize + tools/call handshake and verify server nonce."""
    if not expected_nonce.strip():
        return LiveHealthResult(server, "stdio", False, expected_nonce, None, "expected_nonce must be non-empty")
    kind, reason = classify_transport(entry)
    if kind != "stdio":
        return LiveHealthResult(server, kind, False, expected_nonce, None, f"not a stdio server: {reason}")
    argv = [str(entry["command"]), *[str(a) for a in (entry.get("args") or [])]]
    proc_env = dict(os.environ)
    if isinstance(entry.get("env"), dict):
        proc_env.update({str(k): str(v) for k, v in entry["env"].items()})
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "cpp-agy-mcp-health", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": {}},
        },
    ]
    stdin_payload = "".join(json.dumps(m) + "\n" for m in messages)
    try:
        proc = subprocess.run(
            argv, input=stdin_payload, capture_output=True, text=True, timeout=timeout, env=proc_env, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return LiveHealthResult(server, "stdio", False, expected_nonce, None, f"stdio invocation failed: {exc}")
    observed: str | None = None
    init_ok = False
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        if msg.get("id") == 1 and isinstance(msg.get("result"), dict):
            init_ok = True
        elif msg.get("id") == 2:
            observed = _extract_nonce_from_rpc(msg)
    if not init_ok:
        return LiveHealthResult(server, "stdio", False, expected_nonce, observed, "missing initialize response")
    if observed != expected_nonce:
        return LiveHealthResult(
            server, "stdio", False, expected_nonce, observed,
            f"server nonce mismatch (observed={observed!r})",
        )
    return LiveHealthResult(server, "stdio", True, expected_nonce, observed, "verified stdio tool-call nonce")


def verify_streamable_http_nonce(
    server: str,
    entry: Mapping[str, Any],
    *,
    tool_name: str,
    expected_nonce: str,
    timeout: float = 10.0,
) -> LiveHealthResult:
    """Execute a real Streamable HTTP POST initialize + tools/call handshake and verify server nonce."""
    if not expected_nonce.strip():
        return LiveHealthResult(
            server, "streamable-http", False, expected_nonce, None, "expected_nonce must be non-empty"
        )
    kind, reason = classify_transport(entry)
    if kind != "streamable-http":
        return LiveHealthResult(
            server, kind, False, expected_nonce, None, f"not a streamable-http server: {reason}"
        )
    url = urlsplit(str(entry["serverUrl"]))
    if not url.hostname:
        return LiveHealthResult(server, "streamable-http", False, expected_nonce, None, "missing hostname")
    path = url.path or "/"
    if url.query:
        path += "?" + url.query
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if isinstance(entry.get("headers"), dict):
        headers.update({str(k): str(v) for k, v in entry["headers"].items()})

    conn_cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(url.hostname, url.port, timeout=timeout)
    try:
        init_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "cpp-agy-mcp-health", "version": "1"},
            },
        })
        conn.request("POST", path, body=init_body, headers=headers)
        resp1 = conn.getresponse()
        body1 = resp1.read()
        if resp1.status != 200:
            return LiveHealthResult(
                server, "streamable-http", False, expected_nonce, None, f"initialize HTTP {resp1.status}"
            )
        session_id = resp1.getheader("Mcp-Session-Id")
        call_headers = dict(headers)
        if session_id:
            call_headers["Mcp-Session-Id"] = session_id
        init_msg = json.loads(body1.decode("utf-8"))
        if not isinstance(init_msg, dict) or not isinstance(init_msg.get("result"), dict):
            return LiveHealthResult(server, "streamable-http", False, expected_nonce, None, "invalid initialize reply")

        call_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": {}},
        })
        conn.request("POST", path, body=call_body, headers=call_headers)
        resp2 = conn.getresponse()
        body2 = resp2.read()
        if resp2.status != 200:
            return LiveHealthResult(
                server, "streamable-http", False, expected_nonce, None, f"tools/call HTTP {resp2.status}"
            )
        call_msg = json.loads(body2.decode("utf-8"))
        observed = _extract_nonce_from_rpc(call_msg) if isinstance(call_msg, dict) else None
        if observed != expected_nonce:
            return LiveHealthResult(
                server, "streamable-http", False, expected_nonce, observed,
                f"server nonce mismatch (observed={observed!r})",
            )
        return LiveHealthResult(
            server, "streamable-http", True, expected_nonce, observed, "verified Streamable HTTP tool-call nonce"
        )
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return LiveHealthResult(server, "streamable-http", False, expected_nonce, None, f"HTTP probe failed: {exc}")
    finally:
        conn.close()


def render_report(report: AgyMcpReport) -> str:
    lines = [
        "Antigravity MCP Configuration Report",
        "====================================",
        f"Operation: {report.operation}",
        f"Verdict:   {report.verdict} (exit {report.exit_code})",
        f"Config:    {report.config_path}",
        f"Health:    {report.health}",
    ]
    if report.reason:
        lines.append(f"Reason:    {report.reason}")
    if report.backup_path:
        lines.append(f"Backup:    {report.backup_path}")
    lines.append(f"Foreign:   {report.foreign_entries_preserved} foreign mcpServers entry(ies) preserved")
    if report.foreign_top_level_keys:
        lines.append(f"Top-keys:  {', '.join(report.foreign_top_level_keys)} preserved")
    if report.servers:
        lines.append("")
        lines.append(f"{'Server':<22} {'State':<22} {'Transport':<18} {'Endpoint'}")
        lines.append(f"{'-' * 22} {'-' * 22} {'-' * 18} {'-' * 30}")
        for s in report.servers:
            lines.append(f"{s.name:<22} {s.state:<22} {s.transport:<18} {s.endpoint}")
            if s.reason and s.state != "current":
                lines.append(f"  reason: {s.reason}")
    return "\n".join(lines)
