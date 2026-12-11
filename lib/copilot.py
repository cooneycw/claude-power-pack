"""Read-only Claude child on a session-provided Copilot gateway (#2036).

The child environment is constructed from empty, equivalent to env -i. Never
put gateway authentication in argv or relay raw child diagnostics.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import shutil
import stat
import subprocess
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


def gateway_json(parent: dict[str, str], path: str) -> dict:
    """One bounded direct GET, no proxy discovery, redirects or retries."""
    environment = gateway_environment(parent, Path("/unused"), "unused")
    base = urlsplit(environment["ANTHROPIC_BASE_URL"])
    if not path.startswith("/v1/") or "?" in path or "#" in path:
        raise CopilotUnavailable("unsupported gateway evidence path")
    connection_type = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(base.hostname, base.port, timeout=15)
    try:
        connection.request("GET", base.path.rstrip("/") + path, headers={
            "Authorization": "Bearer " + environment["ANTHROPIC_AUTH_TOKEN"],
            "Accept": "application/json",
        })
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


def remaining_requests(parent: dict[str, str]) -> int:
    status = gateway_json(parent, "/v1/status")
    remaining = status.get("remainingRequests")
    used = status.get("usedRequests")
    if type(remaining) is not int or type(used) is not int or remaining < 0 or used < 0:
        raise CopilotUnavailable("gateway request budget unknown")
    if remaining == 0:
        raise CopilotUnavailable("gateway session request cap exhausted")
    return remaining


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
        "--disallowedTools", "Edit", "Write", "NotebookEdit", "Bash", "WebFetch",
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
    executable = binary or shutil.which("claude", path=parent.get("PATH", os.defpath))
    if not executable:
        raise CopilotUnavailable("Claude CLI unavailable")
    run_id = str(uuid.uuid4())
    # Ignore caller TMPDIR: fixtures and run snapshots must live outside any
    # enclosing checkout, and never inherit a caller's pre-existing config.
    with tempfile.TemporaryDirectory(prefix="cpp-copilot-", dir="/tmp") as temporary:
        owned = Path(temporary)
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
