"""Claude Code runtime-evidence adapter behind lib/counter_model/ (#1929)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .adapter import (
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
    bare_model,
    select_one,
    snapshot_json_object,
)


def default_claude_projects_dir() -> Path:
    return Path.home() / ".claude" / "projects"


def load_bound_claude_packet(
    packet_path: Path,
    *,
    role: str,
    expected_session_id: str | None = None,
    expected_head: str | None = None,
    expected_patch_sha256: str | None = None,
    expected_projects_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read, validate, and cross-check a Claude code-review packet (claude-run/1; #2230)."""
    if role != "reviewer":
        raise EvidenceRefused("Claude run packet binding is supported only for the reviewer role")
    source, packet = snapshot_json_object(packet_path, label="Claude run packet")
    try:
        import lib.claude_run as claude_run
    except ImportError as exc:
        raise EvidenceUnknown(f"Claude packet validator unavailable: {exc}") from exc

    try:
        claude_run.validate_packet(packet)
    except claude_run.Refused as exc:
        raise EvidenceRefused(f"invalid Claude run packet: {exc}") from exc

    if packet.get("command") != "code-review" or packet.get("provenance") != "session-persisted":
        raise EvidenceRefused(
            "Claude reviewer packet must be a session-persisted code-review packet"
        )

    session_id = str(packet["session_id"]).strip()
    if (
        not session_id
        or session_id != packet["session_id"]
        or "\x00" in session_id
        or "/" in session_id
        or "\\" in session_id
        or ".." in session_id
    ):
        raise EvidenceRefused(f"invalid Claude packet session_id {packet.get('session_id')!r}")

    if expected_session_id is not None and expected_session_id.strip() != session_id:
        raise EvidenceRefused(
            f"Claude packet session_id {session_id!r} disagrees with selector {expected_session_id!r}"
        )

    pkt_source = packet.get("source") or {}
    if expected_head is not None:
        packet_head = pkt_source.get("head")
        if packet_head != expected_head:
            raise EvidenceRefused(
                f"Claude packet source.head {packet_head!r} disagrees with reviewed head {expected_head!r}"
            )

    if expected_patch_sha256 is not None:
        packet_patch_sha = pkt_source.get("patch_sha256")
        if packet_patch_sha != expected_patch_sha256:
            raise EvidenceRefused(
                f"Claude packet source.patch_sha256 {packet_patch_sha!r} disagrees with "
                f"reviewed patch {expected_patch_sha256!r}"
            )

    projects_dir_raw = str(packet["claude_projects_dir"]).strip()
    projects_dir = Path(projects_dir_raw)
    if expected_projects_dir is not None and Path(expected_projects_dir).resolve() != projects_dir.resolve():
        raise EvidenceRefused(
            f"Claude packet claude_projects_dir {projects_dir_raw!r} disagrees with "
            f"trusted projects root {str(expected_projects_dir)!r}"
        )

    cli_version = str(packet["cli_version"]).strip()
    model = str(packet["model"]).strip()
    return source, {
        "session_id": session_id,
        "cli_version": cli_version,
        "model": model,
        "claude_projects_dir": projects_dir,
        "packet": packet,
    }


def eligible_assistant_model(record: object) -> str | None:
    """The model an assistant-message record declares as its OWN identity (#1109)."""
    if not isinstance(record, dict) or record.get("type") != "assistant":
        return None
    if record.get("isSidechain") is True:
        return None
    message = record.get("message")
    if not isinstance(message, dict):
        return None
    model = message.get("model")
    return model if isinstance(model, str) else None


def is_harness_synthesised(record: dict[str, Any]) -> bool:
    """Whether Claude Code wrote this assistant record itself, with no model run (#1615)."""
    message = record.get("message")
    if eligible_assistant_model(record) != "<synthetic>" or not isinstance(message, dict):
        return False
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return False
    if any(type(usage.get(key)) is not int for key in ("input_tokens", "output_tokens")):
        return False

    def all_zero(value: object) -> bool:
        if isinstance(value, dict):
            return all(all_zero(v) for v in value.values())
        if isinstance(value, list):
            return all(all_zero(v) for v in value)
        if isinstance(value, bool) or value is None or isinstance(value, str):
            return True
        if isinstance(value, (int, float)):
            return value == 0
        return False

    return all_zero(usage)


def derive_implementer_from_session(
    session_id: str, projects_dir: Path
) -> tuple[str | None, str | None]:
    """Derive the latest real model from an implementing Claude session (skipped path)."""
    try:
        matches = sorted(
            path
            for path in projects_dir.rglob("*.jsonl")
            if path.stem == session_id and path.is_file()
        )
    except OSError as exc:
        return None, f"cannot search Claude projects directory {projects_dir}: {exc}"
    if not matches:
        return None, (
            f"no transcript matching session_id {session_id!r} under Claude "
            f"projects directory {projects_dir}"
        )
    if len(matches) > 1:
        return None, (
            f"multiple transcripts matching session_id {session_id!r} under Claude "
            f"projects directory {projects_dir}"
        )

    transcript = matches[0]
    try:
        transcript_text = transcript.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return None, f"cannot read matching transcript {transcript}: {exc}"
    records = 0
    unparseable = 0
    eligible = 0
    model = None
    for line in transcript_text.split("\n"):
        if not line.strip():
            continue
        records += 1
        try:
            record = json.loads(line)
        except ValueError:
            unparseable += 1
            continue
        declared = eligible_assistant_model(record)
        if declared is None:
            continue
        eligible += 1
        value = declared.strip()
        if value and not value.startswith("<"):
            model = bare_model(value)
    if model is None:
        return None, (
            f"matching transcript {transcript} contains no real-shaped model entry "
            f"(read {records} record(s); {unparseable} unparseable; "
            f"{eligible} eligible assistant message(s) with a declared model). "
            f"An implementer is taken only from an assistant message's own "
            f"'message.model'; nested tool arguments cannot supply one."
        )
    return f"claude/{model}", None


def _claude_eligible_model_record(record: dict[str, Any]) -> bool:
    """Match #1109/#1615 eligibility: skip sidechain and zero-token <synthetic> error stubs only."""
    return record.get("isSidechain") is not True and not is_harness_synthesised(record)


class ClaudeAdapter:
    """RuntimeEvidenceAdapter for Claude Code JSONL transcripts."""

    runtime = "claude"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"session_id"})
    required_evidence_keys = ("session_id",)
    evidence_pointer_key = "transcript"
    model_record_rules = (
        ModelRecordRule(
            record_type="assistant",
            field_path=("message", "model"),
            record_filter=_claude_eligible_model_record,
        ),
    )

    def derive(self, request: AdapterRequest) -> AdapterResult:
        session_id = request.selector_value
        if not isinstance(session_id, str) or not session_id.strip():
            raise EvidenceUnknown("Claude evidence requires a non-empty session_id")

        trusted_root = Path(request.options.get("claude_projects_dir") or default_claude_projects_dir())
        pre_sources = list(request.pre_sources)
        pre_observed_paths = list(request.pre_observed_paths)
        packet_bound: dict[str, Any] | None = None
        packet_source: dict[str, Any] | None = None
        packet_path: Path | None = None
        packet_opt = request.options.get("claude_packet")
        if packet_opt is not None:
            packet_path = Path(packet_opt)
            preloaded = request.options.get("_preloaded_packet")
            if isinstance(preloaded, tuple) and len(preloaded) == 2:
                packet_source, packet_bound = preloaded
                if packet_bound.get("session_id") != session_id:
                    raise EvidenceRefused(
                        f"Claude packet session_id {packet_bound.get('session_id')!r} "
                        f"disagrees with selector {session_id!r}"
                    )
                if Path(packet_bound["claude_projects_dir"]).resolve() != trusted_root.resolve():
                    raise EvidenceRefused(
                        f"Claude packet claude_projects_dir {str(packet_bound['claude_projects_dir'])!r} "
                        f"disagrees with trusted projects root {str(trusted_root)!r}"
                    )
            else:
                packet_source, packet_bound = load_bound_claude_packet(
                    packet_path,
                    role=request.role,
                    expected_session_id=session_id,
                    expected_head=request.options.get("expected_head"),
                    expected_patch_sha256=request.options.get("expected_patch_sha256"),
                    expected_projects_dir=trusted_root,
                )

        # Always search the trusted projects root established independently of packet contents (#2230).
        root = trusted_root
        path = select_one(
            [p for p in Path(root).rglob("*.jsonl") if p.stem == session_id],
            f"Claude transcript for {session_id!r}",
        )
        source, records, _ = request.snapshot_fn(path, Path(root))
        if packet_bound is not None and packet_source is not None and packet_path is not None:
            if packet_path.resolve() == path.resolve() or packet_source["path"] == source["path"]:
                raise EvidenceRefused("Claude run packet must be distinct from the transcript file")
            pre_sources.append(packet_source)
            pre_observed_paths.append(packet_path)

        sources = (*pre_sources, source)
        observed_paths = (*pre_observed_paths, path)
        models: set[str] = set()
        for record in records:
            if record.get("type") != "assistant":
                continue
            if is_harness_synthesised(record):
                continue
            model = eligible_assistant_model(record)
            if model is None or not model.strip() or model.strip().startswith("<"):
                raise EvidenceUnknown(
                    "contains no real-shaped model entry; nested tool arguments cannot supply one "
                    f"(read {len(records)} record(s); 0 unparseable; "
                    f"{sum(r.get('type') == 'assistant' for r in records)} eligible; "
                    f"unresolved assistant turn declared model {model!r}, and an unresolved "
                    "turn is refused rather than dropped)"
                )
            models.add(bare_model(model.strip()))
        if not models or (request.role == "reviewer" and len(models) != 1):
            raise EvidenceUnknown(
                "contains no real-shaped model entry or has ambiguous reviewer models "
                f"(read {len(records)} record(s); 0 unparseable; "
                f"{sum(r.get('type') == 'assistant' for r in records)} eligible)"
            )
        identities = tuple(f"claude/{model}" for model in sorted(models))
        if packet_bound is not None:
            pkt_model = bare_model(str(packet_bound["model"]).removeprefix("claude/"))
            tr_model = bare_model(identities[0].removeprefix("claude/"))
            if pkt_model != tr_model:
                raise EvidenceRefused(
                    f"Claude packet model {packet_bound['model']!r} disagrees with "
                    f"transcript model {identities[0]!r}"
                )
        evidence: dict[str, Any] = {"session_id": session_id, "transcript": source["path"]}
        if packet_bound is not None and packet_source is not None:
            evidence["run_packet"] = packet_source["path"]
            evidence["cli_version"] = packet_bound["cli_version"]
        return AdapterResult(
            runtime=self.runtime,
            kind=request.selector_kind,
            models=identities,
            evidence=evidence,
            records=records,
            sources=sources,
            observed_paths=observed_paths,
        )

    def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
        inputs: list[tuple[int, str]] = []
        for index, r in enumerate(records):
            if r.get("type") != "user":
                continue
            message = r.get("message", {})
            if not isinstance(message, dict):
                raise EvidenceUnknown("malformed Claude user record: message must be an object")
            if message.get("role") != "user":
                continue
            content = message.get("content", [])
            if isinstance(content, str):
                inputs.append((index, content))
            elif isinstance(content, list):
                text = "".join(
                    c["text"]
                    for c in content
                    if isinstance(c, dict)
                    and c.get("type") in ("input_text", "text")
                    and isinstance(c.get("text"), str)
                )
                inputs.append((index, text))
            elif content is not None:
                raise EvidenceUnknown("malformed Claude user record: content must be string or list")
        return inputs

    def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
        commands: list[tuple[str, str]] = []
        calls: dict[str, str] = {}

        def remember(call_id: object, command: object) -> None:
            if not isinstance(call_id, str) or not call_id.strip():
                raise EvidenceUnknown("runtime command requires a nonempty call id")
            if not isinstance(command, str):
                raise EvidenceUnknown("runtime command requires string command text")
            if call_id in calls:
                raise EvidenceUnknown("ambiguous duplicate pending runtime command id")
            calls[call_id] = command

        for r in records:
            message = r.get("message", {})
            if not isinstance(message, dict):
                raise EvidenceUnknown("malformed Claude record: message must be an object")
            content_list = message.get("content", [])
            if not isinstance(content_list, list):
                continue
            for part in content_list:
                if not isinstance(part, dict):
                    continue
                if (
                    r.get("type") == "assistant"
                    and part.get("type") == "tool_use"
                    and part.get("name") in ("Bash", "run_shell_command")
                ):
                    tool_input = part.get("input", {})
                    if not isinstance(tool_input, dict):
                        raise EvidenceUnknown("malformed Claude tool_use input: expected object")
                    remember(part.get("id"), tool_input.get("command"))
                elif (
                    r.get("type") == "user"
                    and part.get("type") == "tool_result"
                    and part.get("tool_use_id") in calls
                ):
                    command = calls.pop(part["tool_use_id"])
                    content = part.get("content")
                    if not part.get("is_error") and isinstance(content, str):
                        commands.append((command, content))
        return commands

    def review_report_text(self, record: dict[str, Any]) -> str:
        if record.get("type") != "assistant":
            return ""
        message = record.get("message", {})
        if not isinstance(message, dict):
            raise EvidenceUnknown("malformed Claude assistant record: message must be an object")
        content = message.get("content", [])
        if not isinstance(content, list):
            return ""
        return "".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and isinstance(part.get("text"), str)
            and part.get("type") in ("text", "output_text")
        )
