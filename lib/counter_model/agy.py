"""Antigravity (AGY) native transcript runtime-evidence adapter (#1886).

Reads native `agy` JSONL transcripts (`transcript_full.jsonl` preferred, falling
back to `transcript.jsonl`) from `<brain>/<conversation-id>/.system_generated/logs/`
or an explicit transcript file path, deriving served model identities solely from
`PLANNER_RESPONSE` records (`source` in `{None, "MODEL"}`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .adapter import (
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
    bare_model,
)

_COMMAND_OUTPUT_MARKER = "Command exited with code 0.\n\nCommand output:\n"
_TRUNCATED_PREVIEW_PREFIX = "The tool's output was truncated"


def default_agy_brain_dir() -> Path:
    """Default root holding native AGY conversation directories."""
    override = os.environ.get("AGY_BRAIN_DIR", "").strip()
    if override:
        return Path(override)
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if app_data:
        return Path(app_data) / "brain"
    return Path.home() / ".gemini" / "antigravity-cli" / "brain"


def _agy_eligible_model_record(record: dict[str, Any]) -> bool:
    """Only model-sourced PLANNER_RESPONSE records establish served AGY models."""
    return record.get("type") == "PLANNER_RESPONSE" and record.get("source") in (None, "MODEL")


def _validate_conversation_id(conversation_id: object) -> str:
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise EvidenceUnknown("AGY evidence requires a non-empty conversation id")
    if conversation_id != conversation_id.strip():
        raise EvidenceRefused(
            f"invalid AGY conversation id {conversation_id!r}: leading or trailing whitespace is not allowed"
        )
    if (
        "\x00" in conversation_id
        or "/" in conversation_id
        or "\\" in conversation_id
        or ".." in conversation_id
        or conversation_id == "."
    ):
        raise EvidenceRefused(
            f"invalid AGY conversation id {conversation_id!r}: path separators and traversal are refused"
        )
    return conversation_id


def _resolve_conversation_transcript(brain_dir: Path, conversation_id: str) -> tuple[Path, Path]:
    """Resolve `<brain>/<id>/.system_generated/logs/transcript_full.jsonl` (or `transcript.jsonl`) safely."""
    conv_id = _validate_conversation_id(conversation_id)
    if not brain_dir.is_dir():
        raise EvidenceUnknown(f"AGY brain directory not found: {brain_dir}")
    brain_root = brain_dir.resolve()
    conv_raw = brain_root / conv_id
    if conv_raw.is_symlink():
        raise EvidenceRefused(f"AGY conversation directory {conv_id!r} must not be a symlink")
    conv_dir = conv_raw.resolve()
    if not conv_dir.is_relative_to(brain_root):
        raise EvidenceRefused(f"AGY conversation directory {conv_id!r} escapes brain root")
    if not conv_dir.is_dir():
        raise EvidenceUnknown(f"AGY conversation {conv_id!r} not found under {brain_root}")

    sys_gen = conv_dir / ".system_generated"
    logs_dir = sys_gen / "logs"
    for subdir in (sys_gen, logs_dir):
        if subdir.is_symlink():
            raise EvidenceRefused(f"AGY log directory {subdir.name!r} must not be a symlink")
    if not logs_dir.is_dir():
        raise EvidenceUnknown(f"AGY conversation {conv_id!r} has no .system_generated/logs directory")

    for filename in ("transcript_full.jsonl", "transcript.jsonl"):
        candidate = logs_dir / filename
        if candidate.is_symlink():
            raise EvidenceRefused(f"AGY transcript {filename!r} must not be a symlink")
        if candidate.is_file():
            resolved = candidate.resolve()
            if not resolved.is_relative_to(brain_root):
                raise EvidenceRefused(f"AGY transcript {filename!r} escapes brain root")
            return resolved, brain_root

    raise EvidenceUnknown(
        f"no AGY transcript_full.jsonl or transcript.jsonl found for conversation {conv_id!r}"
    )


def _has_truncated_field(record: dict[str, Any], field_name: str) -> bool:
    truncated = record.get("truncated_fields")
    if truncated is None:
        return False
    if not isinstance(truncated, list):
        raise EvidenceUnknown("malformed AGY record: truncated_fields must be a list")
    return field_name in truncated


def _parse_agy_command_output(content: object) -> str | None:
    """Extract verified exit-0 command output from a native AGY GENERIC result envelope."""
    if not isinstance(content, str):
        return None
    normalized = content.replace("\r\n", "\n")
    if _TRUNCATED_PREVIEW_PREFIX in normalized:
        return None
    marker_idx = normalized.find(_COMMAND_OUTPUT_MARKER)
    if marker_idx == -1:
        return None
    prefix = normalized[:marker_idx]
    if prefix and not prefix.endswith("\n"):
        return None
    return normalized[marker_idx + len(_COMMAND_OUTPUT_MARKER):]


class AgyAdapter:
    """RuntimeEvidenceAdapter for native Antigravity (AGY) JSONL transcripts."""

    runtime = "agy"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"agy_conversation_id", "agy_transcript"})
    path_selector_kinds = frozenset({"agy_transcript"})
    required_evidence_keys = ("transcript",)
    evidence_pointer_key = "transcript"
    model_record_rules = (
        ModelRecordRule(
            record_type="PLANNER_RESPONSE",
            field_path=("model",),
            record_filter=_agy_eligible_model_record,
        ),
    )

    def derive(self, request: AdapterRequest) -> AdapterResult:
        kind = request.selector_kind
        value = request.selector_value
        conv_id: str | None = None
        if kind == "agy_transcript":
            if isinstance(value, str) and not value.strip():
                raise EvidenceUnknown("AGY transcript path must be non-empty")
            path = Path(value)
            if not path.is_file():
                raise EvidenceUnknown(f"AGY transcript file not found: {path}")
            source, records, _ = request.snapshot_fn(path, None)
        elif kind == "agy_conversation_id":
            conv_id = _validate_conversation_id(value)
            brain_dir = Path(request.options.get("agy_brain_dir") or default_agy_brain_dir())
            path, brain_root = _resolve_conversation_transcript(brain_dir, conv_id)
            source, records, _ = request.snapshot_fn(path, brain_root)
        else:
            raise EvidenceUnknown(f"unsupported AGY selector kind {kind!r}")

        sources = (*request.pre_sources, source)
        observed_paths = (*request.pre_observed_paths, path)
        models: set[str] = set()
        for record in records:
            rec_type = record.get("type")
            if rec_type == "USER_INPUT":
                content = record.get("content")
                if content is not None and not isinstance(content, str):
                    raise EvidenceUnknown("malformed AGY USER_INPUT record: content must be a string")
                continue
            if rec_type == "GENERIC":
                content = record.get("content")
                if content is not None and not isinstance(content, str):
                    raise EvidenceUnknown("malformed AGY GENERIC record: content must be a string")
                continue
            if rec_type != "PLANNER_RESPONSE":
                continue
            if record.get("source") not in (None, "MODEL"):
                continue
            model = record.get("model")
            if not isinstance(model, str) or not model.strip() or model.strip().startswith("<"):
                raise EvidenceUnknown(
                    "AGY PLANNER_RESPONSE record contains no real-shaped model entry "
                    f"(declared model {model!r}; an unresolved turn is refused rather than dropped)"
                )
            models.add(bare_model(model.strip()))

        if not models:
            raise EvidenceUnknown(
                "AGY transcript contains no eligible PLANNER_RESPONSE model entry "
                f"(read {len(records)} record(s))"
            )
        if request.role == "reviewer" and len(models) != 1:
            raise EvidenceUnknown(
                f"AGY reviewer transcript resolved ambiguous models: {', '.join(sorted(models))}"
            )

        identities = tuple(f"agy/{model}" for model in sorted(models))
        evidence: dict[str, Any] = {"transcript": source["path"]}
        if conv_id is not None:
            evidence["agy_conversation_id"] = conv_id
        return AdapterResult(
            runtime=self.runtime,
            kind=kind,
            models=identities,
            evidence=evidence,
            records=records,
            sources=sources,
            observed_paths=observed_paths,
        )

    def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
        inputs: list[tuple[int, str]] = []
        for index, record in enumerate(records):
            if record.get("type") != "USER_INPUT":
                continue
            if record.get("source") not in (None, "USER_EXPLICIT"):
                continue
            if _has_truncated_field(record, "content"):
                raise EvidenceUnknown(
                    "AGY reviewer USER_INPUT content is truncated; supply transcript_full.jsonl"
                )
            content = record.get("content")
            if not isinstance(content, str):
                raise EvidenceUnknown("malformed AGY USER_INPUT record: content must be a string")
            inputs.append((index, content))
        return inputs

    def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
        commands: list[tuple[str, str]] = []
        for index, record in enumerate(records):
            if record.get("type") != "PLANNER_RESPONSE":
                continue
            if record.get("source") not in (None, "MODEL"):
                continue
            if _has_truncated_field(record, "tool_calls"):
                raise EvidenceUnknown(
                    "AGY reviewer PLANNER_RESPONSE tool_calls are truncated; supply transcript_full.jsonl"
                )
            tool_calls = record.get("tool_calls")
            if tool_calls is None:
                continue
            if not isinstance(tool_calls, list):
                raise EvidenceUnknown("malformed AGY PLANNER_RESPONSE: tool_calls must be a list")
            for offset, call in enumerate(tool_calls):
                if not isinstance(call, dict):
                    raise EvidenceUnknown("malformed AGY tool_call entry: expected object")
                if call.get("name") != "run_command":
                    continue
                args = call.get("args")
                if not isinstance(args, dict):
                    raise EvidenceUnknown("malformed AGY run_command tool_call: args must be an object")
                command = args.get("CommandLine")
                if not isinstance(command, str):
                    raise EvidenceUnknown(
                        "malformed AGY run_command tool_call: CommandLine must be a string"
                    )
                res_index = index + 1 + offset
                if res_index >= len(records):
                    continue
                result_rec = records[res_index]
                if result_rec.get("type") != "GENERIC":
                    continue
                if (
                    result_rec.get("status") != "DONE"
                    or type(result_rec.get("exit_code")) is not int
                    or result_rec["exit_code"] != 0
                ):
                    continue
                if _has_truncated_field(result_rec, "content"):
                    if command.strip() == "git rev-parse HEAD":
                        raise EvidenceUnknown(
                            "AGY reviewer HEAD probe output is truncated; supply transcript_full.jsonl"
                        )
                    continue
                output = _parse_agy_command_output(result_rec.get("content"))
                if output is not None:
                    commands.append((command, output))
        return commands

    def review_report_text(self, record: dict[str, Any]) -> str:
        if record.get("type") != "PLANNER_RESPONSE":
            return ""
        if record.get("source") not in (None, "MODEL"):
            return ""
        if _has_truncated_field(record, "content"):
            raise EvidenceUnknown(
                "AGY reviewer PLANNER_RESPONSE content is truncated; supply transcript_full.jsonl"
            )
        content = record.get("content")
        if content is None:
            return ""
        if not isinstance(content, str):
            raise EvidenceUnknown("malformed AGY PLANNER_RESPONSE record: content must be a string")
        return content
