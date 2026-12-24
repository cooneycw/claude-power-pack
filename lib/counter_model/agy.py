"""Antigravity (AGY) native transcript runtime-evidence adapter (#1886).

Reads native `agy` JSONL transcripts (`transcript_full.jsonl` preferred, falling
back to `transcript.jsonl` only when `transcript_full.jsonl` is absent) from
`<brain>/<conversation-id>/.system_generated/logs/` or an explicit transcript
file path, deriving served model identities solely from completed `PLANNER_RESPONSE`
records (`source` in `{None, "MODEL"}`, `status` in `{"DONE", "COMPLETED"}`, no
error).
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from .adapter import (
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
    bare_model,
    snapshot_json_object,
)

_COMMAND_OUTPUT_MARKER = "Command exited with code 0.\n\nCommand output:\n"
_TRUNCATED_PREVIEW_PREFIX = "The tool's output was truncated"
_VALID_COMPLETED_STATUSES = frozenset({"DONE", "COMPLETED"})
_NON_COMPLETED_TURN_STATUSES = frozenset({"ERROR", "FAILED", "CANCELLED", "CANCELED", "ABORTED"})
AGY_PLACEHOLDER_MODELS = frozenset({
    "unknown",
    "none",
    "null",
    "n/a",
    "unset",
    "unspecified",
    "model_unspecified",
    "synthetic",
    "default",
})
_EXIT_CODE_LINE_RE = re.compile(r"^Command exited with code (\d+)\.$")
AGY_VERSION_TOKEN_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+){1,3}(?:[-+][A-Za-z0-9.-]{1,32})?\Z")
_HEX64_RE = re.compile(r"\A[0-9a-f]{64}\Z")


def _has_committed_measurement_log(version: str, repo_root: Path | None = None) -> bool:
    """True iff a non-empty regular `docs/measurements/agy-run/*-live-<version>.md` blob is committed at HEAD."""
    if not AGY_VERSION_TOKEN_RE.fullmatch(version):
        return False
    root = Path(__file__).resolve().parents[2] if repo_root is None else repo_root
    suffix = f"-live-{version}.md"
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-c",
                "protocol.allow=never",
                "ls-tree",
                "-l",
                "HEAD",
                "--",
                "docs/measurements/agy-run/",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        meta, sep, rel_path = line.partition("\t")
        if not sep:
            continue
        fields = meta.split()
        if len(fields) != 4:
            continue
        mode, obj_type, _sha, size_str = fields
        if mode not in ("100644", "100755") or obj_type != "blob":
            continue
        try:
            size = int(size_str)
        except ValueError:
            continue
        if size <= 0:
            continue
        name = Path(rel_path).name
        if name.endswith(suffix) and name != suffix:
            return True
    return False


def load_bound_agy_packet(
    packet_path: Path,
    *,
    role: str,
    expected_conversation_id: str | None = None,
    expected_head: str | None = None,
    expected_patch_sha256: str | None = None,
    rejudge_measured: bool = True,
    measurements_repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read, validate, and cross-check an AGY run packet (agy-run/1 or agy-run-exec/1; #2230).

    When ``rejudge_measured`` is True (write time), ``agy_version_measured`` must match the
    current ``AGY_MEASURED_VERSIONS`` table. When False (live ``validate`` against a
    historical packet), historical ``False`` flags are preserved across later table additions
    while a positive ``True`` claim still requires evidence in ``AGY_MEASURED_VERSIONS`` or
    a non-empty regular ``docs/measurements/agy-run/*-live-<version>.md`` committed at HEAD.
    """
    source, packet = snapshot_json_object(packet_path, label="AGY run packet")
    try:
        import lib.agy_run as agy_run
    except ImportError as exc:
        raise EvidenceUnknown(f"AGY packet validator unavailable: {exc}") from exc

    cli_version = packet.get("agy_version")
    cli_version_measured = packet.get("agy_version_measured")
    if not isinstance(cli_version, str) or not AGY_VERSION_TOKEN_RE.fullmatch(cli_version):
        raise EvidenceRefused(f"AGY packet cli_version {cli_version!r} is malformed")
    if "agy_version_measured" not in packet:
        raise EvidenceRefused("AGY packet has no agy_version_measured (written before #2220?)")
    if type(cli_version_measured) is not bool:
        raise EvidenceRefused("AGY packet agy_version_measured must be a boolean")

    if not rejudge_measured and cli_version_measured is True:
        has_live_log = _has_committed_measurement_log(
            cli_version, repo_root=measurements_repo_root
        )
        if not agy_run.version_is_measured(cli_version) and not has_live_log:
            raise EvidenceRefused(
                f"AGY packet claims agy_version_measured=true for unmeasured version {cli_version!r}"
            )

    to_validate = (
        packet
        if rejudge_measured
        else dict(packet, agy_version_measured=agy_run.version_is_measured(cli_version))
    )

    schema = packet.get("schema")
    if role == "reviewer":
        if schema != agy_run.PACKET_SCHEMA:
            raise EvidenceRefused(
                f"reviewer AGY packet must use schema {agy_run.PACKET_SCHEMA!r}, got {schema!r}"
            )
        try:
            agy_run.validate_packet(to_validate)
        except agy_run.Refused as exc:
            raise EvidenceRefused(f"invalid AGY review packet: {exc}") from exc
        if packet.get("command") != "code-review":
            raise EvidenceRefused(
                f"reviewer AGY packet must record command 'code-review', got {packet.get('command')!r}"
            )
        pkt_source = packet.get("source") or {}
        if not isinstance(pkt_source.get("base"), str) or not pkt_source["base"].strip():
            raise EvidenceRefused("reviewer AGY packet missing source.base")
        pkt_patch_sha = pkt_source.get("patch_sha256")
        if not isinstance(pkt_patch_sha, str) or not _HEX64_RE.fullmatch(pkt_patch_sha):
            raise EvidenceRefused("reviewer AGY packet has invalid source.patch_sha256")
        if expected_patch_sha256 is not None and pkt_patch_sha != expected_patch_sha256:
            raise EvidenceRefused(
                f"AGY packet source.patch_sha256 {pkt_patch_sha!r} disagrees with "
                f"reviewed patch {expected_patch_sha256!r}"
            )
    elif role == "implementer":
        if schema != agy_run.EXEC_PACKET_SCHEMA:
            raise EvidenceRefused(
                f"implementer AGY packet must use schema {agy_run.EXEC_PACKET_SCHEMA!r}, got {schema!r}"
            )
        try:
            agy_run.validate_exec_packet(to_validate)
        except agy_run.Refused as exc:
            raise EvidenceRefused(f"invalid AGY exec packet: {exc}") from exc
    else:
        raise EvidenceRefused(f"unsupported role {role!r} for AGY packet")

    conv_id = _validate_conversation_id(packet.get("conversation_id"))
    if expected_conversation_id is not None:
        expected_conv = _validate_conversation_id(expected_conversation_id)
        if conv_id != expected_conv:
            raise EvidenceRefused(
                f"AGY packet conversation_id {conv_id!r} disagrees with selector {expected_conv!r}"
            )

    if expected_head is not None and schema == agy_run.PACKET_SCHEMA:
        packet_head = (packet.get("source") or {}).get("head")
        if packet_head != expected_head:
            raise EvidenceRefused(
                f"AGY packet source.head {packet_head!r} disagrees with reviewed head {expected_head!r}"
            )

    return source, {
        "schema": schema,
        "conversation_id": conv_id,
        "cli_version": cli_version,
        "cli_version_measured": cli_version_measured,
        "packet": packet,
    }


def default_agy_brain_dir() -> Path:
    """Default root holding native AGY conversation directories."""
    override = os.environ.get("AGY_BRAIN_DIR", "").strip()
    if override:
        return Path(override)
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if app_data:
        return Path(app_data) / "brain"
    return Path.home() / ".gemini" / "antigravity-cli" / "brain"


def _is_completed_status(record: dict[str, Any]) -> bool:
    """Require an explicit completed status (`DONE` or `COMPLETED`); never accept missing/null."""
    status = record.get("status")
    return isinstance(status, str) and status in _VALID_COMPLETED_STATUSES


def _agy_eligible_model_record(record: dict[str, Any]) -> bool:
    """Only completed, non-error, model-sourced PLANNER_RESPONSE records establish served AGY models."""
    return (
        record.get("type") == "PLANNER_RESPONSE"
        and record.get("source") in (None, "MODEL")
        and _is_completed_status(record)
        and not bool(record.get("error"))
    )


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


def _lstat_regular_file(path: Path, label: str) -> tuple[bool, bool]:
    """Return `(exists, is_regular_non_symlink)`; refuse symlinks and non-regular files."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False, False
    except OSError as exc:
        raise EvidenceUnknown(f"cannot inspect AGY {label} {path}: {exc}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise EvidenceRefused(f"AGY {label} {path.name!r} must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise EvidenceUnknown(f"AGY {label} {path.name!r} exists but is not a regular file")
    return True, True


def _resolve_conversation_transcript(brain_dir: Path, conversation_id: str) -> tuple[Path, Path]:
    """Resolve `<brain>/<id>/.system_generated/logs/transcript_full.jsonl` (or `transcript.jsonl` on ENOENT)."""
    conv_id = _validate_conversation_id(conversation_id)
    try:
        brain_st = os.lstat(brain_dir)
    except FileNotFoundError as exc:
        raise EvidenceUnknown(f"AGY brain directory not found: {brain_dir}") from exc
    except OSError as exc:
        raise EvidenceUnknown(f"cannot inspect AGY brain directory {brain_dir}: {exc}") from exc
    if stat.S_ISLNK(brain_st.st_mode):
        raise EvidenceRefused(f"AGY brain directory {brain_dir} must not be a symlink")
    if not stat.S_ISDIR(brain_st.st_mode):
        raise EvidenceUnknown(f"AGY brain path is not a directory: {brain_dir}")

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

    # Prefer transcript_full.jsonl; fall back to transcript.jsonl ONLY when transcript_full.jsonl is ENOENT.
    full_path = logs_dir / "transcript_full.jsonl"
    exists_full, _ = _lstat_regular_file(full_path, "transcript")
    if exists_full:
        resolved = full_path.resolve()
        if not resolved.is_relative_to(brain_root):
            raise EvidenceRefused("AGY transcript 'transcript_full.jsonl' escapes brain root")
        return resolved, brain_root

    compact_path = logs_dir / "transcript.jsonl"
    exists_compact, _ = _lstat_regular_file(compact_path, "transcript")
    if exists_compact:
        resolved = compact_path.resolve()
        if not resolved.is_relative_to(brain_root):
            raise EvidenceRefused("AGY transcript 'transcript.jsonl' escapes brain root")
        return resolved, brain_root

    raise EvidenceUnknown(
        f"no AGY transcript_full.jsonl or transcript.jsonl found for conversation {conv_id!r}"
    )


def _validate_truncated_fields(record: dict[str, Any]) -> list[str]:
    truncated = record.get("truncated_fields")
    if truncated is None:
        return []
    if not isinstance(truncated, list) or not all(isinstance(item, str) for item in truncated):
        raise EvidenceUnknown("malformed AGY record: truncated_fields must be a list of strings")
    return truncated


def _has_truncated_field(record: dict[str, Any], field_name: str) -> bool:
    return field_name in _validate_truncated_fields(record)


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
    header = normalized[:marker_idx]
    if header and not header.endswith("\n"):
        return None
    for line in header.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        exit_match = _EXIT_CODE_LINE_RE.fullmatch(stripped)
        if exit_match and exit_match.group(1) != "0":
            return None
        if not (
            stripped.startswith("Created At:")
            or stripped.startswith("Completed At:")
            or stripped.startswith("Duration:")
        ):
            return None
    return normalized[marker_idx + len(_COMMAND_OUTPUT_MARKER):]


def _extract_call_id(obj: dict[str, Any]) -> str | None:
    """Extract tool call/result id and refuse contradictory alias keys."""
    found: list[str] = []
    for key in ("call_id", "tool_call_id", "id"):
        if key not in obj or obj[key] is None:
            continue
        val = obj[key]
        if not isinstance(val, str) or not val.strip():
            raise EvidenceUnknown(f"malformed AGY tool call/result {key}: must be a non-empty string")
        found.append(val.strip())
    if not found:
        return None
    if len(set(found)) != 1:
        raise EvidenceUnknown(f"contradictory AGY tool call/result id aliases: {found!r}")
    return found[0]


def _extract_tool_name(obj: dict[str, Any], *, required: bool = False) -> str | None:
    """Extract tool name and refuse contradictory `name` vs `tool_name` aliases."""
    found: list[str] = []
    for key in ("name", "tool_name"):
        if key not in obj or obj[key] is None:
            continue
        val = obj[key]
        if not isinstance(val, str) or not val.strip():
            raise EvidenceUnknown(f"malformed AGY tool call/result {key}: must be a non-empty string")
        found.append(val.strip())
    if not found:
        if required:
            raise EvidenceUnknown("malformed AGY tool_call entry: missing tool name")
        return None
    if len(set(found)) != 1:
        raise EvidenceUnknown(f"contradictory AGY tool call/result name aliases: {found!r}")
    return found[0]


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
            exists, _ = _lstat_regular_file(path, "transcript")
            if not exists:
                raise EvidenceUnknown(f"AGY transcript file not found: {path}")
            source, records, _ = request.snapshot_fn(path, None)
        elif kind == "agy_conversation_id":
            conv_id = _validate_conversation_id(value)
            brain_dir = Path(request.options.get("agy_brain_dir") or default_agy_brain_dir())
            path, brain_root = _resolve_conversation_transcript(brain_dir, conv_id)
            source, records, _ = request.snapshot_fn(path, brain_root)
        else:
            raise EvidenceUnknown(f"unsupported AGY selector kind {kind!r}")

        pre_sources = list(request.pre_sources)
        pre_observed_paths = list(request.pre_observed_paths)
        packet_bound: dict[str, Any] | None = None
        packet_source: dict[str, Any] | None = None
        packet_opt = request.options.get("agy_packet")
        if packet_opt is not None:
            if kind != "agy_conversation_id" or conv_id is None:
                raise EvidenceRefused(
                    "AGY run packet binding requires an agy_conversation_id selector"
                )
            packet_path = Path(packet_opt)
            preloaded = request.options.get("_preloaded_packet")
            if isinstance(preloaded, tuple) and len(preloaded) == 2:
                packet_source, packet_bound = preloaded
                if packet_bound.get("conversation_id") != conv_id:
                    raise EvidenceRefused(
                        f"AGY packet conversation_id {packet_bound.get('conversation_id')!r} "
                        f"disagrees with selector {conv_id!r}"
                    )
            else:
                packet_source, packet_bound = load_bound_agy_packet(
                    packet_path,
                    role=request.role,
                    expected_conversation_id=conv_id,
                    expected_head=request.options.get("expected_head"),
                    expected_patch_sha256=request.options.get("expected_patch_sha256"),
                )
            if packet_path.resolve() == path.resolve() or packet_source["path"] == source["path"]:
                raise EvidenceRefused("AGY run packet must be distinct from the transcript file")
            pre_sources.append(packet_source)
            pre_observed_paths.append(packet_path)

        sources = (*pre_sources, source)
        observed_paths = (*pre_observed_paths, path)
        models: set[str] = set()
        for record in records:
            _validate_truncated_fields(record)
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
            rec_source = record.get("source")
            if rec_source is not None and rec_source != "MODEL":
                raise EvidenceUnknown(
                    f"malformed or non-MODEL AGY PLANNER_RESPONSE source {rec_source!r}; "
                    "refusing rather than silently dropping turn provenance"
                )
            if _has_truncated_field(record, "model"):
                raise EvidenceUnknown(
                    "AGY PLANNER_RESPONSE model field is truncated; supply transcript_full.jsonl"
                )
            rec_status = record.get("status")
            if not isinstance(rec_status, str) or not rec_status.strip():
                raise EvidenceUnknown(
                    f"AGY PLANNER_RESPONSE record missing explicit completion status (status={rec_status!r})"
                )
            if rec_status not in _VALID_COMPLETED_STATUSES and rec_status not in _NON_COMPLETED_TURN_STATUSES:
                raise EvidenceUnknown(
                    f"AGY PLANNER_RESPONSE record has unrecognized or non-terminal status {rec_status!r}"
                )
            if rec_status in _NON_COMPLETED_TURN_STATUSES or bool(record.get("error")):
                # A failed/errored/cancelled turn (e.g. transient HTTP 503 retry) cannot
                # establish model provenance; skip it and require completed turns below.
                continue
            model = record.get("model")
            if not isinstance(model, str) or not model.strip() or model.strip().startswith("<"):
                raise EvidenceUnknown(
                    "AGY PLANNER_RESPONSE record contains no real-shaped model entry "
                    f"(declared model {model!r}; an unresolved turn is refused rather than dropped)"
                )
            normalized_model = bare_model(model.strip())
            if not normalized_model or normalized_model.lower() in AGY_PLACEHOLDER_MODELS:
                raise EvidenceUnknown(
                    f"AGY PLANNER_RESPONSE record declared placeholder model {model!r}; "
                    "refusing rather than accepting placeholder provenance"
                )
            models.add(normalized_model)

        if not models:
            raise EvidenceUnknown(
                "AGY transcript contains no completed PLANNER_RESPONSE model entry "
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
        if packet_bound is not None and packet_source is not None:
            evidence["run_packet"] = packet_source["path"]
            evidence["cli_version"] = packet_bound["cli_version"]
            evidence["cli_version_measured"] = packet_bound["cli_version_measured"]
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
            rec_source = record.get("source")
            if rec_source is not None and rec_source != "USER_EXPLICIT":
                raise EvidenceUnknown(
                    f"unexpected AGY USER_INPUT source {rec_source!r}; refusing reviewer input"
                )
            if not _is_completed_status(record) or bool(record.get("error")):
                raise EvidenceUnknown(
                    f"AGY reviewer USER_INPUT did not complete cleanly (status={record.get('status')!r})"
                )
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
                raise EvidenceUnknown(
                    f"unexpected AGY PLANNER_RESPONSE source {record.get('source')!r} in review commands"
                )
            if not _is_completed_status(record) or bool(record.get("error")):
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
            if not tool_calls:
                continue

            call_names: list[str] = []
            call_ids: list[str | None] = []
            has_run_command = False
            for call in tool_calls:
                if not isinstance(call, dict):
                    raise EvidenceUnknown("malformed AGY tool_call entry: expected object")
                tool_name = _extract_tool_name(call, required=True)
                assert tool_name is not None
                call_names.append(tool_name)
                call_ids.append(_extract_call_id(call))
                if tool_name == "run_command":
                    has_run_command = True
            if not has_run_command:
                continue

            call_id_to_idx: dict[str, int] = {}
            for c_idx, cid in enumerate(call_ids):
                if cid is not None:
                    if cid in call_id_to_idx:
                        raise EvidenceUnknown(f"duplicate AGY tool call id {cid!r} in batch")
                    call_id_to_idx[cid] = c_idx

            # Require an unambiguous contiguous 1-to-1 batch of GENERIC results immediately after tool_calls.
            batch_end = index + 1 + len(tool_calls)
            batch = records[index + 1 : batch_end]
            if len(batch) != len(tool_calls) or any(res.get("type") != "GENERIC" for res in batch):
                raise EvidenceUnknown(
                    "ambiguous or interleaved AGY tool_calls/GENERIC batch; cannot pair runtime commands"
                )
            if batch_end < len(records) and records[batch_end].get("type") == "GENERIC":
                raise EvidenceUnknown(
                    "surplus GENERIC tool-result record immediately after AGY tool_calls batch"
                )

            res_id_to_idx: dict[str, int] = {}
            batch_ids: set[str] = set(call_id_to_idx)
            for r_idx, (call, tool_name, call_id, result_rec) in enumerate(
                zip(tool_calls, call_names, call_ids, batch, strict=True)
            ):
                res_id = _extract_call_id(result_rec)
                if res_id is not None:
                    if res_id in res_id_to_idx:
                        raise EvidenceUnknown(f"duplicate AGY tool result id {res_id!r} in batch")
                    res_id_to_idx[res_id] = r_idx
                    batch_ids.add(res_id)
                if call_id is not None and res_id is not None and call_id != res_id:
                    raise EvidenceUnknown(
                        f"contradictory AGY tool call id {call_id!r} vs result id {res_id!r}"
                    )
                res_tool_name = _extract_tool_name(result_rec, required=False)
                if res_tool_name is not None and res_tool_name != tool_name:
                    raise EvidenceUnknown(
                        f"contradictory AGY tool name {tool_name!r} vs result {res_tool_name!r}"
                    )
            for cid, c_idx in call_id_to_idx.items():
                if cid in res_id_to_idx and res_id_to_idx[cid] != c_idx:
                    raise EvidenceUnknown(
                        f"crossed AGY tool call/result id {cid!r} "
                        f"(call[{c_idx}] vs result[{res_id_to_idx[cid]}])"
                    )

            if batch_ids:
                for later in records[batch_end:]:
                    if later.get("type") != "GENERIC":
                        continue
                    later_id = _extract_call_id(later)
                    if later_id is not None and later_id in batch_ids:
                        raise EvidenceUnknown(
                            f"surplus later GENERIC record repeats AGY batch call id {later_id!r}"
                        )

            for call, tool_name, result_rec in zip(tool_calls, call_names, batch, strict=True):
                if tool_name != "run_command":
                    continue
                args = call.get("args")
                if not isinstance(args, dict):
                    raise EvidenceUnknown("malformed AGY run_command tool_call: args must be an object")
                command = args.get("CommandLine")
                if not isinstance(command, str):
                    raise EvidenceUnknown(
                        "malformed AGY run_command tool_call: CommandLine must be a string"
                    )
                res_source = result_rec.get("source")
                if res_source is not None and res_source not in ("MODEL", "SYSTEM"):
                    raise EvidenceUnknown(
                        f"unexpected AGY GENERIC tool-result source {res_source!r}; refusing command output"
                    )
                if not _is_completed_status(result_rec) or bool(result_rec.get("error")):
                    continue
                if type(result_rec.get("exit_code")) is not int or result_rec["exit_code"] != 0:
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
        if not _is_completed_status(record) or bool(record.get("error")):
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
