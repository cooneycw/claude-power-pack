"""Qwen Code global MCP key-scoped merge and drift verification (#2078).

Implements Option B key-scoped management over measured `qwen 0.15.10` `~/.qwen/settings.json`:
- Coordinates under `~/.qwen/.cpp-skill-install.lock` (shared with Qwen skills and global rules).
- Preserves all foreign top-level keys (`$version`, auth, model, telemetry, etc.) and foreign
  `mcpServers` entries untouched.
- Enforces measured transport policy (`stdio` via `command` and Streamable HTTP via `httpUrl`;
  rejects legacy SSE `url`, `/sse` paths, `type: sse`, mixed `command`+`httpUrl`, type
  mismatches, and malformed hosts as `unsupported-transport`).
- Enforces root-to-config `O_NOFOLLOW` confinement, non-blocking regular-file checks (no FIFO
  hangs), duplicate-key/non-NaN/depth-capped JSON parsing and serialization, two-phase atomic
  staging with rollback, consistent read snapshots when unlocked, lexical+physical deferred-path
  matching, secret/endpoint redaction, and restrictive `0600` (or `existing_mode & 0o600` backup)
  permissions.
- Keeps static config fidelity strictly separate from live MCP server health.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import ipaddress
import json
import math
import os
import re
import stat
import time
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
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
MAX_LOCK_TIMEOUT = 3600.0
MAX_SERVER_TIMEOUT = 86_400_000

DEFAULT_SECOND_OPINION_URL = "http://127.0.0.1:8080"
_SAFE_CMD = re.compile(r"[A-Za-z0-9._-]+")
_DNS_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_JSON_NUM_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$")
_VALID_OWNED_TRANSPORTS = frozenset(("stdio", "streamable-http"))

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


class McpConfigUnknown(Exception):
    """Unexaminable, corrupt, symlinked, non-regular, unreadable, or locked MCP surface."""


class McpConfigRefused(Exception):
    """Policy refusal (e.g., deferred surface or invalid desired transport)."""

    def __init__(self, message: str, *, verdict: str = "unmanaged") -> None:
        super().__init__(message)
        self.verdict = verdict


@dataclass(frozen=True)
class ServerStatus:
    name: str
    state: str
    transport: str
    endpoint: str
    reason: str
    owned: bool


@dataclass(frozen=True)
class QwenMcpReport:
    schema: int
    harness: str
    operation: str
    verdict: str
    exit_code: int
    config_path: str
    health: str
    servers: tuple[ServerStatus, ...]
    foreign_entries_preserved: int
    foreign_top_level_keys_preserved: int
    backup_path: str | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _RawJsonFloat:
    """Lossless JSON floating-point token wrapper preserving exact numeric text."""

    __slots__ = ("raw", "value")

    def __init__(self, raw: str) -> None:
        if _JSON_NUM_RE.fullmatch(raw) is None:
            raise ValueError("invalid JSON number")
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("invalid JSON number") from exc
        if not dec.is_finite():
            raise ValueError("non-standard JSON float")
        self.raw = raw
        self.value = dec

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _RawJsonFloat):
            return self.raw == other.raw
        if isinstance(other, Decimal):
            return self.value == other
        return NotImplemented


def _validate_lock_timeout(timeout: object) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise McpConfigUnknown("lock_timeout must be a finite number between 0 and 3600")
    try:
        val = float(timeout)
    except OverflowError as exc:
        raise McpConfigUnknown("lock_timeout must be a finite number between 0 and 3600") from exc
    if not math.isfinite(val) or not (0.0 <= val <= MAX_LOCK_TIMEOUT):
        raise McpConfigUnknown("lock_timeout must be a finite number between 0 and 3600")
    return val


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON object key")
        out[key] = value
    return out


def _reject_json_constant(_token: str) -> Any:
    raise ValueError("non-standard JSON constant")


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


def _has_non_finite_float(value: Any) -> bool:
    stack: list[Any] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, float):
            if not math.isfinite(current):
                return True
        elif isinstance(current, Decimal):
            if not current.is_finite():
                return True
        elif isinstance(current, _RawJsonFloat):
            if not current.value.is_finite():
                return True
        elif isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return False


def _dumps_json_exact(value: Any, *, indent: int | None, _level: int = 0) -> str:
    """Deterministic RFC 8259 serializer preserving exact foreign JSON float tokens."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, _RawJsonFloat):
        return value.raw
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-standard JSON float")
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-standard JSON float")
        return json.dumps(value, allow_nan=False)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        if indent is None:
            return "[" + ",".join(_dumps_json_exact(item, indent=None) for item in value) + "]"
        pad = " " * (indent * (_level + 1))
        close_pad = " " * (indent * _level)
        inner = ",\n".join(f"{pad}{_dumps_json_exact(item, indent=indent, _level=_level + 1)}" for item in value)
        return f"[\n{inner}\n{close_pad}]"
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        keys = sorted(value.keys())
        for key in keys:
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings")
        if indent is None:
            return (
                "{"
                + ",".join(
                    f"{json.dumps(k)}:{_dumps_json_exact(value[k], indent=None)}" for k in keys
                )
                + "}"
            )
        pad = " " * (indent * (_level + 1))
        close_pad = " " * (indent * _level)
        inner = ",\n".join(
            f"{pad}{json.dumps(k)}: {_dumps_json_exact(value[k], indent=indent, _level=_level + 1)}"
            for k in keys
        )
        return f"{{\n{inner}\n{close_pad}}}"
    raise TypeError(f"unsupported JSON value type: {type(value).__name__}")


def _parse_json_object(raw: bytes, label: str) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise McpConfigUnknown(f"{label}: invalid UTF-8") from exc
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
            parse_float=_RawJsonFloat,
        )
    except RecursionError as exc:
        raise McpConfigUnknown(f"{label}: JSON nesting exceeds limit ({MAX_JSON_DEPTH})") from exc
    except ValueError as exc:
        msg = str(exc)
        if msg in ("duplicate JSON object key", "non-standard JSON constant", "non-standard JSON float"):
            raise McpConfigUnknown(f"{label}: {msg}") from exc
        raise McpConfigUnknown(f"{label}: invalid JSON syntax") from exc
    if not isinstance(parsed, dict):
        raise McpConfigUnknown(f"{label}: root must be a JSON object")
    if _exceeds_json_depth(parsed):
        raise McpConfigUnknown(f"{label}: JSON nesting exceeds limit ({MAX_JSON_DEPTH})")
    if _has_non_finite_float(parsed):
        raise McpConfigUnknown(f"{label}: non-standard JSON float refused")
    return parsed


def _serialize_and_validate_json(doc: Mapping[str, Any], label: str) -> bytes:
    if _exceeds_json_depth(doc):
        raise McpConfigUnknown(f"{label}: serialized JSON nesting exceeds limit ({MAX_JSON_DEPTH})")
    if _has_non_finite_float(doc):
        raise McpConfigUnknown(f"{label}: non-standard JSON float refused")
    try:
        text = _dumps_json_exact(doc, indent=2) + "\n"
    except (ValueError, TypeError) as exc:
        raise McpConfigUnknown(f"{label}: cannot serialize JSON") from exc
    payload = text.encode("utf-8")
    if len(payload) > MAX_CONFIG_BYTES:
        raise McpConfigUnknown(
            f"{label}: serialized output exceeds maximum supported size ({MAX_CONFIG_BYTES} bytes)"
        )
    return payload


def read_spec_json_file(path: Path) -> dict[str, Any]:
    """Read an explicit `--spec-json` file non-blockingly without following any symlink."""
    raw_path = str(path)
    if not raw_path or "\0" in raw_path or ".." in path.parts:
        raise McpConfigUnknown("--spec-json: invalid path")
    full_path = path if path.is_absolute() else (Path.cwd() / path)
    parts = [p for p in full_path.parts[1:] if p and p != "/"]
    if not parts:
        raise McpConfigUnknown("--spec-json: non-regular file refused (FIFO/socket/device/directory)")
    dir_parts, file_name = parts[:-1], parts[-1]
    cur_fd: int | None = None
    try:
        cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        for part in dir_parts:
            try:
                next_fd = os.open(part, _DIR_FLAGS, dir_fd=cur_fd)
            except FileNotFoundError as exc:
                raise McpConfigUnknown("--spec-json: file not found") from exc
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise McpConfigUnknown("--spec-json: symlink ancestor refused") from exc
                raise McpConfigUnknown(
                    f"--spec-json: cannot open ({exc.strerror or type(exc).__name__})"
                ) from exc
            os.close(cur_fd)
            cur_fd = next_fd
        raw, _mode = _read_regular_file(cur_fd, file_name, "--spec-json")
        if raw is None:
            raise McpConfigUnknown("--spec-json: file not found")
        return _parse_json_object(raw, "--spec-json")
    except OSError as exc:
        raise McpConfigUnknown(f"--spec-json: cannot open ({exc.strerror or type(exc).__name__})") from exc
    finally:
        if cur_fd is not None:
            os.close(cur_fd)


def canonical_entry_sha256(entry: Mapping[str, Any]) -> str:
    payload = _dumps_json_exact(entry, indent=None).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_valid_hostname(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) >= 0x7F for ch in host):
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    stripped = host[:-1] if host.endswith(".") else host
    if not stripped:
        return False
    labels = stripped.split(".")
    return all(_DNS_LABEL.fullmatch(label) is not None for label in labels)


def _redact_url(url: str) -> str:
    """Withhold endpoint identity (hostname, port, path, userinfo, and query)."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "configured URL (value withheld)"
    if parsed.scheme in ("http", "https"):
        return f"{parsed.scheme}://(value withheld)"
    return "configured URL (value withheld)"


def redact_server_entry(entry: object) -> str:
    """Redacted endpoint summary; never emits hostnames, ports, paths, env, headers, or args."""
    if not isinstance(entry, dict):
        return "<invalid>"
    if isinstance(entry.get("command"), str):
        cmd = entry["command"]
        safe_cmd = cmd if _SAFE_CMD.fullmatch(cmd) else "<redacted>"
        args = entry.get("args")
        if isinstance(args, list) and args:
            return f"stdio {safe_cmd} ({len(args)} arg(s), redacted)"
        return f"stdio {safe_cmd}"
    for key in ("httpUrl", "url", "serverUrl"):
        val = entry.get(key)
        if isinstance(val, str):
            return f"http {_redact_url(val)}"
    return "<unclassified>"


def _validate_optional_common_fields(entry: Mapping[str, Any]) -> str | None:
    timeout = entry.get("timeout")
    if timeout is not None:
        if isinstance(timeout, bool):
            return "'timeout' must be a positive finite number"
        if isinstance(timeout, _RawJsonFloat):
            if not timeout.value.is_finite() or timeout.value <= 0 or timeout.value > MAX_SERVER_TIMEOUT:
                return "'timeout' must be a positive finite number"
        elif isinstance(timeout, Decimal):
            if not timeout.is_finite() or timeout <= 0 or timeout > MAX_SERVER_TIMEOUT:
                return "'timeout' must be a positive finite number"
        elif isinstance(timeout, int):
            if timeout <= 0 or timeout > MAX_SERVER_TIMEOUT:
                return "'timeout' must be a positive finite number"
        elif isinstance(timeout, float):
            if not math.isfinite(timeout) or timeout <= 0 or timeout > MAX_SERVER_TIMEOUT:
                return "'timeout' must be a positive finite number"
        else:
            return "'timeout' must be a positive finite number"
    trust = entry.get("trust")
    if trust is not None and not isinstance(trust, bool):
        return "'trust' must be a boolean"
    desc = entry.get("description")
    if desc is not None and not isinstance(desc, str):
        return "'description' must be a string"
    for key in ("includeTools", "excludeTools"):
        val = entry.get(key)
        if val is not None and (not isinstance(val, list) or not all(isinstance(x, str) for x in val)):
            return f"'{key}' must be a list of strings"
    return None


def classify_transport(entry: object) -> tuple[str, str]:
    """Validate one `mcpServers.<name>` entry against measured `qwen 0.15.10` policy.

    Returns `(transport_kind, reason)` where `transport_kind` is one of:
    `"stdio"`, `"streamable-http"`, or `"unsupported-transport"`.
    """
    if not isinstance(entry, dict):
        return "unsupported-transport", "MCP server entry must be a JSON object"
    if _has_non_finite_float(entry):
        return "unsupported-transport", "MCP server entry contains non-standard JSON float (NaN/Infinity)"

    raw_type = entry.get("type")
    norm_type: str | None = None
    if raw_type is not None:
        if not isinstance(raw_type, str):
            return "unsupported-transport", "MCP server 'type' field must be a string"
        norm_type = raw_type.strip().lower()
        if norm_type == "sse":
            return "unsupported-transport", "legacy SSE transport ('type: sse') is unsupported for CPP Qwen MCP"
        if norm_type not in ("stdio", "http", "streamable-http"):
            return "unsupported-transport", "unsupported MCP transport type"

    has_cmd = "command" in entry
    has_http_url = "httpUrl" in entry
    has_legacy_url = "url" in entry
    has_server_url = "serverUrl" in entry

    if has_legacy_url:
        legacy_val = entry.get("url")
        if isinstance(legacy_val, str):
            try:
                path_segs = [s.lower() for s in urlsplit(legacy_val).path.split("/") if s]
            except ValueError:
                path_segs = []
            if path_segs and path_segs[-1] == "sse":
                return "unsupported-transport", "legacy SSE (/sse) transport is unsupported for CPP Qwen MCP"
        return "unsupported-transport", "legacy 'url' key; Qwen 0.15.10 Streamable HTTP requires 'httpUrl'"

    if has_server_url:
        return "unsupported-transport", "'serverUrl' is an Antigravity key; Qwen 0.15.10 Streamable HTTP uses 'httpUrl'"

    if has_cmd and has_http_url:
        return "unsupported-transport", "ambiguous MCP entry mixes stdio 'command' and HTTP 'httpUrl'"

    if norm_type == "stdio" and not has_cmd:
        return "unsupported-transport", "declared type 'stdio' requires 'command' and forbids 'httpUrl'"
    if norm_type in ("http", "streamable-http") and not has_http_url:
        return "unsupported-transport", "declared HTTP transport type requires 'httpUrl' and forbids 'command'"

    common_err = _validate_optional_common_fields(entry)
    if common_err is not None:
        return "unsupported-transport", common_err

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
        cwd = entry.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not cwd.strip()):
            return "unsupported-transport", "stdio 'cwd' must be a non-empty string"
        return "stdio", ""

    if has_http_url:
        url = entry.get("httpUrl")
        if not isinstance(url, str) or not url.strip():
            return "unsupported-transport", "Streamable HTTP 'httpUrl' must be a non-empty string"
        if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
            return "unsupported-transport", "Streamable HTTP 'httpUrl' must not contain whitespace or control chars"
        try:
            parsed = urlsplit(url)
            _ = parsed.port
        except ValueError:
            return "unsupported-transport", "malformed Streamable HTTP 'httpUrl'"
        if parsed.scheme not in ("http", "https") or not parsed.hostname or not _is_valid_hostname(parsed.hostname):
            return "unsupported-transport", "Streamable HTTP 'httpUrl' requires http(s) scheme and valid hostname"
        path_segs = [s.lower() for s in parsed.path.split("/") if s]
        if "sse" in path_segs:
            return "unsupported-transport", "legacy SSE (/sse) transport is unsupported for CPP Qwen MCP"
        headers = entry.get("headers")
        if headers is not None and (
            not isinstance(headers, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())
        ):
            return "unsupported-transport", "Streamable HTTP 'headers' must be a string-to-string object"
        return "streamable-http", ""

    return "unsupported-transport", "MCP entry missing valid stdio 'command' or Streamable HTTP 'httpUrl'"


def default_desired_servers(
    names: tuple[str, ...] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Standard CPP-managed Qwen MCP registrations (stdio + Streamable HTTP `httpUrl`)."""
    source_env = os.environ if env is None else env
    raw_base = (source_env.get("SECOND_OPINION_URL") or DEFAULT_SECOND_OPINION_URL).strip()
    try:
        parsed_base = urlsplit(raw_base)
    except ValueError:
        trimmed = raw_base.rstrip("/")
        so_url = trimmed if trimmed.endswith("/mcp") else f"{trimmed}/mcp"
    else:
        if parsed_base.scheme in ("http", "https") and parsed_base.netloc:
            clean_path = parsed_base.path.rstrip("/")
            if not clean_path.endswith("/mcp"):
                clean_path = f"{clean_path}/mcp" if clean_path else "/mcp"
            so_url = urlunsplit(
                (parsed_base.scheme, parsed_base.netloc, clean_path, parsed_base.query, parsed_base.fragment)
            )
        else:
            trimmed = raw_base.rstrip("/")
            so_url = trimmed if trimmed.endswith("/mcp") else f"{trimmed}/mcp"
    catalog: dict[str, dict[str, Any]] = {
        "second-opinion": {
            "httpUrl": so_url,
        },
        "playwright": {
            "args": ["-y", "@playwright/mcp@latest"],
            "command": "npx",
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
    config_dir = home / ".qwen"
    targets = (
        config_dir / "settings.json",
        config_dir / ".cpp-skill-install.lock",
        config_dir / ".cpp-managed",
    )
    for item in deferred:
        if item and _deferred_matches(item, home, targets):
            raise McpConfigRefused("Qwen MCP surface deferred by request", verdict="unmanaged")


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
            raise McpConfigUnknown(
                f"cannot create directory {name!r}: {exc.strerror or type(exc).__name__}"
            ) from exc
        try:
            return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise McpConfigUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
            raise McpConfigUnknown(
                f"cannot open directory {name!r}: {exc.strerror or type(exc).__name__}"
            ) from exc
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown(f"symlink or non-directory ancestor refused: {name!r}") from exc
        raise McpConfigUnknown(f"cannot open directory {name!r}: {exc.strerror or type(exc).__name__}") from exc


@contextmanager
def _open_config_dir(home: Path, *, create: bool) -> Iterator[int | None]:
    """Open `<home>/.qwen` descending with O_NOFOLLOW from `/` through every component."""
    if not home.is_absolute() or ".." in home.parts or "\0" in str(home):
        raise McpConfigUnknown("home path must be absolute without traversal")
    parts = [p for p in home.parts[1:] if p and p != "/"] + [".qwen"]
    cur_fd: int | None = None
    try:
        cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise McpConfigUnknown(f"cannot open filesystem root: {exc.strerror or type(exc).__name__}") from exc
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


def _file_stat_sig(dir_fd: int, name: str) -> tuple[int, int, int, int] | None:
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise McpConfigUnknown(f"cannot inspect {name!r}: {exc.strerror or type(exc).__name__}") from exc
    return (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _snapshot_meta(
    config_fd: int,
) -> tuple[tuple[int, int, int, int] | None, tuple[int, int, int, int] | None, bool]:
    cfg_sig = _file_stat_sig(config_fd, "settings.json")
    lock_present = _file_stat_sig(config_fd, ".cpp-skill-install.lock") is not None
    managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=False)
    ledger_sig: tuple[int, int, int, int] | None = None
    if managed_fd is not None:
        try:
            ledger_sig = _file_stat_sig(managed_fd, "mcp-ownership.json")
        finally:
            os.close(managed_fd)
    return (cfg_sig, ledger_sig, lock_present)


def _read_regular_file(dir_fd: int, name: str, label: str) -> tuple[bytes | None, int | None]:
    """Read a regular file non-blockingly without following symlinks (prevents FIFO hangs)."""
    try:
        fd = os.open(name, _FILE_READ_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown(f"{label}: symlink target refused") from exc
        raise McpConfigUnknown(f"{label}: cannot open ({exc.strerror or type(exc).__name__})") from exc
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
        raise McpConfigUnknown(f"{label}: read failed ({exc.strerror or type(exc).__name__})") from exc
    finally:
        os.close(fd)


def _stage_temp_file(dir_fd: int, name: str, content: bytes, mode: int = 0o600) -> str:
    """Validate destination and stage a synced temp file without replacing the target yet."""
    if "/" in name or "\\" in name or "\0" in name or name in ("", ".", ".."):
        raise McpConfigUnknown(f"unsafe filename {name!r}")
    try:
        existing = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        existing = None
    except OSError as exc:
        raise McpConfigUnknown(f"cannot inspect {name!r}: {exc.strerror or type(exc).__name__}") from exc
    if existing is not None:
        if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode):
            raise McpConfigUnknown(f"{name!r}: symlink or non-regular destination refused")

    safe_mode = mode & 0o644
    tmp_name = f".{name}.cpp-tmp-{uuid.uuid4().hex}"
    try:
        fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
    except OSError as exc:
        raise McpConfigUnknown(f"cannot stage {name!r}: {exc.strerror or type(exc).__name__}") from exc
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
        return tmp_name
    except OSError as exc:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise McpConfigUnknown(f"cannot write {name!r}: {exc.strerror or type(exc).__name__}") from exc
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _commit_staged_file(dir_fd: int, tmp_name: str, name: str) -> None:
    try:
        os.replace(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except OSError as exc:
        raise McpConfigUnknown(f"cannot commit {name!r}: {exc.strerror or type(exc).__name__}") from exc
    try:
        os.fsync(dir_fd)
    except OSError:
        pass


def _write_atomic_file(dir_fd: int, name: str, content: bytes, mode: int = 0o600) -> None:
    tmp_name = _stage_temp_file(dir_fd, name, content, mode=mode)
    try:
        _commit_staged_file(dir_fd, tmp_name, name)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


@contextmanager
def _coordination_lock(config_fd: int, *, write: bool, timeout: float = 5.0) -> Iterator[bool]:
    """Acquire CPP coordination lock `.cpp-skill-install.lock` inside `config_fd`."""
    bounded_timeout = _validate_lock_timeout(timeout)
    lock_name = ".cpp-skill-install.lock"
    flags = (os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK) if write else _FILE_READ_FLAGS
    try:
        if write:
            fd = os.open(lock_name, flags, 0o600, dir_fd=config_fd)
        else:
            fd = os.open(lock_name, flags, dir_fd=config_fd)
    except FileNotFoundError:
        if not write:
            yield False
            return
        raise McpConfigUnknown("cannot create coordination lock")
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise McpConfigUnknown("coordination lock symlink refused") from exc
        raise McpConfigUnknown(f"cannot open coordination lock: {exc.strerror or type(exc).__name__}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise McpConfigUnknown("coordination lock is not a regular file")
        op = (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = time.monotonic() + bounded_timeout
        while True:
            try:
                fcntl.flock(fd, op)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise McpConfigUnknown("coordination lock unavailable (busy)") from exc
                time.sleep(0.02)
            except OSError as exc:
                raise McpConfigUnknown(
                    f"coordination lock error: {exc.strerror or type(exc).__name__}"
                ) from exc
        try:
            yield True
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
        raw, ledger_mode = _read_regular_file(managed_fd, "mcp-ownership.json", "mcp-ownership.json")
    finally:
        os.close(managed_fd)
    if raw is None:
        return {}
    if ledger_mode is None or (ledger_mode & 0o077) != 0:
        raise McpConfigUnknown("mcp-ownership.json: insecure permissions (group/world access refused)")
    doc = _parse_json_object(raw, "mcp-ownership.json")
    schema = doc.get("schema")
    if (
        type(schema) is not int
        or schema != 1
        or doc.get("producer") != "claude-power-pack"
        or doc.get("harness") != "qwen"
    ):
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
        if (
            not isinstance(sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)
            or not isinstance(transport, str)
            or transport not in _VALID_OWNED_TRANSPORTS
        ):
            raise McpConfigUnknown("mcp-ownership.json: malformed digest or transport")
        validated[name] = {"sha256": sha, "transport": transport}
    return validated


def _read_consistent_state(
    config_fd: int, *, lock_timeout: float
) -> tuple[bytes | None, dict[str, dict[str, str]]]:
    """Read `settings.json` and ownership ledger consistently without creating files."""
    for _attempt in range(2):
        with _coordination_lock(config_fd, write=False, timeout=lock_timeout) as locked:
            if locked:
                raw_cfg, _mode = _read_regular_file(config_fd, "settings.json", "settings.json")
                owned = _read_ownership(config_fd)
                return raw_cfg, owned
            before = _snapshot_meta(config_fd)
            if before[2]:
                continue
            raw_cfg, _mode = _read_regular_file(config_fd, "settings.json", "settings.json")
            owned = _read_ownership(config_fd)
            raw_cfg_after, _mode2 = _read_regular_file(config_fd, "settings.json", "settings.json")
            after = _snapshot_meta(config_fd)
            if not after[2] and before == after and raw_cfg_after == raw_cfg:
                return raw_cfg, owned
    raise McpConfigUnknown("concurrent mutation detected during read-only check")


def _build_ownership_payload(entries: Mapping[str, Mapping[str, str]]) -> bytes:
    doc = {
        "entries": {k: dict(v) for k, v in sorted(entries.items())},
        "harness": "qwen",
        "producer": "claude-power-pack",
        "schema": 1,
    }
    return _serialize_and_validate_json(doc, "mcp-ownership.json")


def _write_backup(config_fd: int, raw: bytes, *, source_mode: int | None = None) -> str:
    managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=True, mode=0o700)
    if managed_fd is None:
        raise McpConfigUnknown("cannot create .cpp-managed directory for backup")
    try:
        backups_fd = _open_child_dir(managed_fd, "backups", create=True, mode=0o700)
        if backups_fd is None:
            raise McpConfigUnknown("cannot create backups directory")
        try:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            name = f"settings.{stamp}.{uuid.uuid4().hex[:8]}.json"
            backup_mode = (source_mode & 0o600) if source_mode is not None else 0o600
            _write_atomic_file(backups_fd, name, raw, mode=backup_mode)
            return f".cpp-managed/backups/{name}"
        finally:
            os.close(backups_fd)
    finally:
        os.close(managed_fd)


def _validate_existing_ownership_consistency(
    actual_servers: Mapping[str, Any],
    owned: Mapping[str, Mapping[str, str]],
) -> None:
    """Fail closed before any mutation if the ownership ledger disagrees with settings.json."""
    for name, entry in owned.items():
        if name not in actual_servers:
            continue
        actual = actual_servers[name]
        if not isinstance(actual, dict):
            continue
        actual_transport, _ = classify_transport(actual)
        if actual_transport == "unsupported-transport":
            continue
        actual_sha = canonical_entry_sha256(actual)
        if actual_sha == entry["sha256"] and entry["transport"] != actual_transport:
            raise McpConfigUnknown("mcp-ownership.json: recorded transport disagrees with settings.json")


def _extract_mcp_servers(doc: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    foreign_top_count = sum(1 for k in doc if k != "mcpServers")
    if "mcpServers" not in doc:
        return {}, foreign_top_count
    raw_servers = doc["mcpServers"]
    if not isinstance(raw_servers, dict):
        raise McpConfigUnknown("settings.json: 'mcpServers' must be a JSON object")
    return dict(raw_servers), foreign_top_count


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
                    "owned CPP MCP entry missing from settings.json"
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
                        else "existing unowned entry collides with CPP server name; pass --adopt to replace"
                    ),
                    owned=False,
                ))
            elif actual_sha != owned[name]["sha256"]:
                statuses.append(ServerStatus(
                    name=name,
                    state="hand-edited",
                    transport=transport,
                    endpoint=redacted,
                    reason="owned MCP entry was modified outside CPP; pass --adopt to overwrite with backup",
                    owned=True,
                ))
            elif owned[name]["transport"] != transport:
                raise McpConfigUnknown("mcp-ownership.json: recorded transport disagrees with settings.json")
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
            elif owned[name]["transport"] != transport:
                raise McpConfigUnknown("mcp-ownership.json: recorded transport disagrees with settings.json")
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
        raise McpConfigRefused("desired MCP server set is empty", verdict="unmanaged")
    for name, spec in desired.items():
        if not isinstance(name, str) or not name.strip():
            raise McpConfigRefused("MCP server name must be a non-empty string", verdict="unmanaged")
        if _has_non_finite_float(spec):
            raise McpConfigUnknown(f"desired server {name!r} contains non-standard JSON float (NaN/Infinity)")
        kind, reason = classify_transport(spec)
        if kind == "unsupported-transport":
            raise McpConfigRefused(
                f"desired server {name!r} violates transport policy: {reason}",
                verdict="unsupported-transport",
            )


def check_qwen_mcp(
    home: Path,
    desired: Mapping[str, Mapping[str, Any]],
    *,
    selected: bool = False,
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> QwenMcpReport:
    """Read-only static fidelity and transport-policy check for `~/.qwen/settings.json`."""
    config_rel = "~/.qwen/settings.json"
    health_note = "unknown (static config check only; live server not probed)"
    try:
        bounded_timeout = _validate_lock_timeout(lock_timeout)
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
                            reason="~/.qwen/settings.json is absent",
                            owned=False,
                        )
                        for name in sorted(desired)
                    )
                    return QwenMcpReport(
                        schema=1, harness="qwen", operation="check", verdict="absent",
                        exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
                        servers=statuses, foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
                        reason="Qwen config directory is absent",
                    )
                return QwenMcpReport(
                    schema=1, harness="qwen", operation="check", verdict="not-applicable",
                    exit_code=EXIT_NOT_APPLICABLE, config_path=config_rel, health=health_note,
                    servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
                    reason="no Qwen installation or managed MCP ledger present",
                )
            raw_cfg, owned = _read_consistent_state(config_fd, lock_timeout=bounded_timeout)
            if raw_cfg is None and not owned and not selected:
                return QwenMcpReport(
                    schema=1, harness="qwen", operation="check", verdict="not-applicable",
                    exit_code=EXIT_NOT_APPLICABLE, config_path=config_rel, health=health_note,
                    servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
                    reason="settings.json and CPP MCP ledger are absent",
                )
            doc: dict[str, Any] = {} if raw_cfg is None else _parse_json_object(raw_cfg, "settings.json")
            actual_servers, foreign_top_count = _extract_mcp_servers(doc)
            _validate_existing_ownership_consistency(actual_servers, owned)
            if not selected and not owned and not (set(actual_servers) & set(desired)):
                return QwenMcpReport(
                    schema=1, harness="qwen", operation="check", verdict="not-applicable",
                    exit_code=EXIT_NOT_APPLICABLE, config_path=config_rel, health=health_note,
                    servers=(), foreign_entries_preserved=len(actual_servers),
                    foreign_top_level_keys_preserved=foreign_top_count,
                    reason="no CPP-owned Qwen MCP entries or colliding keys present",
                )
            statuses, foreign_count = _evaluate_servers(actual_servers, desired, owned)
            verdict, code = _aggregate_verdict(statuses)
            return QwenMcpReport(
                schema=1, harness="qwen", operation="check", verdict=verdict,
                exit_code=code, config_path=config_rel, health=health_note,
                servers=statuses, foreign_entries_preserved=foreign_count,
                foreign_top_level_keys_preserved=foreign_top_count,
                reason="" if code == 0 else f"Qwen MCP static check verdict: {verdict}",
            )
    except McpConfigRefused as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="check", verdict=exc.verdict,
            exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=str(exc),
        )
    except McpConfigUnknown as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="check", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=str(exc),
        )
    except OSError as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="check", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=f"filesystem error ({exc.strerror or type(exc).__name__})",
        )


def merge_qwen_mcp(
    home: Path,
    desired: Mapping[str, Mapping[str, Any]],
    *,
    adopt: frozenset[str] = frozenset(),
    deferred: tuple[str, ...] = (),
    lock_timeout: float = 5.0,
) -> QwenMcpReport:
    """Option B key-scoped merge into `~/.qwen/settings.json` under coordination lock."""
    config_rel = "~/.qwen/settings.json"
    health_note = "unknown (static config merge only; live server not probed)"
    try:
        bounded_timeout = _validate_lock_timeout(lock_timeout)
        _validate_desired_specs(desired)
        _check_deferred(home, deferred)
        with _open_config_dir(home, create=True) as config_fd:
            if config_fd is None:
                raise McpConfigUnknown("cannot open or create ~/.qwen")
            with _coordination_lock(config_fd, write=True, timeout=bounded_timeout):
                raw_cfg, existing_mode = _read_regular_file(config_fd, "settings.json", "settings.json")
                owned = _read_ownership(config_fd)
                doc = {} if raw_cfg is None else _parse_json_object(raw_cfg, "settings.json")
                actual_servers, foreign_top_count = _extract_mcp_servers(doc)
                _validate_existing_ownership_consistency(actual_servers, owned)

                new_servers = dict(actual_servers)
                new_owned = dict(owned)
                needs_backup = False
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
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_ledger = True
                        elif name in adopt:
                            needs_backup = True
                            new_servers[name] = spec
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_config = True
                            mutated_ledger = True
                    else:
                        if actual_sha != owned[name]["sha256"]:
                            if name in adopt:
                                needs_backup = True
                                new_servers[name] = spec
                                new_owned[name] = {"sha256": want_sha, "transport": kind}
                                mutated_config = True
                                mutated_ledger = True
                        elif actual_sha != want_sha:
                            new_servers[name] = spec
                            new_owned[name] = {"sha256": want_sha, "transport": kind}
                            mutated_config = True
                            mutated_ledger = True

                cfg_payload: bytes | None = None
                if mutated_config:
                    out_doc = dict(doc)
                    out_doc["mcpServers"] = new_servers
                    cfg_payload = _serialize_and_validate_json(out_doc, "settings.json")
                ledger_payload: bytes | None = None
                if mutated_ledger:
                    ledger_payload = _build_ownership_payload(new_owned)

                backup_rel: str | None = None
                if needs_backup and raw_cfg is not None:
                    backup_rel = _write_backup(config_fd, raw_cfg, source_mode=existing_mode)

                managed_fd: int | None = None
                ledger_tmp: str | None = None
                cfg_tmp: str | None = None
                config_committed = False
                try:
                    if ledger_payload is not None:
                        managed_fd = _open_child_dir(config_fd, ".cpp-managed", create=True, mode=0o700)
                        if managed_fd is None:
                            raise McpConfigUnknown("cannot create .cpp-managed directory")
                        ledger_tmp = _stage_temp_file(managed_fd, "mcp-ownership.json", ledger_payload, mode=0o600)
                    if cfg_payload is not None:
                        target_mode = (existing_mode & 0o644) if existing_mode is not None else 0o600
                        cfg_tmp = _stage_temp_file(config_fd, "settings.json", cfg_payload, mode=target_mode)

                    if cfg_tmp is not None:
                        _commit_staged_file(config_fd, cfg_tmp, "settings.json")
                        cfg_tmp = None
                        config_committed = True
                    if ledger_tmp is not None and managed_fd is not None:
                        try:
                            _commit_staged_file(managed_fd, ledger_tmp, "mcp-ownership.json")
                            ledger_tmp = None
                        except Exception as commit_exc:
                            if config_committed:
                                try:
                                    if raw_cfg is None:
                                        os.unlink("settings.json", dir_fd=config_fd)
                                    else:
                                        restore_mode = (
                                            (existing_mode & 0o644) if existing_mode is not None else 0o600
                                        )
                                        _write_atomic_file(config_fd, "settings.json", raw_cfg, mode=restore_mode)
                                except Exception as rb_exc:
                                    raise McpConfigUnknown(
                                        f"partial commit: ledger commit failed ({commit_exc}); "
                                        f"rollback of settings.json also failed ({rb_exc}) - "
                                        "manual recovery required"
                                    ) from commit_exc
                            raise
                finally:
                    if cfg_tmp is not None:
                        try:
                            os.unlink(cfg_tmp, dir_fd=config_fd)
                        except OSError:
                            pass
                    if ledger_tmp is not None and managed_fd is not None:
                        try:
                            os.unlink(ledger_tmp, dir_fd=managed_fd)
                        except OSError:
                            pass
                    if managed_fd is not None:
                        os.close(managed_fd)

                statuses, foreign_count = _evaluate_servers(new_servers, desired, new_owned)
                verdict, code = _aggregate_verdict(statuses)
                return QwenMcpReport(
                    schema=1, harness="qwen", operation="merge", verdict=verdict,
                    exit_code=code, config_path=config_rel, health=health_note,
                    servers=statuses, foreign_entries_preserved=foreign_count,
                    foreign_top_level_keys_preserved=foreign_top_count, backup_path=backup_rel,
                    reason="" if code == 0 else f"Qwen MCP merge completed with unresolved drift: {verdict}",
                )
    except McpConfigRefused as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="merge", verdict=exc.verdict,
            exit_code=EXIT_DRIFT, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=str(exc),
        )
    except McpConfigUnknown as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="merge", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=str(exc),
        )
    except OSError as exc:
        return QwenMcpReport(
            schema=1, harness="qwen", operation="merge", verdict="unknown",
            exit_code=EXIT_UNKNOWN, config_path=config_rel, health=health_note,
            servers=(), foreign_entries_preserved=0, foreign_top_level_keys_preserved=0,
            reason=f"filesystem error ({exc.strerror or type(exc).__name__})",
        )


def render_human(report: QwenMcpReport, *, quiet: bool = False) -> str:
    if quiet:
        return f"QWEN_MCP: {report.verdict}"
    lines = [
        f"Qwen MCP ({report.operation}): {report.verdict} [{report.config_path}]",
        f"  health: {report.health}",
        f"  foreign mcpServers preserved: {report.foreign_entries_preserved}",
    ]
    if report.foreign_top_level_keys_preserved:
        lines.append(f"  foreign top-level keys preserved: {report.foreign_top_level_keys_preserved}")
    if report.backup_path:
        lines.append(f"  backup: {report.backup_path}")
    for srv in report.servers:
        lines.append(f"  - {srv.name}: {srv.state} ({srv.transport}; {srv.endpoint}) - {srv.reason}")
    if report.reason:
        lines.append(f"  detail: {report.reason}")
    return "\n".join(lines)
