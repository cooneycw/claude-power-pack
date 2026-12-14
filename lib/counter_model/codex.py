"""Codex CLI runtime-evidence adapter behind lib/counter_model/ (#1929)."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .adapter import (
    AdapterRequest,
    AdapterResult,
    EvidenceUnknown,
    ModelRecordRule,
    select_one,
)

#: Appended when NO Codex rollout is found for a thread (issue #1710).
NO_ROLLOUT_HINT = (
    "; first check whether the run was launched with `codex exec --ephemeral`, "
    "which writes no rollout (re-run it without that flag); a wrong thread id "
    "or a moved sessions directory reads the same way"
)

ImplementerModelsFn = Callable[[str], tuple[list[str] | None, str | None]]
ReviewerModelFn = Callable[[str], tuple[str | None, str | None]]
FlowScopeFn = Callable[[str, str, Any], tuple[str, dict[str, Any]]]


def default_codex_sessions_dir() -> Path:
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        return Path(codex_home) / "sessions"
    return Path.home() / ".codex" / "sessions"


def codex_rollout_identity(records: list[dict[str, Any]], expected: str | None = None) -> str:
    headers = [r.get("payload") for r in records if r.get("type") == "session_meta"]
    if len(headers) != 1 or not isinstance(headers[0], dict):
        raise EvidenceUnknown("rollout requires exactly one session_meta id")
    ident = headers[0].get("id")
    if not isinstance(ident, str) or not ident.strip():
        raise EvidenceUnknown("rollout requires exactly one valid session_meta id")
    if expected is not None and ident != expected:
        raise EvidenceUnknown(
            f"rollout session_meta id {ident!r} does not match selected thread {expected!r}"
        )
    return ident


def codex_exec_command(source: object) -> str | None:
    """Recognize a direct, awaited shell call whose returned object is emitted."""
    if not isinstance(source, str):
        return None
    match = re.fullmatch(
        r"\s*text\s*\(\s*await\s+tools\.exec_command\s*\(\s*(\{.*\})\s*\)\s*\)\s*;?\s*",
        source,
        re.S,
    )
    if not match:
        return None
    raw = match.group(1)
    tokens: list[str] = []
    position = 0
    token = re.compile(
        r'\s*("(?:[^"\\\x00-\x1f]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"'
        r'|[A-Za-z_$][\w$]*|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}\[\]:,])'
    )
    while position < len(raw):
        part = token.match(raw, position)
        if not part:
            if raw[position:].strip():
                return None
            break
        tokens.append(part.group(1))
        position = part.end()
    normalized = "".join(
        json.dumps(value)
        if re.fullmatch(r"[A-Za-z_$][\w$]*", value)
        and index + 1 < len(tokens)
        and tokens[index + 1] == ":"
        else value
        for index, value in enumerate(tokens)
    )
    try:
        args = json.loads(normalized)
    except ValueError:
        return None
    return args.get("cmd") if isinstance(args, dict) and isinstance(args.get("cmd"), str) else None


def codex_exec_output(output: object) -> str | None:
    """Read the captured completed exec envelope and its single shell result."""
    if (
        not isinstance(output, list)
        or len(output) != 2
        or not all(
            isinstance(part, dict)
            and part.get("type") == "input_text"
            and isinstance(part.get("text"), str)
            for part in output
        )
    ):
        return None
    if not re.fullmatch(r"Script completed\nWall time [0-9.]+ seconds\nOutput:\n", output[0]["text"]):
        return None
    try:
        result = json.loads(output[1]["text"])
    except ValueError:
        return None
    if (
        isinstance(result, dict)
        and type(result.get("exit_code")) is int
        and result["exit_code"] == 0
        and isinstance(result.get("output"), str)
    ):
        return result["output"]
    return None


class CodexAdapter:
    """RuntimeEvidenceAdapter for Codex rollouts (thread_id, rollout, exec_log)."""

    runtime = "codex"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"thread_id", "rollout", "exec_log"})
    path_selector_kinds = frozenset({"rollout"})
    required_evidence_keys = ("thread_id", "rollout")
    evidence_pointer_key = "rollout"
    model_record_rules = (
        ModelRecordRule(
            record_type="turn_context",
            field_path=("payload", "model"),
        ),
    )

    def __init__(
        self,
        *,
        implementer_models: ImplementerModelsFn,
        reviewer_model: ReviewerModelFn,
        flow_scope_model: FlowScopeFn | None = None,
    ) -> None:
        self._implementer_models = implementer_models
        self._reviewer_model = reviewer_model
        self._flow_scope_model = flow_scope_model

    def derive(self, request: AdapterRequest) -> AdapterResult:
        root = Path(request.options.get("codex_sessions_dir") or default_codex_sessions_dir())
        kind = request.selector_kind
        value = request.selector_value
        if kind == "rollout":
            path = Path(value)
            source, records, text = request.snapshot_fn(path, None)
            thread_id = codex_rollout_identity(records)
        else:
            if not isinstance(value, str) or not value.strip():
                raise EvidenceUnknown("Codex evidence requires a non-empty thread_id")
            thread_id = value
            rollouts = [p for p in root.rglob("*.jsonl") if p.name.endswith(f"{thread_id}.jsonl")]
            if not rollouts:
                raise EvidenceUnknown(
                    f"expected one Codex rollout for {thread_id!r}, found 0{NO_ROLLOUT_HINT}"
                )
            path = select_one(rollouts, f"Codex rollout for {thread_id!r}")
            source, records, text = request.snapshot_fn(path, root)
            codex_rollout_identity(records, thread_id)

        sources = (*request.pre_sources, source)
        observed_paths = (*request.pre_observed_paths, path)
        for record in records:
            rec_type = record.get("type")
            if rec_type in ("response_item", "event_msg", "turn_context", "session_meta"):
                if "payload" in record and not isinstance(record["payload"], dict):
                    raise EvidenceUnknown(
                        f"malformed Codex {rec_type} record: payload must be an object"
                    )
        flow_scope: dict[str, Any] | None = None
        flow_args = request.options.get("flow_args")
        if request.role == "implementer" and flow_args is not None:
            if self._flow_scope_model is None:
                raise EvidenceUnknown("Codex flow-scope resolver is unavailable")
            model_name, flow_scope = self._flow_scope_model(text, thread_id, flow_args)
            models: list[str] | None = [model_name]
            error: str | None = None
        elif request.role == "implementer":
            models, error = self._implementer_models(text)
        else:
            single, error = self._reviewer_model(text)
            models = [single] if single else None

        if error or not models:
            raise EvidenceUnknown(error or "Codex rollout has no model")

        evidence: dict[str, Any] = {"thread_id": thread_id, "rollout": source["path"]}
        if flow_scope:
            evidence["flow_scope"] = flow_scope
        identities = tuple(f"codex/{model}" for model in models)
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
        for index, r in enumerate(records):
            if r.get("type") != "response_item":
                continue
            message = r.get("payload", {})
            if not isinstance(message, dict):
                raise EvidenceUnknown("malformed Codex response_item: payload must be an object")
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
                raise EvidenceUnknown("malformed Codex user record: content must be string or list")
        return inputs

    def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
        commands: list[tuple[str, str]] = []
        calls: dict[str, str] = {}
        exec_calls: dict[str, str | None] = {}

        def remember(call_id: object, command: object) -> None:
            if not isinstance(call_id, str) or not call_id.strip():
                raise EvidenceUnknown("runtime command requires a nonempty call id")
            if not isinstance(command, str):
                raise EvidenceUnknown("runtime command requires string command text")
            if call_id in calls or call_id in exec_calls:
                raise EvidenceUnknown("ambiguous duplicate pending runtime command id")
            calls[call_id] = command

        for r in records:
            p = r.get("payload", {})
            if not isinstance(p, dict):
                raise EvidenceUnknown("malformed Codex record: payload must be an object")
            if r.get("type") == "response_item" and p.get("type") == "custom_tool_call":
                command = codex_exec_command(p.get("input")) if p.get("name") == "exec" else None
                call_id = p.get("call_id")
                remember(call_id, command if command is not None else "")
                assert isinstance(call_id, str)
                calls.pop(call_id)
                exec_calls[call_id] = command
                continue
            if r.get("type") == "response_item" and p.get("type") == "custom_tool_call_output":
                command = exec_calls.pop(p.get("call_id"), None)
                output = codex_exec_output(p.get("output"))
                if command is not None and output is not None:
                    commands.append((command, output))
                continue
            if (
                r.get("type") == "response_item"
                and p.get("type") == "function_call"
                and p.get("name") in ("exec_command", "functions.exec_command", "shell_command")
            ):
                try:
                    arg = json.loads(p["arguments"])
                except (KeyError, ValueError, TypeError):
                    continue
                if not isinstance(arg, dict):
                    raise EvidenceUnknown("malformed Codex function_call arguments: expected object")
                remember(p.get("call_id"), arg.get("cmd", arg.get("command")))
            elif (
                r.get("type") == "response_item"
                and p.get("type") == "function_call_output"
                and p.get("call_id") in calls
            ):
                command = calls.pop(p["call_id"])
                out = p.get("output")
                if isinstance(out, str):
                    try:
                        result = json.loads(out)
                    except ValueError:
                        result = None
                    if (
                        isinstance(result, dict)
                        and type(result.get("exit_code")) is int
                        and result["exit_code"] == 0
                        and isinstance(result.get("output"), str)
                    ):
                        commands.append((command, result["output"]))
            elif r.get("type") == "event_msg":
                item = p.get("item", {})
                if not isinstance(item, dict):
                    raise EvidenceUnknown("malformed Codex event_msg: item must be an object")
                argv = item.get("command")
                if (
                    item.get("type") == "CommandExecution"
                    and type(item.get("exit_code")) is int
                    and item["exit_code"] == 0
                    and isinstance(argv, list)
                    and len(argv) == 3
                    and argv[:2] == ["/bin/bash", "-lc"]
                ):
                    commands.append((argv[2], item.get("aggregated_output", "")))
        return commands

    def review_report_text(self, record: dict[str, Any]) -> str:
        if record.get("type") != "response_item":
            return ""
        message = record.get("payload", {})
        if not isinstance(message, dict):
            raise EvidenceUnknown("malformed Codex response_item: payload must be an object")
        content = message.get("content", []) if message.get("role") == "assistant" else []
        if not isinstance(content, list):
            return ""
        return "".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and isinstance(part.get("text"), str)
            and part.get("type") in ("text", "output_text")
        )
