"""Read-only Claude child on a session-provided Copilot gateway (#2036).

The child environment is constructed from empty, equivalent to env -i. Never
put gateway authentication in argv or relay raw child diagnostics.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit


class CopilotUnavailable(ValueError):
    """The requested run cannot establish its contract."""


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
        value = json.loads(content)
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
        return type(value) is int and value > 0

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
        require(type(value) is int and value >= 0)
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
            policy = json.loads(path.read_text())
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


def gateway_status(raw_status: object) -> dict:
    """Project a gateway /v1/status reply onto the scope and budget the identity
    check compares; refuse one that cannot carry a run.

    One function for the live run and for producer-fixture qualification, so a
    qualified producer status is projected exactly as a live one is (#2036).
    Fields outside the projection (ceiling, models, premium) are ignored.
    """
    if not isinstance(raw_status, dict):
        raise CopilotUnavailable("upstream identity unavailable: gateway session scope unavailable")
    status = {key: raw_status.get(key) for key in (
        "environment", "session_id", "generation", "registration_id", "remainingRequests", "usedRequests",
    )}
    remaining = status.get("remainingRequests")
    if type(remaining) is not int or remaining < 1:
        raise CopilotUnavailable("gateway session request budget unavailable or exhausted")
    used = status.get("usedRequests")
    if type(used) is not int or used < 0:
        raise CopilotUnavailable("gateway session request budget unavailable or exhausted")
    # Everything gateway_identity() will demand of this status after dispatch is
    # checked BEFORE launch, so a malformed preflight never spends a request.
    if (status["environment"] not in ("dev", "prod") or type(status["session_id"]) is not int
            or status["session_id"] <= 0 or type(status["generation"]) is not int or status["generation"] <= 0
            or not isinstance(status["registration_id"], str) or not re.fullmatch(
                r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", status["registration_id"])):
        raise CopilotUnavailable("upstream identity unavailable: gateway session scope unavailable")
    return status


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


def git_marker_above(path: Path) -> Path | None:
    """The `.git` marker that puts PATH (resolved) inside a git worktree or its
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
    resolved = path.resolve()
    if ".git" in resolved.parts:
        return Path(*resolved.parts[:resolved.parts.index(".git") + 1])
    for ancestor in (resolved, *resolved.parents):
        marker = ancestor / ".git"
        if marker.exists() or marker.is_symlink():
            return marker
    return None


def inside_git_checkout(path: Path) -> bool:
    return git_marker_above(path) is not None


@contextlib.contextmanager
def private_temporary(prefix: str):
    """A fresh 0700 directory OUTSIDE every git checkout (#2036 review, B108).

    The default temporary location replaces a fixed "/tmp": mkdtemp creates the
    directory 0700 under a name nobody can predict. A caller's TMPDIR is
    honoured, but a TMPDIR inside a git worktree or its .git is REFUSED, before
    anything is created, rather than silently relocated: the child must never
    discover an enclosing repository (its instructions, settings or history)
    above its read-only snapshot. The location is resolved first, so a symlink
    into a checkout is refused too.
    """
    base = Path(tempfile.gettempdir()).resolve()
    marker = git_marker_above(base)
    if marker is not None:
        raise CopilotUnavailable(
            f"temporary directory is inside a git worktree or its .git (a .git entry at {marker}); "
            "set TMPDIR outside it")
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


def remove_snapshot(root: Path) -> None:
    """Restore only launcher-owned directories so temporary cleanup can remove them."""
    if root.exists():
        root.chmod(0o700)
        for path in root.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)


def parse_child_stream(content: str, session_id: str) -> tuple[str, list[dict]]:
    records = []
    answer = None
    for line in content.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            raise CopilotUnavailable("child emitted an unreadable stream") from None
        if not isinstance(record, dict) or record.get("session_id") != session_id:
            raise CopilotUnavailable("child stream session identity is missing or mismatched")
        records.append(record)
        if record.get("type") == "assistant":
            message = record.get("message", {})
            parts = message.get("content") if isinstance(message, dict) else None
            if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
                raise CopilotUnavailable("child emitted malformed assistant content")
            for part in parts:
                if part.get("type") == "tool_use" and part.get("name") not in ("Read", "Grep", "Glob"):
                    raise CopilotUnavailable("child attempted a tool outside the read-only set")
        if record.get("type") == "result":
            if answer is not None or record.get("is_error") is not False or record.get("subtype") != "success":
                raise CopilotUnavailable("child did not finish successfully exactly once")
            answer = record.get("result")
            if not isinstance(answer, str) or not answer.strip():
                raise CopilotUnavailable("child returned no answer")
    if answer is None or not records or records[-1].get("type") != "result":
        raise CopilotUnavailable("child stream has no terminal success")
    return answer, records


def launch(
    root: Path, prompt: str, model: str, parent: dict[str, str], *, timeout: int = 600,
    binary: str | None = None,
) -> dict:
    """Run only the child; gateway identity must still be authenticated separately."""
    if not prompt.strip():
        raise CopilotUnavailable("question or review prompt is required")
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
            try:
                child = subprocess.run(
                    argv, input=prompt, cwd=target, env=environment, text=True,
                    capture_output=True, check=False, timeout=timeout, close_fds=True,
                )
            except (OSError, subprocess.TimeoutExpired):
                raise CopilotUnavailable("child unavailable or exceeded its time budget") from None
            # The child can read its own gateway key (/proc/self/environ), and a
            # prompt-injected patch could have it quoted back. Refuse on EITHER
            # stream before anything is parsed, retained or relayed (#2036 review).
            token = environment["ANTHROPIC_AUTH_TOKEN"]
            if token in (child.stdout or "") or token in (child.stderr or ""):
                raise CopilotUnavailable("child output carried the gateway credential; no evidence retained")
            if child.returncode:
                # Raw stderr can contain headers, prompts, paths or credentials.
                raise CopilotUnavailable("child failed; no review evidence emitted")
            answer, records = parse_child_stream(child.stdout, run_id)
            if snapshot_digest(target) != content_before or source_identity(root) != before:
                raise CopilotUnavailable("source or snapshot changed during child run")
            return {
                "version": 1, "run_id": run_id, "requested_model": model,
                "source": before, "snapshot_sha256": content_before,
                "answer": answer, "records": records,
            }
        finally:
            remove_snapshot(target)
