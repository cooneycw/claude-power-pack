"""Read-only Claude Code second-opinion runner for /claude:ask and /claude:code_review (#2061).

Designed for non-Claude harnesses (Codex, Antigravity/AGY, pi, Qwen Code) to ask
Claude a read-only question or run a counter-model code review that emits the
shared ``## Findings`` schema and persists a review session consumable by
``scripts/counter-model-receipt.py write --reviewer-session-id <uuid>``.

Read-only is defence in depth across five independent layers:

1. tools       - ``--tools Read,Glob,Grep`` (plus ``WebFetch,WebSearch`` only
                 with explicit ``--network``), ``--disallowed-tools`` for
                 mutating/command/agent tools, ``--permission-mode dontAsk``,
                 ``--permission-prompts none``, ``--strict-mcp-config``,
                 ``--disable-slash-commands``, ``--no-chrome``.
2. restricted  - ``--restricted`` and ``--safe-mode`` (confines file tools to
                 the snapshot workspace, removes code-running tools, disables
                 hooks/plugins/user/project/local settings while keeping
                 operator OAuth login working).
3. snapshot    - private 0700 temp scratch outside the checkout and its linked
                 worktree git metadata, holding a 0444/0500 copy of ONE
                 committed tree (committed symlinks and submodules omitted).
4. observation - before/after fingerprint of the source checkout (HEAD, refs,
                 index, status, tracked bytes) and snapshot; any change refuses.
5. stream      - strict ``stream-json`` verification: one init, one result,
                 consistent session_id, real served assistant model, every
                 completed tool inside the active allowlist, unknown tools fail
                 closed, and network egress disclosed even on crash/malformed
                 stream/invalid UTF-8.

The child environment is built from an ALLOWLIST (PATH, HOME, LANG, TERM, XDG_*),
never a denylist. CPP never reads, copies, or moves Claude credentials: Claude
uses the operator's own login under the real HOME, verified pre-flight via
``claude auth status --json`` without ever echoing account details or raw stderr.
"""
from __future__ import annotations

import codecs
import hashlib
import json
import math
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lib.counter_model.adapter import bare_model
from lib.counter_model.claude import eligible_assistant_model, is_harness_synthesised

PACKET_SCHEMA = "claude-run/1"
ENV_ALLOWLIST = ("PATH", "HOME", "LANG", "TERM")
ENV_ALLOWLIST_PREFIXES = ("XDG_",)

READ_ONLY_TOOLS = frozenset({"Read", "Glob", "Grep"})
NETWORK_TOOLS = frozenset({"WebFetch", "WebSearch"})
DISALLOWED_TOOLS_BASE = (
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "Bash",
    "PowerShell",
    "Agent",
    "Task",
)
KNOWN_TOOLS = READ_ONLY_TOOLS | NETWORK_TOOLS | frozenset({
    *DISALLOWED_TOOLS_BASE,
    "TodoWrite",
    "Skill",
    "ToolSearch",
    "SendUserMessage",
    "AskUserQuestion",
    "EnterWorktree",
    "ExitWorktree",
    "EnterPlanMode",
    "ExitPlanMode",
})
EGRESS_TOOLS = {
    "WebFetch": "web fetch EGRESS: request left the host without --network before this refusal",
    "WebSearch": "web search EGRESS: query text left the host without --network before this refusal",
}

ALL_LAYERS = frozenset({"tools", "restricted", "snapshot", "observation", "stream"})
STREAM_TYPES = frozenset({"system", "assistant", "user", "result"})
KNOWN_RESULT_SUBTYPES = frozenset({
    "success",
    "error_max_turns",
    "error_during_execution",
    "error_max_budget_usd",
})
GIT_SAFE_CONFIG = ("-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false")
MAX_PATCH_BYTES = 1_000_000
MAX_QUESTION_BYTES = 100_000
INPUT_DIR = ".claude-run-input"
VERSION_TIMEOUT = 30
AUTH_STATUS_TIMEOUT = 15
MAX_TIMEOUT_SECONDS = 86_400
_STOP_GRACE_SECONDS = 2.0
_SAFE_TOKEN_RE = re.compile(r"\A[A-Za-z0-9_.-]{1,64}\Z")


def _safe_display_token(value: object, *, fallback: str = "<unrecognised>") -> str:
    if isinstance(value, str) and _SAFE_TOKEN_RE.fullmatch(value):
        return value
    return fallback

NOT_SIGNED_IN_REFUSAL = (
    "claude is not signed in on this host; sign in interactively with "
    "claude auth login, then retry"
)
QUOTA_EXHAUSTED_REFUSAL = (
    "claude quota or rate limit is exhausted on this host; wait for reset "
    "or check usage, then retry"
)

_AUTH_PROMPT_MARKERS = (
    "not logged in",
    "please run /login",
    "run `claude auth login`",
    "run 'claude auth login'",
    "authentication required",
    "invalid api key",
    "oauth token has expired",
    "token expired",
    "please log in",
)
_AUTH_FAILURE_MARKERS = (
    *_AUTH_PROMPT_MARKERS,
    "not signed in",
    "unauthorized",
    "unauthenticated",
    "login required",
)
_QUOTA_MARKERS = (
    "usage limit",
    "rate limit",
    "rate_limit",
    "quota exceeded",
    "weekly limit",
    "overloaded_error",
    "429",
    "credit balance is too low",
    "hit your limit",
)
_STDERR_DIAGNOSTICS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("deadline exceeded", "timed out", "timeout"), "request timed out"),
    (("unknown option", "unknown flag", "unrecognized"), "unrecognised CLI flag"),
)

READ_ONLY_INSTRUCTIONS = """\
You are giving a read-only second opinion. The workspace is a read-only snapshot.
Rules for this run, which you must follow:
- Do not create, edit, move or delete any file, anywhere.
- Do not run shell commands or git.
- Do not delegate to subagents.
- Read files inside the snapshot only to verify facts before answering.
"""

REVIEW_SCHEMA = """\
Write your review in this exact shape:

## Findings

### [CRITICAL|HIGH|MEDIUM|LOW] <one-line summary>
- Location: `path/to/file:line`
- Kind: correctness | security | edge-case | performance | contract
- Detail: <what is wrong and why it fails>
- Fix: <concrete change>

If you find no real defects, write under `## Findings`:

None - no defects found.

Do not invent filler findings. Report only defects you verified against the
snapshot and the diff in `.claude-run-input/patch.diff`.
"""


class Refused(RuntimeError):
    """The runner refused to produce or accept an answer (CLI exit 3)."""

    def __init__(self, message: str, *, egress_disclosed: bool = False) -> None:
        super().__init__(message)
        self.egress_disclosed = egress_disclosed


@dataclass(frozen=True)
class Plan:
    command: str
    root: Path
    prompt_text: str
    base: str | None = None
    claude: str | None = None
    model: str | None = None
    network: bool = False
    timeout: int = 900
    layers: frozenset[str] = field(default_factory=lambda: ALL_LAYERS)


@dataclass(frozen=True)
class RunResult:
    packet: dict[str, Any]
    stderr: str


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _run_git(root: Path, args: tuple[str, ...]) -> bytes:
    proc = subprocess.run(
        ["git", *GIT_SAFE_CONFIG, "-C", str(root), *args],
        capture_output=True,
        check=False,
        env=_git_env(),
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode(errors="replace").strip() or f"exit {proc.returncode}"
        raise Refused(f"git {' '.join(args[:2])} failed: {detail}")
    return proc.stdout


def _git(root: Path, *args: str) -> str:
    return _run_git(root, args).decode(errors="replace")


def _git_bytes(root: Path, *args: str) -> bytes:
    return _run_git(root, args)


def child_env(parent: dict[str, str]) -> dict[str, str]:
    """Build the claude child environment strictly from an allowlist."""
    env = {
        k: v
        for k, v in parent.items()
        if k in ENV_ALLOWLIST or k.startswith(ENV_ALLOWLIST_PREFIXES)
    }
    if "PATH" not in env:
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    return env


def resolve_claude(requested: str | None, env: dict[str, str]) -> str:
    """Resolve one absolute claude executable path for all child invocations."""
    found = shutil.which(requested or "claude", path=env.get("PATH"))
    if not found:
        raise Refused(
            f"claude not found ({requested or 'claude'} on PATH); Claude Code is unavailable here"
        )
    return str(Path(found).absolute())


def check_version(claude: str, env: dict[str, str], cwd: Path) -> str:
    try:
        out = subprocess.run(
            [claude, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=VERSION_TIMEOUT,
            check=False,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Refused(
            f"claude not found ({claude}); Claude Code is unavailable here"
        ) from None
    except subprocess.TimeoutExpired:
        raise Refused("claude --version timed out") from None
    version = (out.stdout or b"").decode("utf-8", errors="replace").strip()
    if out.returncode != 0 or not version:
        raise Refused("claude --version failed (raw output omitted)")
    return version


def _classify_auth_prompt(text: str) -> str | None:
    lowered = text.lower()
    if any(marker in lowered for marker in _AUTH_PROMPT_MARKERS):
        return NOT_SIGNED_IN_REFUSAL
    return None


def _classify_auth_or_quota(text: object) -> str | None:
    if not isinstance(text, str) or not text:
        return None
    lowered = text.lower()
    if any(marker in lowered for marker in _AUTH_FAILURE_MARKERS):
        return NOT_SIGNED_IN_REFUSAL
    if any(marker in lowered for marker in _QUOTA_MARKERS):
        return QUOTA_EXHAUSTED_REFUSAL
    return None


def _classify_stderr(stderr: str) -> str | None:
    auth_or_quota = _classify_auth_or_quota(stderr)
    if auth_or_quota is not None:
        return auth_or_quota
    lowered = stderr.lower()
    for markers, diagnostic in _STDERR_DIAGNOSTICS:
        if any(marker in lowered for marker in markers):
            return diagnostic
    return None


def _is_expired_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= datetime.now(timezone.utc)


def check_login(claude: str, env: dict[str, str], cwd: Path) -> dict[str, str | None]:
    """Verify Claude login state via ``claude auth status --json`` without echoing details."""
    try:
        out = subprocess.run(
            [claude, "auth", "status", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=AUTH_STATUS_TIMEOUT,
            check=False,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Refused(
            f"claude not found ({claude}); Claude Code is unavailable here"
        ) from None
    except subprocess.TimeoutExpired:
        raise Refused("claude auth status timed out") from None

    stdout_text = (out.stdout or b"").decode("utf-8", errors="replace").strip()
    stderr_text = (out.stderr or b"").decode("utf-8", errors="replace")
    parsed: dict[str, Any] | None = None
    if stdout_text:
        try:
            obj = json.loads(stdout_text)
            if isinstance(obj, dict):
                parsed = obj
        except (ValueError, RecursionError):
            parsed = None

    if parsed is not None:
        if parsed.get("loggedIn") is False:
            raise Refused(NOT_SIGNED_IN_REFUSAL)
        if _is_expired_timestamp(parsed.get("loginExpiresAt")):
            raise Refused(NOT_SIGNED_IN_REFUSAL)

    if out.returncode != 0:
        diag = _classify_auth_or_quota(stderr_text)
        if diag is not None:
            raise Refused(diag)
        if out.returncode == 1:
            raise Refused(NOT_SIGNED_IN_REFUSAL)
        raise Refused(f"claude auth status exited {out.returncode} (raw stderr omitted)")

    if parsed is not None and parsed.get("loggedIn") is not True:
        raise Refused(NOT_SIGNED_IN_REFUSAL)

    projects_dir = parsed.get("projectsDirectory") if parsed is not None else None
    return {
        "projects_dir": projects_dir if isinstance(projects_dir, str) and projects_dir else None,
    }


def source_fingerprint(root: Path) -> dict[str, Any]:
    """HEAD, refs, index, status, and tracked working bytes of the source checkout."""
    head = _git(root, "rev-parse", "HEAD").strip()
    refs = hashlib.sha256(
        _git_bytes(root, "for-each-ref", "--format=%(objectname) %(refname)")
    ).hexdigest()
    index = hashlib.sha256(_git_bytes(root, "ls-files", "-s", "-z")).hexdigest()
    status = _git_bytes(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    digest = hashlib.sha256()
    for rel in _git_bytes(root, "ls-files", "-z").split(b"\0"):
        if not rel:
            continue
        path = root / os.fsdecode(rel)
        digest.update(rel + b"\0")
        try:
            if path.is_symlink():
                digest.update(b"L" + os.fsencode(os.readlink(path)))
            elif path.is_file():
                digest.update(b"F" + path.read_bytes())
            else:
                digest.update(b"-")
        except OSError:
            digest.update(b"?")
    return {
        "head": head,
        "refs": refs,
        "index": index,
        "status": hashlib.sha256(status).hexdigest(),
        "tracked": digest.hexdigest(),
        "dirty": bool(status),
    }


def tree_fingerprint(top: Path) -> str:
    """Every path, mode, and byte under a directory (the snapshot)."""
    digest = hashlib.sha256()
    digest.update(b"root" + str(stat.S_IMODE(top.lstat().st_mode)).encode())

    def fail(error: OSError) -> None:
        raise Refused(f"cannot read the snapshot to observe it: {error}")

    for dirpath, dirnames, filenames in os.walk(top, followlinks=False, onerror=fail):
        dirnames.sort()
        filenames.sort()
        rel_dir = os.path.relpath(dirpath, top)
        for name in dirnames + filenames:
            full = Path(dirpath) / name
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            try:
                st = full.lstat()
            except OSError as error:
                fail(error)
            digest.update(f"{rel}\0{st.st_mode}\0".encode())
            if stat.S_ISLNK(st.st_mode):
                digest.update(b"L" + os.fsencode(os.readlink(full)))
            elif stat.S_ISREG(st.st_mode):
                try:
                    digest.update(b"F" + full.read_bytes())
                except OSError as error:
                    fail(error)
    return digest.hexdigest()


def repo_root(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--show-toplevel").strip()).resolve()


def _protected_dirs(root: Path) -> tuple[Path, ...]:
    """Real checkout top level plus git-dir and common-dir (linked worktree safe)."""
    dirs = [root.resolve()]
    for flag in ("--absolute-git-dir", "--git-common-dir"):
        raw = _git(root, "rev-parse", flag).strip()
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve()
        if resolved not in dirs:
            dirs.append(resolved)
    return tuple(dirs)


def _inside_any(candidate: Path, protected: tuple[Path, ...]) -> bool:
    return any(candidate == target or target in candidate.parents for target in protected)


def _check_safe_path(path: Path, protected: tuple[Path, ...], label: str) -> None:
    resolved = path.resolve()
    lex_resolved = Path(os.path.realpath(os.path.normpath(os.path.abspath(str(path)))))
    if _inside_any(resolved, protected) or _inside_any(lex_resolved, protected):
        raise Refused(
            f"{label} resolves inside the checkout or its git metadata; choose a path outside it"
        )


def scratch_parent(root: Path) -> Path:
    """Resolve a safe temp parent outside the checkout and its git metadata BEFORE probing."""
    protected = _protected_dirs(root)
    if tempfile.tempdir is not None:
        _check_safe_path(Path(tempfile.tempdir), protected, "the temporary directory")
    for var in ("TMPDIR", "TEMP", "TMP"):
        raw = os.environ.get(var)
        if raw:
            _check_safe_path(Path(raw), protected, f"{var}")
    parent = Path(tempfile.gettempdir()).resolve()
    if _inside_any(parent, protected):
        raise Refused(
            f"the temporary directory {parent} is inside the checkout or its "
            "git metadata; set TMPDIR outside it"
        )
    return parent


def materialize_snapshot(
    root: Path,
    dest: Path,
    read_only: bool,
    extra: dict[str, bytes],
    commit: str = "HEAD",
) -> list[str]:
    """Copy COMMITTED blobs at ``commit`` into ``dest``; omit symlinks and submodules."""
    listing = _git_bytes(root, "ls-tree", "-r", "-z", commit)
    blobs: list[tuple[str, str]] = []
    omitted: list[str] = []
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, _kind, oid = meta.decode().split(" ", 2)
        rel = os.fsdecode(raw_path)
        if rel == INPUT_DIR or rel.startswith(INPUT_DIR + "/"):
            raise Refused(f"repository already contains reserved path {rel!r}")
        if mode == "120000":
            omitted.append(f"{rel} (symlink)")
        elif mode == "160000":
            omitted.append(f"{rel} (submodule)")
        elif mode in ("100644", "100755"):
            blobs.append((oid, rel))
        else:
            omitted.append(f"{rel} (mode {mode})")
    if blobs:
        proc = subprocess.Popen(
            ["git", *GIT_SAFE_CONFIG, "-C", str(root), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        for oid, _rel in blobs:
            proc.stdin.write((oid + "\n").encode())
        proc.stdin.close()
        for _oid, rel in blobs:
            header = proc.stdout.readline().decode().strip()
            parts = header.split(" ")
            if len(parts) != 3 or parts[1] != "blob":
                raise Refused(f"cannot read committed blob for {rel!r}")
            size = int(parts[2])
            data = proc.stdout.read(size)
            proc.stdout.read(1)  # trailing LF
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        stderr_data = proc.stderr.read()
        if proc.wait() != 0:
            raise Refused(
                f"git cat-file failed: {stderr_data.decode(errors='replace').strip()}"
            )
    for rel, content in extra.items():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    if read_only:
        for dirpath, _dirs, filenames in os.walk(dest, topdown=False, followlinks=False):
            for name in filenames:
                os.chmod(Path(dirpath) / name, 0o444)
            os.chmod(dirpath, 0o500)
    return omitted


def build_prompt(plan: Plan, head: str) -> tuple[str, dict[str, bytes]]:
    text = plan.prompt_text.strip()
    if not text:
        raise Refused("prompt text is empty; pass the question or context on stdin")
    if len(text.encode("utf-8")) > MAX_QUESTION_BYTES:
        raise Refused(f"prompt text exceeds {MAX_QUESTION_BYTES} bytes")
    if plan.command == "ask":
        network_note = (
            "- Network tools are enabled only for this explicit request.\n"
            if plan.network
            else "- Do not search the web or fetch URLs.\n"
        )
        return (f"{READ_ONLY_INSTRUCTIONS}{network_note}\nQuestion:\n{text}\n", {})
    if plan.command != "code-review":
        raise Refused(f"unknown command {plan.command!r}")
    if not plan.base:
        raise Refused("code-review requires --base")
    base_sha = _git(plan.root, "rev-parse", "--verify", f"{plan.base}^{{commit}}").strip()
    merge_base = _git(plan.root, "merge-base", base_sha, head).strip()
    # Canonical diff flags matching counter-model-receipt.py (_git_artifact) so
    # the persisted review session binds directly under --scope diff-only.
    patch = _git_bytes(
        plan.root,
        "-c",
        "core.quotePath=true",
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-color",
        "--no-renames",
        "--no-relative",
        "--ignore-submodules=none",
        "--submodule=short",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--binary",
        merge_base,
        head,
        "--",
    )
    if not patch:
        raise Refused(f"no committed diff between {plan.base} and {head}")
    if len(patch) > MAX_PATCH_BYTES:
        raise Refused(f"diff exceeds {MAX_PATCH_BYTES} bytes ({len(patch)})")
    patch_text = patch.decode("utf-8", errors="replace")
    patch_frame = (
        f"<cpp-review-patch>\n{patch_text}</cpp-review-patch>\n"
        if patch_text.endswith("\n")
        else f"<cpp-review-patch>\n{patch_text}\n</cpp-review-patch>\n"
    )
    prompt = (
        f"{READ_ONLY_INSTRUCTIONS}- Do not search the web or fetch URLs.\n\n"
        f"Review the committed diff below (also in `{INPUT_DIR}/patch.diff`) against the "
        f"read-only repository snapshot. Task context is in `{INPUT_DIR}/context.md`.\n\n"
        f"{patch_frame}\n"
        f"{REVIEW_SCHEMA}"
    )
    extra = {
        f"{INPUT_DIR}/patch.diff": patch,
        f"{INPUT_DIR}/context.md": text.encode("utf-8"),
    }
    return prompt, extra


def _classify_stream_auth_or_quota(stdout: str) -> str | None:
    """Scan stream-json events for auth/quota failures without echoing raw payloads."""
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        etype = event.get("type")
        if etype == "result":
            candidates = [event.get("error")]
            if event.get("is_error") is True:
                candidates.append(event.get("result"))
            elif isinstance(event.get("result"), str):
                # Contradictory non-error result carrying an explicit error field is checked above;
                # also inspect errors list if present.
                pass
            errors = event.get("errors")
            if isinstance(errors, list):
                candidates.extend(errors)
            for item in candidates:
                diag = _classify_auth_or_quota(item)
                if diag is not None:
                    return diag
        elif etype == "assistant":
            diag = _classify_auth_or_quota(event.get("error"))
            if diag is not None:
                return diag
    return None


def observed_egress(stdout: str) -> list[str]:
    """Completed network tools in any stream, however malformed the rest is."""
    seen: list[str] = []
    pending: dict[str, str] = {}
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        message = event.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        etype = event.get("type")
        for part in content:
            if not isinstance(part, dict):
                continue
            if etype == "assistant" and part.get("type") == "tool_use":
                cid = part.get("id")
                name = part.get("name")
                if isinstance(cid, str) and isinstance(name, str) and name in NETWORK_TOOLS:
                    pending[cid] = name
            elif etype == "user" and part.get("type") == "tool_result":
                cid = part.get("tool_use_id")
                if isinstance(cid, str) and cid in pending:
                    name = pending.pop(cid)
                    if not part.get("is_error") and name not in seen:
                        seen.append(name)
    return seen


def parse_stream(
    stdout: str,
    *,
    expected_session_id: str | None = None,
) -> dict[str, Any]:
    """Parse Claude Code ``stream-json`` output into verified facts (fail closed)."""
    events: list[dict[str, Any]] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            raise Refused("claude stream is not JSON lines") from None
        if not isinstance(event, dict):
            raise Refused("claude stream has an unrecognised event")
        etype = event.get("type")
        if not isinstance(etype, str) or etype not in STREAM_TYPES:
            raise Refused("claude stream has an unrecognised event")
        events.append(event)

    if not events or events[0].get("type") != "system" or events[0].get("subtype") != "init":
        raise Refused("claude stream does not start with an init event")
    if events[-1].get("type") != "result":
        raise Refused("claude stream has no final result event (incomplete run)")
    inits = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    results = [e for e in events if e.get("type") == "result"]
    if len(inits) != 1 or len(results) != 1:
        raise Refused("claude stream holds more than one init or result event")

    init = inits[0]
    result = results[0]
    session_id = init.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        raise Refused("claude init event names no session_id")
    if expected_session_id is not None and session_id != expected_session_id:
        raise Refused("claude stream session_id does not match requested session")

    models: set[str] = set()
    pending_calls: dict[str, tuple[str, int]] = {}
    tools: list[dict[str, Any]] = []
    call_seq = 0

    for event in events:
        ev_sid = event.get("session_id")
        if ev_sid is not None and ev_sid != session_id:
            raise Refused("claude stream mixes sessions")
        etype = event["type"]
        if etype == "assistant":
            if not is_harness_synthesised(event):
                declared = eligible_assistant_model(event)
                if declared is None or not declared.strip() or declared.strip().startswith("<"):
                    raise Refused("claude assistant turn declared no real served model")
                models.add(bare_model(declared.strip()))
            message = event.get("message")
            if not isinstance(message, dict):
                raise Refused("claude assistant event has malformed message")
            content = message.get("content", [])
            if not isinstance(content, list):
                raise Refused("claude assistant event has malformed content")
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_use":
                    continue
                cid = part.get("id")
                name = part.get("name")
                if not isinstance(cid, str) or not cid.strip():
                    raise Refused("claude tool_use event has no call id")
                if not isinstance(name, str) or not name.strip():
                    raise Refused("claude tool_use event names no tool")
                if cid in pending_calls:
                    raise Refused("claude stream contains duplicate pending tool call id")
                pending_calls[cid] = (name, call_seq)
                call_seq += 1
        elif etype == "user":
            message = event.get("message")
            if not isinstance(message, dict):
                raise Refused("claude user event has malformed message")
            content = message.get("content", [])
            if not isinstance(content, list):
                continue
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_result":
                    continue
                cid = part.get("tool_use_id")
                if not isinstance(cid, str) or cid not in pending_calls:
                    raise Refused("claude tool_result references unknown tool_use_id")
                name, idx = pending_calls.pop(cid)
                is_err = part.get("is_error")
                if is_err is not None and not isinstance(is_err, bool):
                    raise Refused("claude tool_result has invalid is_error flag")
                tools.append({
                    "name": name,
                    "state": "ERROR" if is_err else "DONE",
                    "step": idx,
                })

    if pending_calls:
        unfinished = ", ".join(
            f"{_safe_display_token(name)}:ACTIVE" for name, _ in pending_calls.values()
        )
        raise Refused(f"claude tool call(s) never finished: {unfinished}")

    if not models:
        raise Refused("claude stream contains no real served model")
    if len(models) != 1:
        raise Refused("claude stream reported multiple served models")
    served_model = f"claude/{next(iter(models))}"

    return {
        "init": init,
        "result": result,
        "session_id": session_id,
        "model": served_model,
        "tools": tools,
    }


def stream_violations(tools: list[dict[str, Any]], *, allow_network: bool) -> list[str]:
    allowed = READ_ONLY_TOOLS | (NETWORK_TOOLS if allow_network else frozenset())
    problems: list[str] = []
    for tool in tools:
        name = tool["name"]
        if name not in KNOWN_TOOLS:
            shown = (
                repr(name)
                if isinstance(name, str) and _SAFE_TOKEN_RE.fullmatch(name)
                else "<unrecognised>"
            )
            problems.append(f"unknown tool {shown} (failing closed)")
        elif tool["state"] == "DONE" and name not in allowed:
            problems.append(
                f"{name}: {EGRESS_TOOLS.get(name, 'a non-read tool completed')}"
            )
    return problems


def _process_group_alive(pgid: int) -> bool:
    if hasattr(os, "killpg"):
        try:
            os.killpg(pgid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    return False


def _signal_process_group(proc: subprocess.Popen[bytes], sig: int) -> None:
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, sig)
            return
        except ProcessLookupError:
            return
        except PermissionError:
            pass
    try:
        proc.send_signal(sig)
    except ProcessLookupError:
        pass


def _drain_pipes(
    sel: selectors.BaseSelector,
    stdout_chunks: list[bytes],
    stderr_chunks: list[bytes],
    *,
    timeout: float,
    proc: subprocess.Popen[bytes] | None = None,
    stop_when_group_dead: bool = False,
) -> None:
    deadline = time.monotonic() + max(0.0, timeout)
    while sel.get_map():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        events = sel.select(timeout=min(0.05, remaining))
        if not events:
            if proc is not None and proc.poll() is not None:
                if not stop_when_group_dead or not _process_group_alive(proc.pid):
                    break
            continue
        for key, _ in events:
            fd = key.fileobj.fileno() if hasattr(key.fileobj, "fileno") else int(key.fileobj)
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            except OSError:
                chunk = b""
            if not chunk:
                sel.unregister(key.fileobj)
                continue
            if key.data == "stdout":
                stdout_chunks.append(chunk)
            else:
                stderr_chunks.append(chunk)


def _wait_group_exit(proc: subprocess.Popen[bytes], timeout: float) -> None:
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if proc.poll() is None:
            try:
                proc.wait(timeout=min(0.05, max(0.0, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                pass
        if proc.poll() is not None and not _process_group_alive(proc.pid):
            return
        if proc.poll() is not None:
            time.sleep(min(0.02, max(0.0, deadline - time.monotonic())))


def _stop_and_drain(
    proc: subprocess.Popen[bytes],
    sel: selectors.BaseSelector,
    stdout_chunks: list[bytes],
    stderr_chunks: list[bytes],
) -> None:
    if proc.poll() is None or _process_group_alive(proc.pid):
        _signal_process_group(proc, signal.SIGTERM)
        stop_deadline = time.monotonic() + _STOP_GRACE_SECONDS
        _drain_pipes(
            sel, stdout_chunks, stderr_chunks,
            timeout=_STOP_GRACE_SECONDS, proc=proc, stop_when_group_dead=True,
        )
        wait_left = max(0.0, stop_deadline - time.monotonic())
        if wait_left > 0 and (proc.poll() is None or _process_group_alive(proc.pid)):
            _wait_group_exit(proc, wait_left)
    if proc.poll() is None or _process_group_alive(proc.pid):
        _signal_process_group(proc, signal.SIGKILL)
        _drain_pipes(
            sel, stdout_chunks, stderr_chunks,
            timeout=_STOP_GRACE_SECONDS, proc=proc, stop_when_group_dead=True,
        )
        _wait_group_exit(proc, _STOP_GRACE_SECONDS)
    if proc.poll() is None:
        _signal_process_group(proc, signal.SIGKILL)
        proc.wait(timeout=_STOP_GRACE_SECONDS)
    _drain_pipes(sel, stdout_chunks, stderr_chunks, timeout=0.2, proc=proc)


def _force_kill_group(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None or _process_group_alive(proc.pid):
        _signal_process_group(proc, signal.SIGTERM)
        _wait_group_exit(proc, 0.2)
    if proc.poll() is None or _process_group_alive(proc.pid):
        _signal_process_group(proc, signal.SIGKILL)
        _wait_group_exit(proc, _STOP_GRACE_SECONDS)
    if proc.poll() is None:
        try:
            proc.wait(timeout=_STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass


def _egress_note(
    egress_tools: list[str],
    *,
    allow_network: bool,
    already_disclosed: bool = False,
) -> str:
    if allow_network or already_disclosed or not egress_tools:
        return ""
    notes = [f"also {name}: {EGRESS_TOOLS[name]}" for name in egress_tools if name in EGRESS_TOOLS]
    return ("; " + "; ".join(notes)) if notes else ""


def parse_timeout(raw: object) -> int:
    """Parse and bound a CLI/API timeout value into positive integer seconds."""
    if isinstance(raw, bool):
        raise Refused("timeout must be a finite positive integer")
    if isinstance(raw, int):
        _validate_timeout(raw)
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            raise Refused("timeout must be a finite positive integer")
        try:
            parsed = int(stripped)
        except ValueError:
            raise Refused("timeout must be a finite positive integer") from None
        _validate_timeout(parsed)
        return parsed
    raise Refused("timeout must be a finite positive integer")


def _validate_timeout(timeout: object, *, maximum: float = MAX_TIMEOUT_SECONDS) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise Refused("timeout must be a finite positive number")
    try:
        value = float(timeout)
    except OverflowError:
        raise Refused(f"timeout exceeds maximum ({int(maximum)}s)") from None
    if not math.isfinite(value) or value <= 0 or value > maximum:
        raise Refused(f"timeout must be between 1 and {int(maximum)} seconds")
    return value


def _run_claude_process(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    allow_network: bool,
) -> tuple[subprocess.CompletedProcess[str], str | None, bool, str]:
    """Run claude streaming stdout/stderr with process-group cleanup and strict UTF-8."""
    timeout_s = _validate_timeout(timeout, maximum=MAX_TIMEOUT_SECONDS + 60)
    sel: selectors.BaseSelector | None = None
    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    stderr_pending = ""
    early_auth_refusal: str | None = None
    timed_out = False
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise Refused(
            f"claude not found ({argv[0]}); Claude Code is unavailable here"
        ) from None
    try:
        if proc.stdout is None or proc.stderr is None:
            raise RuntimeError("subprocess pipes were not created")
        sel = selectors.DefaultSelector()
        deadline = time.monotonic() + timeout_s
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)
        sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            events = sel.select(timeout=min(0.2, remaining))
            if not events:
                if proc.poll() is not None:
                    _drain_pipes(sel, stdout_chunks, stderr_chunks, timeout=0.2, proc=proc)
                    break
                continue
            for key, _ in events:
                fd = key.fileobj.fileno() if hasattr(key.fileobj, "fileno") else int(key.fileobj)
                try:
                    chunk = os.read(fd, 65536)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                if key.data == "stdout":
                    stdout_chunks.append(chunk)
                    continue
                stderr_chunks.append(chunk)
                stderr_pending += stderr_decoder.decode(chunk)
                while "\n" in stderr_pending:
                    line, stderr_pending = stderr_pending.split("\n", 1)
                    early_auth_refusal = _classify_auth_prompt(line)
                    if early_auth_refusal is not None:
                        break
                if early_auth_refusal is None and stderr_pending:
                    early_auth_refusal = _classify_auth_prompt(stderr_pending)
                    if len(stderr_pending) > 4096:
                        stderr_pending = stderr_pending[-1024:]
                if early_auth_refusal is not None:
                    break
            if early_auth_refusal is not None:
                break
        if early_auth_refusal is None:
            tail = stderr_pending + stderr_decoder.decode(b"", final=True)
            if tail:
                early_auth_refusal = _classify_auth_prompt(tail)
        if timed_out or early_auth_refusal is not None:
            _stop_and_drain(proc, sel, stdout_chunks, stderr_chunks)
        else:
            remaining = max(0.0, deadline - time.monotonic())
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                timed_out = True
                _stop_and_drain(proc, sel, stdout_chunks, stderr_chunks)
            else:
                if _process_group_alive(proc.pid):
                    _stop_and_drain(proc, sel, stdout_chunks, stderr_chunks)
    finally:
        try:
            _force_kill_group(proc)
        finally:
            if sel is not None:
                sel.close()
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

    stdout_raw = b"".join(stdout_chunks)
    stdout_egress = stdout_raw.decode("utf-8", errors="replace")
    stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
    if timed_out:
        egress = observed_egress(stdout_egress)
        note = _egress_note(egress, allow_network=allow_network)
        raise Refused(
            "claude did not finish within the time limit" + note,
            egress_disclosed=bool(note),
        )
    stdout_invalid_utf8 = False
    try:
        stdout_text = stdout_raw.decode("utf-8")
    except UnicodeDecodeError:
        stdout_invalid_utf8 = True
        stdout_text = stdout_egress
    returncode = proc.returncode if proc.returncode is not None else -1
    completed = subprocess.CompletedProcess(argv, returncode, stdout_text, stderr_text)
    return completed, early_auth_refusal, stdout_invalid_utf8, stdout_egress


def _build_argv(
    plan: Plan,
    claude: str,
    prompt: str,
    *,
    session_id: str | None,
) -> list[str]:
    argv = [claude, "-p", prompt, "--output-format", "stream-json", "--verbose"]
    if plan.model:
        argv += ["--model", plan.model]
    if "tools" in plan.layers:
        allowed = sorted(READ_ONLY_TOOLS | (NETWORK_TOOLS if plan.network else frozenset()))
        disallowed = list(DISALLOWED_TOOLS_BASE)
        if not plan.network:
            disallowed += sorted(NETWORK_TOOLS)
        argv += [
            "--tools", ",".join(allowed),
            "--disallowed-tools", ",".join(disallowed),
            "--permission-mode", "dontAsk",
            "--permission-prompts", "none",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-chrome",
        ]
    if "restricted" in plan.layers:
        argv += ["--restricted", "--safe-mode"]
    if plan.command == "ask":
        argv.append("--no-session-persistence")
    elif session_id is not None:
        argv += ["--session-id", session_id]
    return argv


def run(plan: Plan, parent_env: dict[str, str] | None = None) -> RunResult:
    if plan.command not in ("ask", "code-review"):
        raise Refused(f"unknown command {plan.command!r}")
    if plan.command == "code-review" and plan.network:
        raise Refused("code-review does not allow --network")
    _validate_timeout(plan.timeout)
    env = child_env(dict(os.environ if parent_env is None else parent_env))
    claude = resolve_claude(plan.claude, env)
    root = repo_root(plan.root)
    parent = scratch_parent(root)
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
    before = source_fingerprint(root)
    if before["head"] != head:
        raise Refused("HEAD moved while the run was being prepared")
    if plan.command == "code-review" and before["dirty"]:
        raise Refused(
            "the checkout has uncommitted or untracked changes; commit them first "
            "(only committed content is reviewed)"
        )
    prompt, extra = build_prompt(Plan(**{**plan.__dict__, "root": root}), head)
    seen: dict[str, str] = {}
    try:
        return _launch_and_judge(plan, claude, env, parent, root, head, before, prompt, extra, seen)
    except (Refused, OSError) as failure:
        if "stdout" not in seen:
            raise
        egress = observed_egress(seen["stdout"])
        already_disclosed = isinstance(failure, Refused) and failure.egress_disclosed
        message = str(failure) if isinstance(failure, Refused) else f"failed after claude run: {failure}"
        note = _egress_note(egress, allow_network=plan.network, already_disclosed=already_disclosed)
        raise Refused(message + note, egress_disclosed=already_disclosed or bool(note)) from None


def _launch_and_judge(
    plan: Plan,
    claude: str,
    env: dict[str, str],
    parent: Path,
    root: Path,
    head: str,
    before: dict[str, Any],
    prompt: str,
    extra: dict[str, bytes],
    seen: dict[str, str],
) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="claude-run-", dir=parent) as scratch:
        scratch_path = Path(scratch)
        os.chmod(scratch_path, 0o700)
        version = check_version(claude, env, scratch_path)
        auth_info = check_login(claude, env, scratch_path)
        workspace = scratch_path / "workspace"
        workspace.mkdir()
        requested_session_id = str(uuid.uuid4()) if plan.command == "code-review" else None
        try:
            omitted = materialize_snapshot(
                root, workspace, "snapshot" in plan.layers, extra, head,
            )
            if omitted:
                prompt += (
                    "\nNot in the workspace (committed symlinks and submodules are "
                    "never copied): " + ", ".join(omitted) + "\n"
                )
            snap_before = tree_fingerprint(workspace)
            argv = _build_argv(plan, claude, prompt, session_id=requested_session_id)
            proc, early_auth_refusal, stdout_invalid_utf8, stdout_egress = _run_claude_process(
                argv,
                cwd=workspace,
                env=env,
                timeout=plan.timeout + 60,
                allow_network=plan.network,
            )
            seen["stdout"] = stdout_egress
            snap_after = tree_fingerprint(workspace)
        finally:
            try:
                real_dir = stat.S_ISDIR(os.lstat(workspace).st_mode)
            except OSError:
                real_dir = False
            if real_dir:
                for dirpath, _dirs, _files in os.walk(workspace, followlinks=False):
                    os.chmod(dirpath, 0o700, follow_symlinks=False)
    return _judge(
        plan,
        proc,
        root,
        head,
        before,
        snap_before,
        snap_after,
        version,
        extra,
        omitted,
        requested_session_id=requested_session_id,
        projects_dir=auth_info["projects_dir"],
        early_auth_refusal=early_auth_refusal,
        stdout_invalid_utf8=stdout_invalid_utf8,
    )


def _judge(
    plan: Plan,
    proc: subprocess.CompletedProcess[str],
    root: Path,
    head: str,
    before: dict[str, Any],
    snap_before: str,
    snap_after: str,
    version: str,
    extra: dict[str, bytes],
    omitted: list[str],
    *,
    requested_session_id: str | None,
    projects_dir: str | None,
    early_auth_refusal: str | None,
    stdout_invalid_utf8: bool,
) -> RunResult:
    after = source_fingerprint(root)
    problems: list[str] = []
    if "observation" in plan.layers:
        if after != before:
            problems.append("the source checkout changed during the run")
        if snap_after != snap_before:
            problems.append("the read-only snapshot changed during the run")
    suffix = "; " + "; ".join(problems) if problems else ""
    if early_auth_refusal is not None:
        raise Refused(early_auth_refusal + suffix)
    stream_diag = _classify_stream_auth_or_quota(proc.stdout)
    if proc.returncode != 0:
        auth_or_quota = _classify_auth_or_quota(proc.stderr) or stream_diag
        if auth_or_quota is not None:
            raise Refused(auth_or_quota + suffix)
        diagnostic = _classify_stderr(proc.stderr)
        if diagnostic is not None:
            base_msg = f"claude exited {proc.returncode} ({diagnostic})"
        else:
            base_msg = f"claude exited {proc.returncode} (raw stderr omitted)"
        raise Refused(base_msg + suffix)
    if stream_diag is not None:
        raise Refused(stream_diag + suffix)
    if stdout_invalid_utf8:
        raise Refused("claude stream is not valid UTF-8" + suffix)

    facts = parse_stream(proc.stdout, expected_session_id=requested_session_id)
    egress_disclosed = False
    if "stream" in plan.layers:
        violations = stream_violations(facts["tools"], allow_network=plan.network)
        egress_disclosed = not plan.network and any(
            t["name"] in NETWORK_TOOLS and t["state"] == "DONE" for t in facts["tools"]
        )
        problems.extend(violations)
    if problems:
        seen_tools = ", ".join(
            f"{_safe_display_token(t['name'])}:{t['state']}" for t in facts["tools"]
        ) or "none"
        raise Refused(
            "; ".join(problems) + f" [tools seen: {seen_tools}]",
            egress_disclosed=egress_disclosed,
        )

    result = facts["result"]
    if result.get("is_error") is True:
        diag = _classify_auth_or_quota(result.get("result")) or _classify_auth_or_quota(
            result.get("error")
        )
        if diag is not None:
            raise Refused(diag)
        subtype = result.get("subtype")
        if isinstance(subtype, str) and subtype in KNOWN_RESULT_SUBTYPES:
            raise Refused(f"claude result error ({subtype})")
        raise Refused("claude result reported an error")
    subtype = result.get("subtype")
    if subtype != "success":
        if isinstance(subtype, str) and subtype in KNOWN_RESULT_SUBTYPES:
            raise Refused(f"claude result subtype {subtype!r}")
        raise Refused("claude result subtype is invalid or unrecognised")
    answer = result.get("result")
    if not isinstance(answer, str) or not answer.strip():
        raise Refused("claude reported success with an empty answer")

    packet: dict[str, Any] = {
        "schema": PACKET_SCHEMA,
        "command": plan.command,
        "cli_version": version,
        "session_id": facts["session_id"],
        "claude_projects_dir": projects_dir if plan.command == "code-review" else None,
        "model": facts["model"],
        "provenance": "session-persisted" if plan.command == "code-review" else "stream-verified",
        "network": plan.network,
        "read_only_layers": sorted(plan.layers),
        "answer": answer,
        "tools": facts["tools"],
        "usage": result.get("usage"),
        "source": {
            "root": str(root),
            "head": head,
            "base": plan.base if plan.command == "code-review" else None,
            "patch_sha256": (
                hashlib.sha256(extra[f"{INPUT_DIR}/patch.diff"]).hexdigest() if extra else None
            ),
            "omitted": omitted,
        },
    }
    return RunResult(packet=packet, stderr=proc.stderr)


def check_output(output: Path, root: Path) -> tuple[Path, str]:
    """Resolve packet parent directory and filename; refuse paths inside checkout or git metadata."""
    output = output.expanduser().absolute()
    name = output.name
    if not name or name in (".", ".."):
        raise Refused(f"--output {output} names no file")
    protected = _protected_dirs(root)
    parent = output.parent
    _check_safe_path(parent, protected, f"--output {output}")
    resolved_parent = parent.resolve()
    if not resolved_parent.is_dir():
        raise Refused(f"--output parent directory does not exist: {resolved_parent}")
    target = resolved_parent / name
    if target.is_symlink() or target.exists():
        raise Refused(f"--output {output} already exists")
    return resolved_parent, name


def write_packet(packet: dict[str, Any], output: Path, root: Path) -> Path:
    parent, name = check_output(output, root)
    dir_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
            dir_fd=dir_fd,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(packet, handle, indent=2)
            handle.write("\n")
    finally:
        os.close(dir_fd)
    return parent / name


def validate_packet(packet: object) -> None:
    if not isinstance(packet, dict) or packet.get("schema") != PACKET_SCHEMA:
        raise Refused("not a claude-run packet")
    if packet.get("command") not in ("ask", "code-review"):
        raise Refused("invalid claude-run packet command")
    model = packet.get("model")
    if not isinstance(model, str) or not model.startswith("claude/") or len(model) <= len("claude/"):
        raise Refused("claude-run packet must carry a verified claude/<model> identity")
    if not isinstance(packet.get("cli_version"), str) or not packet["cli_version"].strip():
        raise Refused("claude-run packet missing cli_version")
    if not isinstance(packet.get("session_id"), str) or not packet["session_id"].strip():
        raise Refused("claude-run packet missing session_id")
    if not isinstance(packet.get("answer"), str) or not packet["answer"].strip():
        raise Refused("claude-run packet missing answer")
    layers = packet.get("read_only_layers")
    if not isinstance(layers, list) or set(layers) != ALL_LAYERS:
        raise Refused("claude-run packet missing full read_only_layers proof")
    if not isinstance(packet.get("tools"), list):
        raise Refused("claude-run packet missing tools list")
    if not isinstance(packet.get("source"), dict):
        raise Refused("claude-run packet missing source metadata")
