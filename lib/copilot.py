"""Claude child runner on a session-provided Copilot gateway (#2036, #2065).

The child environment is constructed from empty, equivalent to env -i. Never
put gateway authentication in argv or relay raw child diagnostics.
"""

from __future__ import annotations

import codecs
import contextlib
import errno
import hashlib
import http.client
import io
import json
import math
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

UUID_RE = re.compile(r"\A[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\Z")
MODEL_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
DEFAULT_TIMEOUT = 600
MIN_TIMEOUT = 1
MAX_TIMEOUT = 3600
MAX_PROMPT_BYTES = 8 * 1024 * 1024
MAX_STDOUT_BYTES = 16 * 1024 * 1024
MAX_STDERR_BYTES = 2 * 1024 * 1024
MAX_QUOTA_INT = 10**12
MAX_SCOPE_INT = 10**12
MAX_TIMESTAMP_INT = 10**15
MAX_JSON_DEPTH = 128
PREMIUM_STATES = frozenset({"known", "unknown", "exhausted"})
EXEC_DISALLOWED_TOOLS = ("WebFetch", "WebSearch")
PROHIBITED_WEB_BLOCK_TYPES = frozenset({"server_tool_use", "web_search_tool_result", "web_fetch_tool_result"})
STREAM_EVENT_TYPES = frozenset({"system", "assistant", "user", "result"})
ASSISTANT_BLOCK_TYPES = frozenset({"text", "thinking", "redacted_thinking", "tool_use"})
USER_BLOCK_TYPES = frozenset({"text", "tool_result"})
TOOL_RESULT_CONTENT_TYPES = frozenset({"text", "image", "document"})


class CopilotUnavailable(ValueError):
    """The requested run cannot establish its contract."""


def _exceeds_json_depth(value: object, max_depth: int = MAX_JSON_DEPTH) -> bool:
    """Iteratively verify JSON nesting depth without consuming Python call-stack frames."""
    stack: list[tuple[object, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            return True
        if isinstance(current, dict):
            for child in current.values():
                if isinstance(child, (dict, list, tuple)):
                    stack.append((child, depth + 1))
        elif isinstance(current, (list, tuple)):
            for child in current:
                if isinstance(child, (dict, list, tuple)):
                    stack.append((child, depth + 1))
    return False


def strict_json_loads(raw: str | bytes, *, context: str = "JSON") -> object:
    """Parse JSON while rejecting duplicate keys, NaN/Infinity constants, and malformed/deep input."""

    def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, val in pairs:
            if key in result:
                raise CopilotUnavailable(f"{context} contains duplicate JSON keys")
            result[key] = val
        return result

    def _no_nonstandard_constant(token: str) -> object:
        raise CopilotUnavailable(f"{context} contains nonstandard JSON constant")

    try:
        parsed = json.loads(raw, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_nonstandard_constant)
    except CopilotUnavailable:
        raise
    except (ValueError, RecursionError, TypeError, UnicodeDecodeError):
        raise CopilotUnavailable(f"{context} is malformed") from None
    if _exceeds_json_depth(parsed, MAX_JSON_DEPTH):
        raise CopilotUnavailable(f"{context} exceeds maximum JSON nesting depth")
    return parsed


def validate_timeout(value: object) -> float:
    """Validate bounded finite timeout in seconds [MIN_TIMEOUT, MAX_TIMEOUT]."""
    if type(value) is bool or not isinstance(value, (int, float)):
        raise CopilotUnavailable("timeout must be a finite number between 1 and 3600 seconds")
    try:
        numeric = float(value)
    except OverflowError:
        raise CopilotUnavailable("timeout must be a finite number between 1 and 3600 seconds") from None
    if not math.isfinite(numeric) or numeric < MIN_TIMEOUT or numeric > MAX_TIMEOUT:
        raise CopilotUnavailable("timeout must be a finite number between 1 and 3600 seconds")
    return numeric


def gateway_environment(parent: dict[str, str], home: Path, run_id: str) -> dict[str, str]:
    base = parent.get("ANTHROPIC_BASE_URL", "")
    token = parent.get("ANTHROPIC_AUTH_TOKEN", "")
    try:
        parsed = urlsplit(base)
        valid = (
            parsed.scheme in ("http", "https") and parsed.hostname and parsed.port != 0
            and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid or not token or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in token):
        raise CopilotUnavailable("session gateway URL/authentication unavailable")
    return {
        "PATH": parent.get("PATH", os.defpath),
        "HOME": str(home),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "LANG": "C.UTF-8",
        "ANTHROPIC_BASE_URL": base,
        "ANTHROPIC_AUTH_TOKEN": token,
        "CLAUDE_CODE_MAX_RETRIES": "0",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        # Selected by this launcher, never inherited from the caller.
        "ANTHROPIC_CUSTOM_HEADERS": f"X-CPP-Copilot-Run-Id: {run_id}",
    }


def gateway_json(parent: dict[str, str], path: str, *, seal: bool = False) -> dict:
    """One bounded direct request, no proxy discovery, redirects or retries."""
    environment = gateway_environment(parent, Path("/unused"), "unused")
    base = urlsplit(environment["ANTHROPIC_BASE_URL"])
    if not path.startswith("/v1/") or "?" in path or "#" in path:
        raise CopilotUnavailable("unsupported gateway evidence path")
    if seal and not re.fullmatch(r"/v1/receipts/[a-f0-9-]{36}/seal", path):
        raise CopilotUnavailable("unsupported gateway seal path")
    connection_type = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(base.hostname, base.port, timeout=15)
    try:
        headers = {
            "Authorization": "Bearer " + environment["ANTHROPIC_AUTH_TOKEN"],
            "Accept": "application/json",
        }
        if seal:
            headers["Content-Type"] = "application/json"
        connection.request("POST" if seal else "GET", base.path.rstrip("/") + path,
                           body=b"{}" if seal else None, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise CopilotUnavailable(f"gateway evidence unavailable (HTTP {response.status})")
        content = response.read(262145)
        if len(content) > 262144:
            raise CopilotUnavailable("gateway evidence exceeds its size budget")
        value = strict_json_loads(content, context="gateway evidence")
        if not isinstance(value, dict):
            raise CopilotUnavailable("gateway evidence must be a JSON object")
        return value
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if isinstance(exc, CopilotUnavailable):
            raise
        raise CopilotUnavailable("gateway evidence unreadable or unreachable") from None
    finally:
        connection.close()


# #2036: owner-approved own-key interface; producer qualification is pending.
# It is a separate seam so the gateway contract can be qualified without
# accepting transcript message.model or weakening the other receipt adapters.
def gateway_identity(packet: object, run_id: str, requested_model: str, status: dict) -> str:
    def require(condition: bool) -> None:
        if not condition:
            raise CopilotUnavailable("upstream identity unavailable: gateway evidence absent or mismatched")

    def positive(value: object) -> bool:
        return type(value) is int and 0 < value <= MAX_SCOPE_INT

    if not isinstance(packet, dict) or not isinstance(status, dict):
        raise CopilotUnavailable("upstream identity unavailable: gateway evidence absent or mismatched")
    require(isinstance(run_id, str) and bool(re.fullmatch(
        r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", run_id,
    )))
    require(isinstance(requested_model, str) and bool(requested_model.strip()))
    require(set(packet) == {"schema_version", "run_id", "environment", "session_id", "generation",
                            "registration_id", "state", "pending_requests", "requests", "allowance"})
    require(type(packet["schema_version"]) is int and packet["schema_version"] == 1)
    require(packet["run_id"] == run_id and packet["state"] == "sealed")
    require(type(packet["pending_requests"]) is int and packet["pending_requests"] == 0)
    require(status.get("environment") in ("dev", "prod"))
    require(positive(status.get("session_id")) and positive(status.get("generation")))
    require(positive(packet["session_id"]) and positive(packet["generation"]))
    require(isinstance(status.get("registration_id"), str) and bool(re.fullmatch(
        r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", status["registration_id"],
    )))
    scope = ("environment", "session_id", "generation", "registration_id")
    require(all(packet[key] == status[key] for key in scope))
    requests = packet["requests"]
    require(isinstance(requests, list) and 0 < len(requests) <= 1000)
    seen = set()
    models = set()
    attempts = 0
    for request in requests:
        require(isinstance(request, dict))
        require(set(request) == {"request_id", "provider", "requested_model", "upstream_model", "response_model",
                                 "initiator", "attempts", "outcome"})
        request_id = request["request_id"]
        require(isinstance(request_id, str) and bool(re.fullmatch(
            r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", request_id,
        )))
        require(request_id not in seen)
        seen.add(request_id)
        model = request["upstream_model"]
        require(isinstance(model, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", model)))
        require(request["response_model"] == model)
        require(request["provider"] == "github-copilot" and request["requested_model"] == requested_model)
        require(request["outcome"] == "ok" and request["initiator"] in ("user", "agent"))
        require(type(request["attempts"]) is int and 1 <= request["attempts"] <= 2)
        attempts += request["attempts"]
        models.add(model)
    require(len(models) == 1)
    require([request["request_id"] for request in requests] == sorted(seen))
    budget = packet["allowance"]
    require(isinstance(budget, dict) and set(budget) == {"used", "limit", "remaining"})
    for value in (*budget.values(), status.get("usedRequests"), status.get("remainingRequests")):
        require(type(value) is int and 0 <= value <= MAX_QUOTA_INT)
    require(budget["used"] >= status["usedRequests"] + attempts)
    require(budget["used"] + budget["remaining"] == budget["limit"]
            == status["usedRequests"] + status["remainingRequests"])
    return "claude/" + models.pop()


def managed_settings_paths(platform: str | None = None) -> tuple[Path, ...]:
    """The main managed-settings file for THIS platform, absolute only.

    #2038 review pass 3: listing every platform's path made the Windows one
    RELATIVE on POSIX, so a decoy file under the working directory could force a
    refusal. Only the current platform's absolute location is inspected.
    Managed drop-ins (managed-settings.d) are not inspected: which Claude
    versions read them is part of the real-binary qualification hold.
    """
    platform = platform or sys.platform
    if platform == "darwin":
        candidates = (Path("/Library/Application Support/ClaudeCode/managed-settings.json"),)
    elif platform.startswith("win"):
        candidates = (Path("C:\\ProgramData\\ClaudeCode\\managed-settings.json"),)
    else:
        candidates = (Path("/etc/claude-code/managed-settings.json"),)
    return tuple(path for path in candidates if path.is_absolute())


#: Hooks declared in the platform's managed policy run in the child whatever
#: --setting-sources / disableAllHooks say.
MANAGED_SETTINGS_PATHS = managed_settings_paths()


def refuse_managed_hooks(paths=None) -> None:
    """Refuse BEFORE launch when managed policy declares hooks (#2038 review).

    Only the host administrator can install managed policy, and that
    administrator already controls the host and the gateway key - so this is a
    documented limitation, not a sandbox. The check stops the launcher from
    claiming ambient hooks are disabled when it can see they are not. An
    unreadable or invalid managed file refuses too: unknown is not "no hooks".
    """
    for path in paths if paths is not None else MANAGED_SETTINGS_PATHS:
        if not path.exists():
            continue
        try:
            policy = strict_json_loads(path.read_text(), context="managed Claude policy")
        except (OSError, ValueError):
            raise CopilotUnavailable("managed Claude policy is unreadable; cannot confirm hooks are disabled") from None
        if not isinstance(policy, dict) or policy.get("hooks"):
            raise CopilotUnavailable("managed Claude policy declares hooks; the read-only child cannot run")


def same_json(left: object, right: object) -> bool:
    """Type-sensitive JSON equality (#2038 review).

    Python's == treats true, 1 and 1.0 as equal, so a seal and a refetch that a
    schema distinguishes could compare equal. Canonical JSON keeps them apart;
    once both sides are typed-equal, validating one validates the other.
    """
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def validate_status_reply(raw_status: object, *, require_budget: bool = True) -> dict[str, object]:
    """Validate a gateway /v1/status reply strictly: enabled, scope, quota, and optional producer fields.

    Refuses by name when the gateway is disabled, quota is exhausted, or any
    required or optional known field fails strict type validation. Never echoes
    raw response text or credentials (#2065).
    """
    if not isinstance(raw_status, dict):
        raise CopilotUnavailable(
            "upstream identity unavailable: gateway session scope unavailable (status schema unverified)"
        )
    if "enabled" in raw_status:
        enabled = raw_status["enabled"]
        if type(enabled) is not bool:
            raise CopilotUnavailable("copilot gateway status schema unverified: enabled must be boolean")
        if enabled is False:
            raise CopilotUnavailable("copilot gateway disabled: status reports enabled=false")

    remaining = raw_status.get("remainingRequests")
    used = raw_status.get("usedRequests")
    if type(remaining) is not int or remaining < 0 or remaining > MAX_QUOTA_INT:
        raise CopilotUnavailable("gateway session request budget unavailable or unverified")
    if type(used) is not int or used < 0 or used > MAX_QUOTA_INT:
        raise CopilotUnavailable("gateway session request budget unavailable or unverified")
    if used + remaining > MAX_QUOTA_INT:
        raise CopilotUnavailable("gateway session request budget unavailable or unverified")
    if require_budget and remaining < 1:
        raise CopilotUnavailable("gateway session request budget exhausted (remainingRequests == 0)")

    environment = raw_status.get("environment")
    session_id = raw_status.get("session_id")
    generation = raw_status.get("generation")
    registration_id = raw_status.get("registration_id")
    if (
        environment not in ("dev", "prod")
        or type(session_id) is not int
        or session_id <= 0
        or session_id > MAX_SCOPE_INT
        or type(generation) is not int
        or generation <= 0
        or generation > MAX_SCOPE_INT
        or not isinstance(registration_id, str)
        or not UUID_RE.fullmatch(registration_id)
    ):
        raise CopilotUnavailable(
            "upstream identity unavailable: gateway session scope unavailable (status schema unverified)"
        )

    if "ceiling" in raw_status and raw_status["ceiling"] is not None:
        ceiling = raw_status["ceiling"]
        if type(ceiling) is not int or ceiling < 0 or ceiling > MAX_QUOTA_INT:
            raise CopilotUnavailable("copilot gateway status schema unverified: invalid ceiling")
    if "models" in raw_status:
        models = raw_status["models"]
        valid_models = (
            (isinstance(models, dict) and all(isinstance(k, str) for k in models))
            or (isinstance(models, list) and all(isinstance(m, str) for m in models))
        )
        if not valid_models:
            raise CopilotUnavailable("copilot gateway status schema unverified: invalid models field")

    premium_state: str | None = None
    if "premium" in raw_status and raw_status["premium"] is not None:
        premium = raw_status["premium"]
        if not isinstance(premium, dict):
            raise CopilotUnavailable("copilot gateway status schema unverified: invalid premium object")
        if "state" in premium:
            p_state = premium["state"]
            if not isinstance(p_state, str) or p_state not in PREMIUM_STATES:
                raise CopilotUnavailable("copilot gateway status schema unverified: unrecognised premium state")
            if require_budget and p_state == "exhausted":
                raise CopilotUnavailable("gateway session request budget exhausted (premium state exhausted)")
            premium_state = p_state
        if "remaining" in premium and premium["remaining"] is not None:
            p_rem = premium["remaining"]
            if type(p_rem) is not int or p_rem < 0 or p_rem > MAX_QUOTA_INT:
                raise CopilotUnavailable("copilot gateway status schema unverified: invalid premium remaining")
        for ts_key in ("checkedAt", "periodEnd"):
            if ts_key in premium and premium[ts_key] is not None:
                ts_val = premium[ts_key]
                if type(ts_val) is not int or ts_val < 0 or ts_val > MAX_TIMESTAMP_INT:
                    raise CopilotUnavailable(f"copilot gateway status schema unverified: invalid premium {ts_key}")
        if "premiumSeat" in premium and type(premium["premiumSeat"]) is not bool:
            raise CopilotUnavailable("copilot gateway status schema unverified: invalid premiumSeat")

    return {
        "environment": environment,
        "session_id": session_id,
        "generation": generation,
        "registration_id": registration_id,
        "remainingRequests": remaining,
        "usedRequests": used,
        "premium_state": premium_state,
    }


def gateway_status(raw_status: object) -> dict:
    """Project a gateway /v1/status reply onto the scope and budget the identity
    check compares; refuse one that cannot carry a run.

    One function for the live run and for producer-fixture qualification, so a
    qualified producer status is projected exactly as a live one is (#2036).
    """
    validated = validate_status_reply(raw_status, require_budget=True)
    return {
        key: validated[key]
        for key in (
            "environment", "session_id", "generation", "registration_id", "remainingRequests", "usedRequests",
        )
    }


def check_status(parent: dict[str, str], *, binary: str | None = None) -> dict[str, object]:
    """Check Copilot gateway reachability, strict /v1/status schema, quota, managed hooks, and Claude CLI (#2065)."""
    gateway_environment(parent, Path("/unused"), "unused")
    refuse_managed_hooks()
    executable = binary or shutil.which("claude", path=parent.get("PATH", os.defpath))
    if not executable:
        raise CopilotUnavailable("Claude CLI unavailable")
    raw = gateway_json(parent, "/v1/status")
    detail = validate_status_reply(raw, require_budget=True)
    used = detail["usedRequests"]
    remaining = detail["remainingRequests"]
    if type(used) is not int or type(remaining) is not int:
        raise CopilotUnavailable("gateway session request budget unavailable or unverified")
    return {
        "schema": "copilot-status/1",
        "ready": True,
        "environment": detail["environment"],
        "session_id": detail["session_id"],
        "generation": detail["generation"],
        "registration_id": detail["registration_id"],
        "used_requests": used,
        "remaining_requests": remaining,
        "limit_requests": used + remaining,
        "premium_state": detail["premium_state"],
        "cli_available": True,
    }


def run_with_evidence(root: Path, prompt: str, model: str, parent: dict[str, str], **kwargs) -> dict:
    """Own-session gateway log transport; never a transcript fallback."""
    status = gateway_status(gateway_json(parent, "/v1/status"))
    result = launch(root, prompt, model, parent, **kwargs)
    try:
        sealed = gateway_json(parent, "/v1/receipts/" + result["run_id"] + "/seal", seal=True)
        packet = gateway_json(parent, "/v1/receipts/" + result["run_id"])
        if not same_json(packet, sealed):
            raise CopilotUnavailable("gateway run changed after its seal")
        identity = gateway_identity(packet, result["run_id"], model, status)
    except CopilotUnavailable:
        raise CopilotUnavailable("upstream identity unavailable; no receipt claimed") from None
    result.update({"gateway_evidence": packet, "gateway_status_before": status, "identity": identity})
    return result


def _git_marker_on_path(path: Path) -> Path | None:
    if ".git" in path.parts:
        return Path(*path.parts[:path.parts.index(".git") + 1])
    for ancestor in (path, *path.parents):
        marker = ancestor / ".git"
        if marker.exists() or marker.is_symlink():
            return marker
    return None


def git_marker_above(path: Path) -> Path | None:
    """The `.git` marker that puts PATH (lexical or resolved) inside a git worktree or its
    .git, or None.

    That is the whole claim (#2038 review pass 2, narrowed): the exposure is a
    child discovering an enclosing WORKTREE - its CLAUDE.md, settings or project
    files - above its snapshot. Metadata-only Git directories (a bare
    repository, a --separate-git-dir) hold no worktree files and are NOT
    detected. A filesystem walk, not a `git rev-parse` probe, whose non-zero
    exit could not tell "not a repository" from "inside .git/objects".
    Deliberately conservative (review pass 3): ANY `.git` entry counts - a
    directory, a worktree file, or a plain file with unrelated text.
    """
    resolved = _resolve_physical_path(path)
    marker = _git_marker_on_path(resolved)
    if marker is not None:
        return marker
    lexical = Path(os.path.abspath(str(path)))
    return _git_marker_on_path(lexical)


def inside_git_checkout(path: Path) -> bool:
    return git_marker_above(path) is not None


def _resolve_physical_path(raw: str | Path) -> Path:
    try:
        return Path(raw).resolve(strict=False)
    except (RuntimeError, OSError):
        raise CopilotUnavailable("temporary directory path could not be resolved") from None


def _check_temp_candidate(raw: str | Path) -> Path:
    physical = _resolve_physical_path(raw)
    marker = _git_marker_on_path(physical)
    if marker is not None:
        raise CopilotUnavailable(
            f"temporary directory is inside a git worktree or its .git (a .git entry at {marker}); "
            "set TMPDIR outside it"
        )
    # Independently check the normalized lexical path for every candidate, even
    # when `..` appears, so a checkout-local `alias/../scratch` traversing via a
    # checkout cannot escape lexical containment.
    lexical = Path(os.path.abspath(str(raw)))
    lex_marker = _git_marker_on_path(lexical)
    if lex_marker is not None:
        raise CopilotUnavailable(
            f"temporary directory is inside a git worktree or its .git (a .git entry at {lex_marker}); "
            "set TMPDIR outside it"
        )
    if not physical.is_dir():
        raise CopilotUnavailable("temporary directory unavailable")
    return physical


def _select_private_temp_base() -> Path:
    """Select the temporary base directory without writing probe files into unchecked paths."""
    raw: str | None = None
    if tempfile.tempdir is not None:
        raw = os.fsdecode(tempfile.tempdir)
    else:
        for env_name in ("TMPDIR", "TEMP", "TMP"):
            candidate = os.environ.get(env_name)
            if candidate:
                raw = candidate
                break
    if raw is not None:
        return _check_temp_candidate(raw)
    # Inspect platform fallback temp directories WITHOUT calling tempfile.gettempdir()
    # (which writes probe files before returning).
    fallbacks = (
        Path(os.sep, "tmp"),
        Path(os.sep, "var", "tmp"),
        Path(os.sep, "usr", "tmp"),
    )
    for fb in fallbacks:
        try:
            physical = _resolve_physical_path(fb)
        except CopilotUnavailable:
            continue
        marker = _git_marker_on_path(physical)
        if marker is not None:
            raise CopilotUnavailable(
                f"temporary directory is inside a git worktree or its .git (a .git entry at {marker}); "
                "set TMPDIR outside it"
            )
        if physical.is_dir() and os.access(physical, os.W_OK | os.X_OK):
            return physical
    raise CopilotUnavailable("temporary directory unavailable")


@contextlib.contextmanager
def private_temporary(prefix: str):
    """A fresh 0700 directory OUTSIDE every git checkout (#2036 review, B108, #2065).

    Inspects raw candidate environment paths (TMPDIR/TEMP/TMP or tempfile.tempdir)
    both lexically and physically BEFORE probing or writing anything, so a TMPDIR
    inside a git worktree or its .git is refused with zero transient writes.
    """
    base = _select_private_temp_base()
    directory = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    try:
        yield directory
    finally:
        remove_snapshot(directory)
        shutil.rmtree(directory, ignore_errors=True)


def git(root: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=False,
    )
    if result.returncode:
        raise CopilotUnavailable("cannot read committed source tree")
    return result.stdout


def source_identity(root: Path) -> dict[str, str]:
    if git(root, "status", "--porcelain", "--untracked-files=no").strip():
        raise CopilotUnavailable("commit tracked changes before running the child")
    identity = {
        "head": git(root, "rev-parse", "HEAD").decode().strip(),
        "tree": git(root, "rev-parse", "HEAD^{tree}").decode().strip(),
    }
    algorithm = git(root, "rev-parse", "--show-object-format").decode().strip()
    for mode, oid, path in tree_entries(root):
        source = root / path
        if source.is_symlink() or not source.is_file():
            raise CopilotUnavailable("source contains a symlink, missing file or submodule")
        content = source.read_bytes()
        actual = hashlib.new(algorithm, b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        actual_mode = "100755" if source.stat().st_mode & 0o111 else "100644"
        if (actual_mode, actual) != (mode, oid):
            raise CopilotUnavailable("commit tracked changes before running the child")
    return identity


def tree_entries(root: Path) -> list[tuple[str, str, Path]]:
    entries = []
    for entry in filter(None, git(root, "ls-tree", "-rz", "HEAD").split(b"\0")):
        info, name = entry.split(b"\t", 1)
        mode, kind, oid = info.decode().split()
        path = Path(os.fsdecode(name))
        if mode not in ("100644", "100755") or kind != "blob":
            raise CopilotUnavailable("source tree contains a symlink or submodule")
        if path.is_absolute() or ".." in path.parts:
            raise CopilotUnavailable("unsupported source path")
        entries.append((mode, oid, path))
    return entries


def snapshot(root: Path, target: Path) -> dict[str, str]:
    """Materialize committed regular files only, refusing links and submodules."""
    before = source_identity(root)
    entries = tree_entries(root)
    objects = subprocess.run(
        ["git", "-C", str(root), "cat-file", "--batch"],
        input="".join(f"{oid}\n" for _, oid, _ in entries).encode(),
        capture_output=True, check=False,
    )
    if objects.returncode:
        raise CopilotUnavailable("cannot materialize source blobs")
    source = io.BytesIO(objects.stdout)
    target.mkdir(mode=0o700)
    for _, oid, path in entries:
        header = source.readline().decode().strip().split()
        if len(header) != 3 or header[:2] != [oid, "blob"] or not header[2].isdigit():
            raise CopilotUnavailable("unreadable source blob")
        content = source.read(int(header[2]))
        if len(content) != int(header[2]) or source.read(1) != b"\n":
            raise CopilotUnavailable("truncated source blob")
        dest = target / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as output:
            output.write(content)
        dest.chmod(0o444)
    for path in sorted(target.rglob("*"), reverse=True):
        if path.is_dir():
            path.chmod(0o555)
    target.chmod(0o555)
    if source_identity(root) != before:
        raise CopilotUnavailable("source identity changed during snapshot")
    return before


def snapshot_digest(root: Path) -> str:
    """Hash every relative path and byte; refuse links or writable members."""
    digest = hashlib.sha256()
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        if info.st_mode & 0o222 or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise CopilotUnavailable("snapshot is writable or contains unsupported members")
        name = path.relative_to(root).as_posix().encode()
        digest.update(len(name).to_bytes(8, "big") + name)
        digest.update(b"d" if path.is_dir() else b"f")
        if path.is_file():
            content = path.read_bytes()
            digest.update(len(content).to_bytes(8, "big") + content)
    return digest.hexdigest()


def child_argv(binary: str, model: str, session_id: str) -> list[str]:
    if not model.strip() or model.startswith("-") or any(c.isspace() for c in model):
        raise CopilotUnavailable("requested model must be one nonempty identifier")
    return [
        binary, "--print", "--verbose", "--output-format", "stream-json",
        "--model", model, "--session-id", session_id,
        "--no-session-persistence", "--disable-slash-commands",
        "--setting-sources", "", "--settings", json.dumps({"disableAllHooks": True}),
        "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}}),
        "--tools", "Read,Grep,Glob", "--allowedTools", "Read", "Grep", "Glob",
        "--disallowedTools", "Edit", "MultiEdit", "Write", "NotebookEdit", "Bash", "WebFetch", "WebSearch",
        "Task",
    ]


def exec_argv(binary: str, model: str, session_id: str) -> list[str]:
    """One-shot exec argv: acts in cwd with JSONL stream, web tools and ambient hooks/MCP disabled (#2065)."""
    if not model.strip() or model.startswith("-") or any(c.isspace() for c in model):
        raise CopilotUnavailable("requested model must be one nonempty identifier")
    return [
        binary, "--print", "--verbose", "--output-format", "stream-json",
        "--model", model, "--session-id", session_id,
        "--no-session-persistence", "--disable-slash-commands",
        "--setting-sources", "", "--settings", json.dumps({"disableAllHooks": True}),
        "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}}),
        "--disallowedTools", *EXEC_DISALLOWED_TOOLS,
    ]


def remove_snapshot(root: Path) -> None:
    """Restore only launcher-owned directories so temporary cleanup can remove them."""
    if root.exists():
        root.chmod(0o700)
        for path in root.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)


def _validate_assistant_part(part: dict, *, read_only: bool, tools: list[str] | None = None) -> None:
    part_type = part.get("type")
    if not isinstance(part_type, str):
        raise CopilotUnavailable("child emitted malformed assistant content")
    if part_type in PROHIBITED_WEB_BLOCK_TYPES:
        if read_only:
            raise CopilotUnavailable("child attempted a tool outside the read-only set")
        raise CopilotUnavailable("child attempted a disallowed web tool")
    if part_type not in ASSISTANT_BLOCK_TYPES:
        raise CopilotUnavailable("child emitted unrecognised assistant content block")
    if part_type == "text":
        if not isinstance(part.get("text"), str):
            raise CopilotUnavailable("child emitted malformed assistant content")
    elif part_type == "thinking":
        if not isinstance(part.get("thinking"), str):
            raise CopilotUnavailable("child emitted malformed assistant content")
    elif part_type == "redacted_thinking":
        if not isinstance(part.get("data"), str):
            raise CopilotUnavailable("child emitted malformed assistant content")
    elif part_type == "tool_use":
        name = part.get("name")
        if not isinstance(name, str) or not name.strip():
            raise CopilotUnavailable("child emitted malformed tool_use")
        if "id" in part and (not isinstance(part["id"], str) or not part["id"].strip()):
            raise CopilotUnavailable("child emitted malformed tool_use")
        if "input" in part and not isinstance(part["input"], dict):
            raise CopilotUnavailable("child emitted malformed tool_use")
        if read_only:
            if name not in ("Read", "Grep", "Glob"):
                raise CopilotUnavailable("child attempted a tool outside the read-only set")
        else:
            if name in EXEC_DISALLOWED_TOOLS:
                raise CopilotUnavailable("child attempted a disallowed web tool")
            if tools is not None:
                tools.append(name)


def _validate_cache_control(value: object) -> None:
    if not isinstance(value, dict):
        raise CopilotUnavailable("child emitted malformed tool_result")
    keys = set(value)
    if not keys.issubset({"type", "ttl"}) or value.get("type") != "ephemeral":
        raise CopilotUnavailable("child emitted malformed tool_result")
    if "ttl" in value and (not isinstance(value["ttl"], str) or not value["ttl"].strip()):
        raise CopilotUnavailable("child emitted malformed tool_result")


def _validate_citations(value: object) -> None:
    if not isinstance(value, dict) or set(value) != {"enabled"} or type(value.get("enabled")) is not bool:
        raise CopilotUnavailable("child emitted malformed tool_result")


def _validate_media_block(
    item: dict,
    *,
    read_only: bool,
    allow_document: bool = True,
) -> None:
    """Strictly validate a text/image/document content block (including closed allowed keys)."""
    item_type = item.get("type")
    if not isinstance(item_type, str):
        raise CopilotUnavailable("child emitted malformed tool_result")
    if item_type in PROHIBITED_WEB_BLOCK_TYPES:
        if read_only:
            raise CopilotUnavailable("child attempted a tool outside the read-only set")
        raise CopilotUnavailable("child attempted a disallowed web tool")
    allowed_types = TOOL_RESULT_CONTENT_TYPES if allow_document else ("text", "image")
    if item_type not in allowed_types:
        raise CopilotUnavailable("child emitted unrecognised tool_result content block")
    keys = set(item)
    if item_type == "text":
        if not keys.issubset({"type", "text", "cache_control"}) or not isinstance(item.get("text"), str):
            raise CopilotUnavailable("child emitted malformed tool_result")
        if "cache_control" in item:
            _validate_cache_control(item["cache_control"])
        return
    if item_type == "image":
        if not keys.issubset({"type", "source", "cache_control"}) or "source" not in item:
            raise CopilotUnavailable("child emitted malformed tool_result")
        if "cache_control" in item:
            _validate_cache_control(item["cache_control"])
        _validate_media_source("image", item.get("source"), read_only=read_only, allow_nested_content=False)
        return
    # item_type == "document"
    if not keys.issubset({"type", "source", "title", "context", "citations", "cache_control"}) or "source" not in item:
        raise CopilotUnavailable("child emitted malformed tool_result")
    if "title" in item and not isinstance(item["title"], str):
        raise CopilotUnavailable("child emitted malformed tool_result")
    if "context" in item and not isinstance(item["context"], str):
        raise CopilotUnavailable("child emitted malformed tool_result")
    if "citations" in item:
        _validate_citations(item["citations"])
    if "cache_control" in item:
        _validate_cache_control(item["cache_control"])
    _validate_media_source("document", item.get("source"), read_only=read_only, allow_nested_content=True)


def _validate_media_source(
    item_type: str,
    source: object,
    *,
    read_only: bool,
    allow_nested_content: bool = True,
) -> None:
    """Strictly validate image/document source payload variants inside tool_result.content."""
    if not isinstance(source, dict):
        raise CopilotUnavailable("child emitted malformed tool_result")
    src_type = source.get("type")
    if not isinstance(src_type, str):
        raise CopilotUnavailable("child emitted malformed tool_result")
    if item_type == "image":
        if src_type == "base64":
            if (
                set(source) != {"type", "media_type", "data"}
                or not isinstance(source.get("media_type"), str)
                or not source["media_type"].strip()
                or not isinstance(source.get("data"), str)
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        if src_type == "url":
            if (
                set(source) != {"type", "url"}
                or not isinstance(source.get("url"), str)
                or not source["url"].strip()
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        if src_type == "file":
            if (
                set(source) != {"type", "file_id"}
                or not isinstance(source.get("file_id"), str)
                or not source["file_id"].strip()
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        raise CopilotUnavailable("child emitted malformed tool_result")

    if item_type == "document":
        if src_type in ("base64", "text"):
            if (
                set(source) != {"type", "media_type", "data"}
                or not isinstance(source.get("media_type"), str)
                or not source["media_type"].strip()
                or not isinstance(source.get("data"), str)
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        if src_type == "url":
            if (
                set(source) != {"type", "url"}
                or not isinstance(source.get("url"), str)
                or not source["url"].strip()
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        if src_type == "file":
            if (
                set(source) != {"type", "file_id"}
                or not isinstance(source.get("file_id"), str)
                or not source["file_id"].strip()
            ):
                raise CopilotUnavailable("child emitted malformed tool_result")
            return
        if src_type == "content" and allow_nested_content:
            if set(source) != {"type", "content"}:
                raise CopilotUnavailable("child emitted malformed tool_result")
            nested = source.get("content")
            if isinstance(nested, str):
                return
            if not isinstance(nested, list):
                raise CopilotUnavailable("child emitted malformed tool_result")
            for sub in nested:
                if not isinstance(sub, dict):
                    raise CopilotUnavailable("child emitted malformed tool_result")
                _validate_media_block(sub, read_only=read_only, allow_document=False)
            return
        raise CopilotUnavailable("child emitted malformed tool_result")

    raise CopilotUnavailable("child emitted malformed tool_result")


def _validate_user_part(part: dict, *, read_only: bool) -> None:
    part_type = part.get("type")
    if not isinstance(part_type, str):
        raise CopilotUnavailable("child emitted malformed user content")
    if part_type in PROHIBITED_WEB_BLOCK_TYPES:
        if read_only:
            raise CopilotUnavailable("child attempted a tool outside the read-only set")
        raise CopilotUnavailable("child attempted a disallowed web tool")
    if part_type not in USER_BLOCK_TYPES:
        raise CopilotUnavailable("child emitted unrecognised user content block")
    if part_type == "text":
        if not isinstance(part.get("text"), str):
            raise CopilotUnavailable("child emitted malformed user content")
    elif part_type == "tool_result":
        if not isinstance(part.get("tool_use_id"), str) or not part["tool_use_id"].strip():
            raise CopilotUnavailable("child emitted malformed tool_result")
        if "is_error" in part and type(part["is_error"]) is not bool:
            raise CopilotUnavailable("child emitted malformed tool_result")
        if "content" in part:
            content_val = part["content"]
            if isinstance(content_val, list):
                for item in content_val:
                    if not isinstance(item, dict):
                        raise CopilotUnavailable("child emitted malformed tool_result")
                    _validate_media_block(item, read_only=read_only, allow_document=True)
            elif not isinstance(content_val, str):
                raise CopilotUnavailable("child emitted malformed tool_result")


def parse_child_stream(content: str, session_id: str) -> tuple[str, list[dict]]:
    records = []
    answer = None
    for line in content.splitlines():
        try:
            record = strict_json_loads(line, context="child stream")
        except CopilotUnavailable:
            raise CopilotUnavailable("child emitted an unreadable stream") from None
        if not isinstance(record, dict) or record.get("session_id") != session_id:
            raise CopilotUnavailable("child stream session identity is missing or mismatched")
        ev_type = record.get("type")
        if not isinstance(ev_type, str) or ev_type not in STREAM_EVENT_TYPES:
            raise CopilotUnavailable("child emitted unrecognised stream event type")
        records.append(record)
        if ev_type == "assistant":
            message = record.get("message", {})
            parts = message.get("content") if isinstance(message, dict) else None
            if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
                raise CopilotUnavailable("child emitted malformed assistant content")
            for part in parts:
                _validate_assistant_part(part, read_only=True)
        elif ev_type == "user":
            message = record.get("message", {})
            parts = message.get("content") if isinstance(message, dict) else None
            if isinstance(parts, list):
                if not all(isinstance(part, dict) for part in parts):
                    raise CopilotUnavailable("child emitted malformed user content")
                for part in parts:
                    _validate_user_part(part, read_only=True)
            elif not isinstance(parts, str):
                raise CopilotUnavailable("child emitted malformed user content")
        elif ev_type == "result":
            if answer is not None or record.get("is_error") is not False or record.get("subtype") != "success":
                raise CopilotUnavailable("child did not finish successfully exactly once")
            answer = record.get("result")
            if not isinstance(answer, str) or not answer.strip():
                raise CopilotUnavailable("child returned no answer")
    if answer is None or not records or records[-1].get("type") != "result":
        raise CopilotUnavailable("child stream has no terminal success")
    return answer, records


def parse_exec_stream(content: str, session_id: str) -> tuple[str, list[dict], list[str]]:
    """Parse one-shot exec stream-json strictly with closed event/block allowlists (#2065)."""
    records: list[dict] = []
    tools: list[str] = []
    answer: str | None = None
    for line in content.splitlines():
        try:
            record = strict_json_loads(line, context="child stream")
        except CopilotUnavailable:
            raise CopilotUnavailable("child emitted an unreadable stream") from None
        if not isinstance(record, dict) or record.get("session_id") != session_id:
            raise CopilotUnavailable("child stream session identity is missing or mismatched")
        ev_type = record.get("type")
        if not isinstance(ev_type, str) or ev_type not in STREAM_EVENT_TYPES:
            raise CopilotUnavailable("child emitted unrecognised stream event type")
        records.append(record)
        if ev_type == "assistant":
            message = record.get("message", {})
            parts = message.get("content") if isinstance(message, dict) else None
            if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
                raise CopilotUnavailable("child emitted malformed assistant content")
            for part in parts:
                _validate_assistant_part(part, read_only=False, tools=tools)
        elif ev_type == "user":
            message = record.get("message", {})
            parts = message.get("content") if isinstance(message, dict) else None
            if isinstance(parts, list):
                if not all(isinstance(part, dict) for part in parts):
                    raise CopilotUnavailable("child emitted malformed user content")
                for part in parts:
                    _validate_user_part(part, read_only=False)
            elif not isinstance(parts, str):
                raise CopilotUnavailable("child emitted malformed user content")
        elif ev_type == "result":
            if answer is not None or record.get("is_error") is not False or record.get("subtype") != "success":
                raise CopilotUnavailable("child did not finish successfully exactly once")
            res = record.get("result")
            if not isinstance(res, str) or not res.strip():
                raise CopilotUnavailable("child returned no answer")
            answer = res
    if answer is None or not records or records[-1].get("type") != "result":
        raise CopilotUnavailable("child stream has no terminal success")
    return answer, records, tools


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Terminate the child's entire process group independent of leader liveness."""
    pgid = proc.pid
    for sig, wait_budget in ((signal.SIGTERM, 1.0), (signal.SIGKILL, 2.0)):
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(pgid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            proc.wait(timeout=wait_budget)


def _run_child_process(
    argv: list[str],
    prompt: str,
    cwd: Path,
    environment: dict[str, str],
    *,
    timeout: float,
) -> tuple[int, str, str]:
    """Run a child with bounded non-blocking stdin/stdout/stderr and process-group cleanup."""
    bounded_timeout = validate_timeout(timeout)
    prompt_bytes = prompt.encode("utf-8")
    if len(prompt_bytes) > MAX_PROMPT_BYTES:
        raise CopilotUnavailable("prompt exceeds bounded stdin size budget")

    out_decoder = codecs.getincrementaldecoder("utf-8")("strict")
    err_decoder = codecs.getincrementaldecoder("utf-8")("replace")
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    stdout_total = 0
    stderr_total = 0
    stdin_offset = 0

    sel = selectors.DefaultSelector()
    proc: subprocess.Popen[bytes] | None = None
    try:
        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=environment,
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            raise CopilotUnavailable("child unavailable or exceeded its time budget") from None

        if proc.stdin is None or proc.stdout is None or proc.stderr is None:
            raise CopilotUnavailable("child stdio pipes unavailable")
        for stream, tag, ev in (
            (proc.stdin, "stdin", selectors.EVENT_WRITE),
            (proc.stdout, "stdout", selectors.EVENT_READ),
            (proc.stderr, "stderr", selectors.EVENT_READ),
        ):
            os.set_blocking(stream.fileno(), False)
            sel.register(stream, ev, data=tag)

        deadline = time.monotonic() + bounded_timeout
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CopilotUnavailable("child unavailable or exceeded its time budget")
            events = sel.select(timeout=min(remaining, 0.25))
            for key, _mask in events:
                tag = key.data
                stream = key.fileobj
                fd = stream.fileno()
                if tag == "stdin":
                    try:
                        written = os.write(fd, memoryview(prompt_bytes)[stdin_offset:stdin_offset + 65536])
                    except BlockingIOError:
                        continue
                    except OSError as exc:
                        if exc.errno in (errno.EPIPE, errno.ECONNRESET, errno.EINVAL, errno.EBADF):
                            sel.unregister(stream)
                            with contextlib.suppress(OSError):
                                stream.close()
                            continue
                        raise CopilotUnavailable("child stdin transport failed") from None
                    stdin_offset += written
                    if stdin_offset >= len(prompt_bytes):
                        sel.unregister(stream)
                        with contextlib.suppress(OSError):
                            stream.close()
                elif tag == "stdout":
                    try:
                        chunk = os.read(fd, 65536)
                    except BlockingIOError:
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        sel.unregister(stream)
                        with contextlib.suppress(OSError):
                            stream.close()
                    else:
                        stdout_total += len(chunk)
                        if stdout_total > MAX_STDOUT_BYTES:
                            raise CopilotUnavailable("child output exceeded size budget")
                        try:
                            stdout_parts.append(out_decoder.decode(chunk))
                        except UnicodeDecodeError:
                            raise CopilotUnavailable("child emitted non-UTF-8 output") from None
                elif tag == "stderr":
                    try:
                        chunk = os.read(fd, 65536)
                    except BlockingIOError:
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        sel.unregister(stream)
                        with contextlib.suppress(OSError):
                            stream.close()
                    else:
                        stderr_total += len(chunk)
                        if stderr_total > MAX_STDERR_BYTES:
                            raise CopilotUnavailable("child stderr exceeded size budget")
                        stderr_parts.append(err_decoder.decode(chunk))

        try:
            stdout_parts.append(out_decoder.decode(b"", final=True))
        except UnicodeDecodeError:
            raise CopilotUnavailable("child emitted non-UTF-8 output") from None
        stderr_parts.append(err_decoder.decode(b"", final=True))

        remaining = max(0.0, deadline - time.monotonic())
        try:
            returncode = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise CopilotUnavailable("child unavailable or exceeded its time budget") from None
        if returncode == 0 and stdin_offset < len(prompt_bytes):
            raise CopilotUnavailable("child exited before receiving full stdin prompt")
        return returncode, "".join(stdout_parts), "".join(stderr_parts)
    finally:
        for key in list(sel.get_map().values()):
            with contextlib.suppress(Exception):
                sel.unregister(key.fileobj)
        sel.close()
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(Exception):
                        stream.close()
            _terminate_process_group(proc)


def launch(
    root: Path, prompt: str, model: str, parent: dict[str, str], *, timeout: float = DEFAULT_TIMEOUT,
    binary: str | None = None,
) -> dict:
    """Run only the child; gateway identity must still be authenticated separately."""
    if not prompt.strip():
        raise CopilotUnavailable("question or review prompt is required")
    bounded_timeout = validate_timeout(timeout)
    refuse_managed_hooks()
    executable = binary or shutil.which("claude", path=parent.get("PATH", os.defpath))
    if not executable:
        raise CopilotUnavailable("Claude CLI unavailable")
    run_id = str(uuid.uuid4())
    # Run snapshots must live outside any enclosing checkout and never inherit
    # a caller's pre-existing config: private_temporary refuses otherwise.
    with private_temporary("cpp-copilot-") as owned:
        home = owned / "home"
        home.mkdir(mode=0o700)
        target = owned / "source"
        try:
            before = snapshot(root, target)
            content_before = snapshot_digest(target)
            environment = gateway_environment(parent, home, run_id)
            argv = child_argv(executable, model, run_id)
            returncode, stdout_text, stderr_text = _run_child_process(
                argv, prompt, target, environment, timeout=bounded_timeout,
            )
            # The child can read its own gateway key (/proc/self/environ), and a
            # prompt-injected patch could have it quoted back. Refuse on EITHER
            # stream before anything is parsed, retained or relayed (#2036 review).
            token = environment["ANTHROPIC_AUTH_TOKEN"]
            if token in stdout_text or token in stderr_text:
                raise CopilotUnavailable("child output carried the gateway credential; no evidence retained")
            if returncode:
                # Raw stderr can contain headers, prompts, paths or credentials.
                raise CopilotUnavailable("child failed; no review evidence emitted")
            answer, records = parse_child_stream(stdout_text, run_id)
            if snapshot_digest(target) != content_before or source_identity(root) != before:
                raise CopilotUnavailable("source or snapshot changed during child run")
            return {
                "version": 1, "run_id": run_id, "requested_model": model,
                "source": before, "snapshot_sha256": content_before,
                "answer": answer, "records": records,
            }
        finally:
            remove_snapshot(target)


def _exec_git_context(resolved_cwd: Path) -> dict[str, str] | None:
    """Capture resolved git worktree root and pre-exec HEAD when cwd is inside a git repo."""
    if shutil.which("git") is None:
        return None
    top = subprocess.run(
        ["git", "-C", str(resolved_cwd), "rev-parse", "--show-toplevel"],
        text=True, capture_output=True, check=False,
    )
    if top.returncode != 0 or not top.stdout.strip():
        return None
    head = subprocess.run(
        ["git", "-C", str(resolved_cwd), "rev-parse", "--verify", "HEAD^{commit}"],
        text=True, capture_output=True, check=False,
    )
    head_sha = head.stdout.strip()
    if head.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        return None
    return {
        "root": str(_resolve_physical_path(top.stdout.strip())),
        "head_before": head_sha,
    }


def _exec_git_tree_snapshot(root_str: str) -> str | None:
    """Capture exact post-exec worktree Git tree OID via a disposable GIT_INDEX_FILE."""
    if shutil.which("git") is None:
        return None
    with private_temporary("cpp-copilot-tree-") as td:
        env = {**os.environ, "GIT_INDEX_FILE": str(td / "index")}
        rt = subprocess.run(
            ["git", "-C", root_str, "read-tree", "HEAD"],
            env=env, text=True, capture_output=True, check=False,
        )
        if rt.returncode != 0:
            return None
        add = subprocess.run(
            ["git", "-C", root_str, "add", "-A"],
            env=env, text=True, capture_output=True, check=False,
        )
        if add.returncode != 0:
            return None
        wt = subprocess.run(
            ["git", "-C", root_str, "write-tree"],
            env=env, text=True, capture_output=True, check=False,
        )
        tree_sha = wt.stdout.strip()
        if wt.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", tree_sha):
            return None
        return tree_sha


def run_exec(
    cwd: Path,
    prompt: str,
    model: str,
    parent: dict[str, str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    binary: str | None = None,
) -> dict:
    """Run a one-shot Claude child in cwd through the env-scrubbed Copilot gateway (#2065)."""
    if not prompt.strip():
        raise CopilotUnavailable("exec prompt is required")
    if not cwd.is_dir():
        raise CopilotUnavailable("exec working directory unavailable")
    bounded_timeout = validate_timeout(timeout)
    refuse_managed_hooks()
    executable = binary or shutil.which("claude", path=parent.get("PATH", os.defpath))
    if not executable:
        raise CopilotUnavailable("Claude CLI unavailable")
    # Pre-flight status check before launching or spending a request.
    status = gateway_status(gateway_json(parent, "/v1/status"))
    run_id = str(uuid.uuid4())
    resolved_cwd = cwd.resolve()
    git_context = _exec_git_context(resolved_cwd)
    with private_temporary("cpp-copilot-exec-") as owned:
        home = owned / "home"
        home.mkdir(mode=0o700)
        environment = gateway_environment(parent, home, run_id)
        argv = exec_argv(executable, model, run_id)
        returncode, stdout_text, stderr_text = _run_child_process(
            argv, prompt, resolved_cwd, environment, timeout=bounded_timeout,
        )
        token = environment["ANTHROPIC_AUTH_TOKEN"]
        if token in stdout_text or token in stderr_text:
            raise CopilotUnavailable("child output carried the gateway credential; no exec output retained")
        if returncode:
            raise CopilotUnavailable("child failed; no exec output retained")
        answer, records, tools = parse_exec_stream(stdout_text, run_id)
    if git_context is not None:
        tree_after = _exec_git_tree_snapshot(git_context["root"])
        if tree_after is None:
            raise CopilotUnavailable("could not snapshot post-exec git tree; no exec evidence claimed")
        git_context["tree_after"] = tree_after
    try:
        sealed = gateway_json(parent, "/v1/receipts/" + run_id + "/seal", seal=True)
        packet = gateway_json(parent, "/v1/receipts/" + run_id)
        if not same_json(packet, sealed):
            raise CopilotUnavailable("gateway run changed after its seal")
        identity = gateway_identity(packet, run_id, model, status)
    except CopilotUnavailable:
        raise CopilotUnavailable("upstream identity unavailable; no exec evidence claimed") from None
    result_packet = {
        "schema": "copilot-exec/1",
        "version": 1,
        "verb": "exec",
        "run_id": run_id,
        "requested_model": model,
        "identity": identity,
        "cwd": str(resolved_cwd),
        "answer": answer,
        "tools": tools,
        "records": records,
        "gateway_status_before": status,
        "gateway_evidence": packet,
    }
    if git_context is not None:
        result_packet["source"] = git_context
    return result_packet
