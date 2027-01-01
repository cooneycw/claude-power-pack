"""Read-only Glimmer runner for ``/glimmer:ask`` and ``/glimmer:code_review`` (#2255).

Glimmer is a self-hosted model reached at a loopback address (normally the
local end of an SSH forward). This module starts Claude Code as a child against
that endpoint, with no write tools, in a read-only snapshot of committed HEAD,
and returns a ``glimmer-run/1`` packet only when it can show that nothing was
written and that the answer came from the model that was asked for.

It depends on ``lib/claude_run.py`` from the same bundle for the machinery that
is not Glimmer-specific (snapshot, fingerprints, safe temp directory, prompt
and patch construction, packet writer, findings check). Those names are listed
in ``IMPORTED_FROM_CLAUDE_RUN`` and pinned by ``tests/test_glimmer_run.py``.
Nothing Claude-specific is imported: the stream parser, the login check and
the child process runner here are this module's own.

The measurements behind the choices below are in
``docs/measurements/glimmer/2027-01-01-qualification.md``.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from lib.claude_run import (
    READ_ONLY_TOOLS,
    Plan,
    Refused,
    build_prompt,
    check_output,
    materialize_snapshot,
    parse_timeout,
    repo_root,
    scratch_parent,
    source_fingerprint,
    strict_json_loads,
    tree_fingerprint,
    validate_review_answer,
    write_packet,
)

# Every name taken from lib/claude_run.py. tests/test_glimmer_run.py checks that
# each still exists with the signature this module relies on.
IMPORTED_FROM_CLAUDE_RUN = (
    "READ_ONLY_TOOLS", "Plan", "Refused", "build_prompt", "check_output",
    "materialize_snapshot", "parse_timeout", "repo_root", "scratch_parent",
    "source_fingerprint", "strict_json_loads", "tree_fingerprint",
    "validate_review_answer", "write_packet",
)

SCHEMA = "glimmer-run/1"
COMMANDS = ("ask", "code-review")
BASE_URL_ENV = "GLIMMER_BASE_URL"
MODEL_ENV = "GLIMMER_MODEL"
DEFAULT_MODEL = "glimmer"
# Glimmer rejects "max" with HTTP 400, and the harness silently replaces an
# unknown value with "high", so the value is checked here or nowhere.
EFFORTS = ("low", "medium", "high", "xhigh")
# Without this the harness assumes 1,000,000 against a server limit of 262,144.
CONTEXT_TOKENS = "262144"
# The only Claude Code version with a captured run against Glimmer.
MIN_CLAUDE_VERSION = (2, 1, 358)
DEFAULT_TIMEOUT = 900
DEFAULT_PREFLIGHT_TIMEOUT = 5.0
MAX_PREFLIGHT_TIMEOUT = 60.0
MAX_MODELS_BODY = 2 * 1024 * 1024
MAX_STDOUT_BYTES = 64 * 1024 * 1024
MAX_STDERR_BYTES = 2 * 1024 * 1024
NETWORK_LABEL = "local endpoint, unattested"
ENDPOINT_LABEL = "GLIMMER_BASE_URL (value withheld)"
PROVENANCE = (
    "The served model id is self-reported by an endpoint the operator controls. "
    "A loopback address can be the local end of a forward to any machine, so "
    "loopback does not prove where the model runs. Nothing here is attested."
)
READ_ONLY_STATEMENT = (
    "Two layers, neither of them a sandbox: (1) the child is started with only "
    "Read, Grep and Glob available and every write, shell, web and subagent tool "
    "removed; (2) committed HEAD is materialised read-only outside the checkout, "
    "and the checkout and that snapshot are fingerprinted before and after. "
    "A write outside the checkout and the snapshot, by a tool the argv did not "
    "remove, would not be seen by the fingerprints."
)
DENIED_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit", "Bash", "WebFetch", "WebSearch", "Task")
ASSISTANT_BLOCKS = frozenset({"thinking", "redacted_thinking", "text", "tool_use"})
_MODEL_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def refusal(name: str, detail: str) -> Refused:
    """A named refusal: the name is stable, the detail is for the reader."""
    error = Refused(f"{name}: {detail}")
    error.refusal = name  # type: ignore[attr-defined]
    return error


def _short(value: object, limit: int = 300) -> str:
    """One printable line from untrusted text (a server message, a stream field)."""
    text = value if isinstance(value, str) else repr(value)
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return cleaned[:limit]


@dataclass(frozen=True)
class GlimmerPlan:
    command: str
    root: Path
    prompt_text: str
    base: str | None = None
    claude: str | None = None
    model: str | None = None
    effort: str | None = None
    timeout: int = DEFAULT_TIMEOUT
    preflight_timeout: float = DEFAULT_PREFLIGHT_TIMEOUT
    # A command-line flag only. There is deliberately no environment variable
    # for it: with a placeholder credential, a wrong URL sends the prompt and
    # the source to whoever answers.
    allow_non_loopback: bool = False


@dataclass(frozen=True)
class Endpoint:
    scheme: str
    host: str
    port: int
    loopback: bool

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host}:{self.port}"


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def resolve_endpoint(parent_env: dict[str, str], *, allow_non_loopback: bool) -> Endpoint:
    """Read GLIMMER_BASE_URL. The value never appears in a message or a packet."""
    raw = parent_env.get(BASE_URL_ENV, "")
    if not raw:
        raise refusal("endpoint-unset", f"{BASE_URL_ENV} is not set")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise refusal("endpoint-invalid", f"{BASE_URL_ENV} is not a usable URL") from None
    host = parts.hostname or ""
    if (
        parts.scheme not in ("http", "https") or not host or parts.username or parts.password
        or parts.query or parts.fragment or parts.path not in ("", "/")
    ):
        raise refusal(
            "endpoint-invalid",
            f"{BASE_URL_ENV} must be http(s)://host[:port] with no path, query or credentials",
        )
    loopback = is_loopback_host(host)
    if not loopback and not allow_non_loopback:
        raise refusal(
            "endpoint-not-loopback",
            f"{BASE_URL_ENV} does not name a loopback address; the prompt and the source "
            "would leave this machine. Pass --allow-non-loopback to send them anyway",
        )
    return Endpoint(parts.scheme, host, port or (443 if parts.scheme == "https" else 80), loopback)


def resolve_model(parent_env: dict[str, str], requested: str | None) -> str:
    model = requested or parent_env.get(MODEL_ENV) or DEFAULT_MODEL
    if not _MODEL_RE.match(model):
        raise refusal("model-invalid", "the model id must be one plain identifier")
    return model


def resolve_effort(requested: str | None) -> str | None:
    if requested is None:
        return None
    if requested not in EFFORTS:
        raise refusal("effort-invalid", f"effort must be one of {', '.join(EFFORTS)}")
    return requested


def parse_preflight_timeout(raw: object) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise refusal("timeout-invalid", "the preflight timeout must be a number of seconds")
    try:
        value = float(raw)
    except ValueError:
        raise refusal("timeout-invalid", "the preflight timeout must be a number of seconds") from None
    if not (0 < value <= MAX_PREFLIGHT_TIMEOUT):
        raise refusal("timeout-invalid", f"the preflight timeout must be above 0 and at most {MAX_PREFLIGHT_TIMEOUT:g}")
    return value


def preflight(endpoint: Endpoint, model: str, timeout: float) -> list[str]:
    """``GET /v1/models`` under one deadline. Returns the served ids.

    Three distinct refusals. ``unreachable``: no connection, or no answer in
    time. ``not-ready``: the endpoint answered, but not with a usable model
    list (HTTP 503 or any other non-200, an unreadable body, an empty list).
    That a not-ready endpoint is a model still loading is an inference; only
    the definition was tested, against a stub. ``model-not-served``: a list
    that does not contain the id.
    """
    deadline = time.monotonic() + timeout

    def remaining() -> float:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    connection_type = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(endpoint.host, endpoint.port, timeout=timeout)
    try:
        try:
            connection.timeout = remaining()
            connection.request("GET", "/v1/models", headers={"accept": "application/json"})
            if connection.sock is not None:
                connection.sock.settimeout(remaining())
            reply = connection.getresponse()
            status = reply.status
            body = b""
            while len(body) <= MAX_MODELS_BODY:
                if connection.sock is not None:
                    connection.sock.settimeout(remaining())
                chunk = reply.read(65536)
                if not chunk:
                    break
                body += chunk
        except (OSError, http.client.HTTPException, TimeoutError):
            raise refusal(
                "unreachable",
                f"no answer from the Glimmer endpoint within {timeout:g}s; is the forward open?",
            ) from None
    finally:
        connection.close()
    if status != 200:
        raise refusal("not-ready", f"the Glimmer endpoint answered HTTP {status} to /v1/models")
    if len(body) > MAX_MODELS_BODY:
        raise refusal("not-ready", "the Glimmer endpoint's model list is too large to read")
    try:
        listing = strict_json_loads(body.decode("utf-8"))
        data = listing["data"]
        served = [entry["id"] for entry in data]
    except (ValueError, KeyError, TypeError):
        raise refusal("not-ready", "the Glimmer endpoint answered /v1/models without a readable model list") from None
    if not served or not all(isinstance(item, str) for item in served):
        raise refusal("not-ready", "the Glimmer endpoint's model list is empty")
    if model not in served:
        shown = ", ".join(_short(item, 64) for item in served[:8])
        raise refusal("model-not-served", f"the endpoint does not list {model!r}; it lists: {shown}")
    return served


def resolve_claude(requested: str | None, parent_env: dict[str, str]) -> str:
    found = shutil.which(requested or "claude", path=parent_env.get("PATH", os.defpath))
    if found is None:
        raise refusal("claude-absent", "Claude Code was not found on PATH")
    return found


def check_version(claude: str, env: dict[str, str], cwd: Path) -> str:
    try:
        proc = subprocess.run(  # noqa: S603 - argv list, resolved binary, no shell
            [claude, "--version"], cwd=cwd, env=env, capture_output=True, text=True, timeout=30, check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise refusal("claude-absent", "Claude Code did not report a version") from None
    match = _VERSION_RE.search(proc.stdout or "")
    if proc.returncode != 0 or match is None:
        raise refusal("claude-absent", "Claude Code did not report a version")
    version = tuple(int(part) for part in match.groups())
    text = ".".join(str(part) for part in version)
    if version < MIN_CLAUDE_VERSION:
        floor = ".".join(str(part) for part in MIN_CLAUDE_VERSION)
        raise refusal(
            "claude-too-old",
            f"Claude Code {text} is older than {floor}, the oldest version qualified against Glimmer",
        )
    return text


def child_environment(
    parent_env: dict[str, str], home: Path, endpoint: Endpoint, token: str, model: str, effort: str | None,
) -> dict[str, str]:
    """Built from empty. Only PATH comes from the caller; nothing else is inherited."""
    env = {
        "PATH": parent_env.get("PATH", os.defpath),
        "HOME": str(home),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "LANG": "C.UTF-8",
        "TERM": "dumb",
        "ANTHROPIC_BASE_URL": endpoint.base_url,
        "ANTHROPIC_AUTH_TOKEN": token,
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
        "CLAUDE_CODE_SUBAGENT_MODEL": model,
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": CONTEXT_TOKENS,
        "CLAUDE_CODE_MAX_RETRIES": "0",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
    }
    if effort is not None:
        env["CLAUDE_CODE_EFFORT_LEVEL"] = effort
    return env


def read_only_argv(claude: str, model: str, session_id: str) -> list[str]:
    """The argv qualified in #2254 (the shape lib/copilot.py child_argv builds)."""
    return [
        claude, "--print", "--verbose", "--output-format", "stream-json",
        "--model", model, "--session-id", session_id,
        "--no-session-persistence", "--disable-slash-commands",
        "--setting-sources", "", "--settings", json.dumps({"disableAllHooks": True}),
        "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}}),
        "--tools", ",".join(sorted(READ_ONLY_TOOLS)), "--allowedTools", *sorted(READ_ONLY_TOOLS),
        "--disallowedTools", *DENIED_TOOLS,
    ]


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def run_child(
    argv: list[str], *, cwd: Path, env: dict[str, str], stdin_bytes: bytes, timeout: float,
) -> tuple[int, bytes, bytes]:
    """Run the child in its own process group with a deadline and output caps."""
    try:
        proc = subprocess.Popen(  # noqa: S603 - argv list, resolved binary, no shell
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError:
        raise refusal("claude-absent", "Claude Code could not be started") from None
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None  # noqa: S101
    deadline = time.monotonic() + timeout
    chunks: dict[str, list[bytes]] = {"stdout": [], "stderr": []}
    sizes = {"stdout": 0, "stderr": 0}
    caps = {"stdout": MAX_STDOUT_BYTES, "stderr": MAX_STDERR_BYTES}
    offset = 0
    selector = selectors.DefaultSelector()
    try:
        for stream, tag, events in (
            (proc.stdout, "stdout", selectors.EVENT_READ),
            (proc.stderr, "stderr", selectors.EVENT_READ),
            (proc.stdin, "stdin", selectors.EVENT_WRITE),
        ):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, events, tag)
        if not stdin_bytes:
            selector.unregister(proc.stdin)
            proc.stdin.close()
        while selector.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                raise refusal("timeout", f"the child did not finish within {timeout:g}s")
            for key, _events in selector.select(timeout=min(left, 1.0)):
                tag = key.data
                if tag == "stdin":
                    try:
                        offset += os.write(key.fd, stdin_bytes[offset:offset + 65536])
                    except (BrokenPipeError, BlockingIOError):
                        if proc.poll() is not None:
                            offset = len(stdin_bytes) + 1  # the child is gone; stop writing
                    if offset >= len(stdin_bytes):
                        selector.unregister(key.fileobj)
                        proc.stdin.close()
                    continue
                try:
                    data = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                sizes[tag] += len(data)
                if sizes[tag] > caps[tag]:
                    raise refusal("output-too-large", f"the child wrote more than {caps[tag]} bytes to {tag}")
                chunks[tag].append(data)
        left = deadline - time.monotonic()
        try:
            returncode = proc.wait(timeout=max(left, 0.1))
        except subprocess.TimeoutExpired:
            raise refusal("timeout", f"the child did not finish within {timeout:g}s") from None
        if offset == len(stdin_bytes) + 1:
            raise refusal("child-exited-early", "the child exited before reading the whole prompt")
        return returncode, b"".join(chunks["stdout"]), b"".join(chunks["stderr"])
    finally:
        selector.close()
        if proc.poll() is None:
            _kill_group(proc)
        else:
            # The child is gone; anything it left in its group is not ours to keep.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()


def parse_stream(stdout: str, *, model: str, session_id: str) -> dict[str, Any]:
    """Validate one stream-json run and return what the packet needs.

    Order matters. The API-error and context-thrashing shapes are recognised
    FIRST, each with its own refusal carrying the server's message, because
    they are not malformed normal runs: the assistant record's model is
    ``<synthetic>`` and ``modelUsage`` is empty, so the model check would
    misreport them.

    A tool call is judged by its result, not by the attempt. The model may ask
    for a tool the argv removed; the harness answers with an error and nothing
    happens. That is recorded under ``attempted_refused`` and is not a refusal.
    A non-read tool whose result is not an error is a write that may have
    happened, and refuses.
    """
    records: list[dict[str, Any]] = []
    for number, line in enumerate(stdout.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = strict_json_loads(line)
        except ValueError:
            raise refusal("stream-malformed", f"line {number} of the child's output is not JSON") from None
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            raise refusal("stream-malformed", f"line {number} of the child's output is not a typed record")
        records.append(record)
    results = [record for record in records if record["type"] == "result"]
    if len(results) != 1 or records[-1]["type"] != "result":
        raise refusal("stream-incomplete", "the run did not end with exactly one result record")
    result = results[0]

    if result.get("api_error_status") is not None or result.get("terminal_reason") == "api_error":
        raise refusal(
            "api-error",
            f"the endpoint rejected the request (HTTP {_short(result.get('api_error_status'), 8)}): "
            f"{_short(result.get('result'))}",
        )
    if result.get("terminal_reason") == "rapid_refill_breaker":
        raise refusal(
            "context-thrashing",
            f"the harness stopped after compacting repeatedly: {_short(result.get('result'))}",
        )
    if result.get("is_error") is not False or result.get("subtype") != "success" \
            or result.get("terminal_reason") != "completed":
        raise refusal(
            "run-failed",
            f"the run did not complete (terminal_reason {_short(result.get('terminal_reason'), 40)})",
        )

    inits = [r for r in records if r["type"] == "system" and r.get("subtype") == "init"]
    if len(inits) != 1:
        raise refusal("stream-malformed", "the run does not have exactly one init record")
    init = inits[0]
    if init.get("session_id") != session_id:
        raise refusal("session-mismatch", "the run is not the session that was started")
    if init.get("model") != model:
        raise refusal("model-mismatch", f"the run started on {_short(init.get('model'), 64)!r}, not {model!r}")
    offered = init.get("tools")
    if not isinstance(offered, list) or not all(isinstance(name, str) for name in offered) \
            or not set(offered) <= READ_ONLY_TOOLS:
        raise refusal("tools-not-read-only", "the child was offered a tool outside Read, Grep and Glob")
    if init.get("mcp_servers") not in ([], None):
        raise refusal("tools-not-read-only", "the child started with an MCP server")

    pending: dict[str, str] = {}
    tools: list[dict[str, Any]] = []
    for record in records:
        kind = record["type"]
        if kind not in ("system", "assistant", "user", "result"):  # kind is a str: checked as each line was read
            raise refusal("stream-malformed", f"unexpected record type {_short(kind, 40)!r}")
        if "session_id" in record and record["session_id"] != session_id:
            raise refusal("session-mismatch", "the output holds more than one conversation")
        if record.get("parent_tool_use_id") is not None or (
            kind == "system" and str(record.get("subtype", "")).startswith("task_")
        ):
            raise refusal("subagent", "the child started a subagent")
        if kind in ("system", "result"):
            continue
        message = record.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), list):
            raise refusal("stream-malformed", f"a {kind} record has no content list")
        content = message["content"]
        if kind == "assistant":
            if message.get("model") != model:
                raise refusal(
                    "model-mismatch",
                    f"a reply came from {_short(message.get('model'), 64)!r}, not {model!r}",
                )
            for block in content:
                block_type = block.get("type") if isinstance(block, dict) else None
                if block_type not in ASSISTANT_BLOCKS:
                    raise refusal("stream-malformed", f"unexpected reply block {_short(block_type, 40)!r}")
                if block_type == "tool_use":
                    tool_id, name = block.get("id"), block.get("name")
                    if not isinstance(tool_id, str) or not isinstance(name, str) or tool_id in pending \
                            or any(tool["id"] == tool_id for tool in tools):
                        raise refusal("stream-malformed", "a tool call has no usable or unique id")
                    pending[tool_id] = name
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tool_id = block.get("tool_use_id")
            if not isinstance(tool_id, str) or tool_id not in pending:
                raise refusal("unpaired-tool", "a tool result answers no tool call")
            tools.append({"id": tool_id, "name": pending.pop(tool_id), "error": block.get("is_error") is True})
    if pending:
        raise refusal("unpaired-tool", "a tool call has no result")

    attempted_refused = []
    for tool in tools:
        if tool["name"] in READ_ONLY_TOOLS:
            continue
        if not tool["error"]:
            raise refusal(
                "non-read-tool-completed",
                f"the tool {_short(tool['name'], 64)!r} ran; it is outside Read, Grep and Glob",
            )
        attempted_refused.append(tool["name"])

    usage = result.get("modelUsage")
    if not isinstance(usage, dict) or set(usage) != {model}:
        raise refusal("model-mismatch", "the run's usage is not attributed to the requested model alone")
    answer = result.get("result")
    if not isinstance(answer, str) or not answer.strip():
        raise refusal("no-answer", "the run produced no answer")
    model_usage = usage[model] if isinstance(usage[model], dict) else {}
    return {
        "answer": answer,
        "claude_code_version": init.get("claude_code_version"),
        "tools": [{"name": tool["name"], "error": tool["error"]} for tool in tools],
        "attempted_refused": attempted_refused,
        "permission_denials": len(result.get("permission_denials") or []),
        "usage": {
            key: model_usage.get(key)
            for key in ("inputTokens", "outputTokens", "contextWindow", "maxOutputTokens")
        },
        "num_turns": result.get("num_turns"),
    }


def _restore_writable(top: Path) -> None:
    """Make the read-only snapshot removable again. Never follows a link."""
    try:
        if not stat.S_ISDIR(os.lstat(top).st_mode):
            return
    except OSError:
        return
    for dirpath, _dirs, _files in os.walk(top, followlinks=False):
        os.chmod(dirpath, 0o700, follow_symlinks=False)


def run(plan: GlimmerPlan, parent_env: dict[str, str] | None = None) -> dict[str, Any]:
    """Run one read-only command and return the packet, or raise ``Refused``."""
    env_in = dict(os.environ if parent_env is None else parent_env)
    if plan.command not in COMMANDS:
        raise refusal("usage", f"unknown command {plan.command!r}")
    timeout = parse_timeout(plan.timeout)
    effort = resolve_effort(plan.effort)
    model = resolve_model(env_in, plan.model)
    endpoint = resolve_endpoint(env_in, allow_non_loopback=plan.allow_non_loopback)
    root = repo_root(plan.root)
    before = source_fingerprint(root)
    if plan.command == "code-review" and before["dirty"]:
        raise refusal("dirty-tree", "code-review reads committed HEAD; commit or remove the uncommitted changes first")
    head = before["head"]
    prompt, extra = build_prompt(
        Plan(command=plan.command, root=root, prompt_text=plan.prompt_text, base=plan.base), head,
    )
    claude = resolve_claude(plan.claude, env_in)
    served = preflight(endpoint, model, plan.preflight_timeout)
    parent = scratch_parent(root)
    # A per-run random credential, not a fixed word: the scan below refuses if
    # it appears in any output, and an ordinary word would refuse honest runs.
    token = secrets.token_hex(24)
    session_id = str(uuid.uuid4())
    with tempfile.TemporaryDirectory(prefix="glimmer-run-", dir=parent) as scratch:
        scratch_path = Path(scratch)
        os.chmod(scratch_path, 0o700)
        home = scratch_path / "home"
        (home / ".claude").mkdir(parents=True, mode=0o700)
        os.chmod(home, 0o700)
        workspace = scratch_path / "workspace"
        workspace.mkdir(mode=0o700)
        child_env = child_environment(env_in, home, endpoint, token, model, effort)
        version = check_version(claude, child_env, scratch_path)
        try:
            omitted = materialize_snapshot(root, workspace, True, extra, head)
            if omitted:
                prompt += (
                    "\nNot in the workspace (committed symlinks and submodules are never copied): "
                    + ", ".join(omitted) + "\n"
                )
            snapshot_before = tree_fingerprint(workspace)
            returncode, stdout_bytes, stderr_bytes = run_child(
                read_only_argv(claude, model, session_id),
                cwd=workspace, env=child_env, stdin_bytes=prompt.encode("utf-8"), timeout=timeout,
            )
            snapshot_after = tree_fingerprint(workspace)
        finally:
            _restore_writable(workspace)
    after = source_fingerprint(root)
    if token.encode() in stdout_bytes or token.encode() in stderr_bytes:
        raise refusal("credential-echo", "the run's credential appeared in the child's output")
    try:
        stdout = stdout_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise refusal("stream-malformed", "the child's output is not UTF-8") from None
    if snapshot_before != snapshot_after:
        raise refusal("snapshot-changed", "the read-only snapshot changed during the run")
    if before != after:
        raise refusal("source-changed", "the checkout changed during the run")
    # The stream is read even when the exit code is not 0: an API error exits 1
    # and its reason is in the stream, not in the exit code.
    parsed = parse_stream(stdout, model=model, session_id=session_id)
    if returncode != 0:
        raise refusal("run-failed", f"the child exited {returncode}")
    review: dict[str, Any] | None = None
    if plan.command == "code-review":
        try:
            validate_review_answer(parsed["answer"])
        except Refused:
            raise refusal(
                "review-malformed",
                "the answer does not match the shared ## Findings schema with a canonical Kind on every finding",
            ) from None
        review = {"schema": "shared ## Findings", "validated": True}
    packet: dict[str, Any] = {
        "schema": SCHEMA,
        "command": plan.command,
        "model": {"requested": model, "served_ids": served, "in_stream": model},
        "claude_code_version": parsed["claude_code_version"] or version,
        "endpoint": {
            "label": ENDPOINT_LABEL,
            "loopback": endpoint.loopback,
            "non_loopback_override": plan.allow_non_loopback and not endpoint.loopback,
        },
        "network": NETWORK_LABEL,
        "provenance": PROVENANCE,
        "effort": effort or "harness default",
        "session_id": session_id,
        "answer": parsed["answer"],
        "tools": parsed["tools"],
        "attempted_refused": parsed["attempted_refused"],
        "usage": parsed["usage"],
        "read_only_proof": {
            "statement": READ_ONLY_STATEMENT,
            "tools_offered": sorted(READ_ONLY_TOOLS),
            "tools_removed": list(DENIED_TOOLS),
            "source_unchanged": True,
            "snapshot_unchanged": True,
            "snapshot_sha256": snapshot_before,
            "sandbox": False,
        },
        "source": {"head": head, "dirty": bool(before["dirty"]), "omitted": omitted},
    }
    if review is not None:
        patch = extra[next(name for name in extra if name.endswith("patch.diff"))]
        packet["review"] = review
        packet["source"]["base"] = plan.base
        packet["source"]["patch_sha256"] = hashlib.sha256(patch).hexdigest()
    validate_packet(packet)
    return packet


_REQUIRED = {
    "schema": str, "command": str, "model": dict, "claude_code_version": str, "endpoint": dict,
    "network": str, "provenance": str, "effort": str, "session_id": str, "answer": str,
    "tools": list, "attempted_refused": list, "usage": dict, "read_only_proof": dict, "source": dict,
}


def validate_packet(packet: object) -> None:
    """Check a packet's shape and the claims it must not exceed."""
    if not isinstance(packet, dict):
        raise refusal("packet-invalid", "the packet is not an object")
    for key, kind in _REQUIRED.items():
        if not isinstance(packet.get(key), kind):
            raise refusal("packet-invalid", f"the packet has no usable {key!r}")
    if packet["schema"] != SCHEMA or packet["command"] not in COMMANDS:
        raise refusal("packet-invalid", "the packet is not a glimmer-run/1 ask or code-review packet")
    if packet["network"] != NETWORK_LABEL or packet["provenance"] != PROVENANCE:
        raise refusal("packet-invalid", "the packet's provenance labels were altered")
    endpoint = packet["endpoint"]
    if endpoint.get("label") != ENDPOINT_LABEL or not isinstance(endpoint.get("loopback"), bool) \
            or endpoint.get("non_loopback_override") is not (not endpoint["loopback"]):
        raise refusal("packet-invalid", "the packet's endpoint record is inconsistent")
    proof = packet["read_only_proof"]
    if proof.get("statement") != READ_ONLY_STATEMENT or proof.get("sandbox") is not False \
            or proof.get("source_unchanged") is not True or proof.get("snapshot_unchanged") is not True:
        raise refusal("packet-invalid", "the packet's read-only proof is incomplete")
    model = packet["model"]
    if not isinstance(model.get("requested"), str) or model.get("in_stream") != model["requested"] \
            or model["requested"] not in (model.get("served_ids") or []):
        raise refusal("packet-invalid", "the packet's model record is inconsistent")
    for tool in packet["tools"]:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) \
                or (tool["name"] not in READ_ONLY_TOOLS and tool.get("error") is not True):
            raise refusal("packet-invalid", "the packet records a completed tool outside Read, Grep and Glob")
    if not packet["answer"].strip():
        raise refusal("packet-invalid", "the packet has no answer")
    if packet["command"] == "code-review":
        review = packet.get("review")
        if not isinstance(review, dict) or review.get("validated") is not True \
                or not isinstance(packet["source"].get("patch_sha256"), str):
            raise refusal("packet-invalid", "a code-review packet must carry a validated review and its patch digest")


__all__ = [
    "COMMANDS", "EFFORTS", "GlimmerPlan", "Refused", "SCHEMA", "check_output", "parse_preflight_timeout",
    "parse_stream", "preflight", "read_only_argv", "refusal", "resolve_endpoint", "run", "validate_packet",
    "write_packet",
]
