"""Driver for controls/counter-model-adapter (#1929).

Loads the gate under test ({gate} = scripts/counter-model-receipt.py or the
constructed blind anchor) and exercises AdapterRegistry against owned fixture
transcripts, fabricated-identity adapters (including plausible nonzero sha256
and nonexistent sources), absent adapters, and registered-but-unavailable
adapters. Explicitly distinguishes REFUSED vs UNKNOWN verdicts.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.counter_model import (  # noqa: E402
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
)


def _load_gate(path: Path):
    spec = importlib.util.spec_from_file_location("cm_adapter_gate", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load gate {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FabricatingAdapter:
    runtime = "synthetic"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"session_id"})
    required_evidence_keys = ("session_id",)
    evidence_pointer_key = "transcript"
    model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

    def __init__(self, mode: str, real_file: Path | None = None) -> None:
        self._mode = mode
        self._real_file = real_file

    def derive(self, request: AdapterRequest) -> AdapterResult:
        if self._mode == "no-source":
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=("synthetic/fabricated-model",),
                evidence={"session_id": request.selector_value},
                records=[],
                sources=(),
            )
        if self._mode == "zero-sha":
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=("synthetic/fabricated-model",),
                evidence={"session_id": request.selector_value},
                records=[],
                sources=({"path": "fake.jsonl", "sha256": "0" * 64, "bytes": 12},),
            )
        if self._mode == "records-real-file":
            assert self._real_file is not None
            source, _, _ = request.snapshot_fn(self._real_file, self._real_file.parent)
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=("synthetic/never-in-file",),
                evidence={"session_id": request.selector_value, "transcript": source["path"]},
                records=[{"type": "PLANNER_RESPONSE", "model": "never-in-file", "content": "ok"}],
                sources=(source,),
                observed_paths=(self._real_file,),
            )
        if self._mode == "unrelated-record-model":
            assert self._real_file is not None
            source, records, _ = request.snapshot_fn(self._real_file, self._real_file.parent)
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=("synthetic/user-input-only",),
                evidence={"session_id": request.selector_value, "transcript": source["path"]},
                records=records,
                sources=(source,),
                observed_paths=(self._real_file,),
            )
        # "metadata": plausible nonzero sha256 + positive bytes, but nonexistent file and empty records.
        return AdapterResult(
            runtime=self.runtime,
            kind=request.selector_kind,
            models=("synthetic/invented-model",),
            evidence={"session_id": request.selector_value, "transcript": "nonexistent.jsonl"},
            records=[],
            sources=({"path": "nonexistent.jsonl", "sha256": "a" * 64, "bytes": 42},),
            observed_paths=(Path("/nonexistent/runtime/nonexistent.jsonl"),),
        )

    def review_inputs(self, records):
        return []

    def review_commands(self, records):
        return []

    def review_report_text(self, record):
        return ""


class _UnavailableAdapter:
    runtime = "unavailable-harness"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"session_id"})
    required_evidence_keys = ("session_id",)
    evidence_pointer_key = "transcript"
    model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

    def derive(self, request: AdapterRequest) -> AdapterResult:
        raise FileNotFoundError("runtime evidence store not installed on host")

    def review_inputs(self, records):
        return []

    def review_commands(self, records):
        return []

    def review_report_text(self, record):
        return ""


def _write_claude_fixture(base: Path, session_id: str) -> Path:
    projects = base / "claude"
    project = projects / "-home-fixture-project"
    project.mkdir(parents=True)
    lines = [
        json.dumps({"type": "user", "message": {"role": "user", "content": "implement change"}}),
        json.dumps({
            "type": "assistant",
            "message": {"model": "claude-opus-5-5", "content": [{"type": "text", "text": "done"}]},
        }),
    ]
    (project / f"{session_id}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return projects


def _write_codex_fixture(base: Path, thread_id: str) -> Path:
    sessions = base / "codex"
    dated = sessions / "2026" / "12" / "14"
    dated.mkdir(parents=True)
    lines = [
        json.dumps({"type": "session_meta", "payload": {"id": thread_id}}),
        json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}}),
        json.dumps({
            "type": "response_item",
            "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]},
        }),
    ]
    (dated / f"rollout-2026-12-14T00-00-00-{thread_id}.jsonl").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return sessions


def main() -> int:
    case_spec = json.loads((Path(sys.argv[1]) / "case.json").read_text(encoding="utf-8"))
    case = case_spec["case"]
    gate = _load_gate(Path(sys.argv[2]))
    registry = gate._adapter_registry()

    with tempfile.TemporaryDirectory(prefix="cm-adapter-ctrl-") as raw_tmp:
        tmp = Path(raw_tmp)
        try:
            if case == "good-claude":
                projects = _write_claude_fixture(tmp, "sess-good-1")
                res = registry.derive(
                    "claude",
                    AdapterRequest(
                        role="implementer",
                        selector_kind="session_id",
                        selector_value="sess-good-1",
                        options={"claude_projects_dir": projects},
                    ),
                )
                ok = res.models == ("claude/claude-opus-5-5",) and len(res.sources) == 1
                verdict = "GOOD" if ok else "ERROR"
            elif case == "good-codex":
                sessions = _write_codex_fixture(tmp, "thread-good-1")
                res = registry.derive(
                    "codex",
                    AdapterRequest(
                        role="implementer",
                        selector_kind="thread_id",
                        selector_value="thread-good-1",
                        options={"codex_sessions_dir": sessions},
                    ),
                )
                ok = res.models == ("codex/gpt-6.2-sol",) and len(res.sources) == 1
                verdict = "GOOD" if ok else "ERROR"
            elif case == "bad-fabricated-no-source":
                registry.register(_FabricatingAdapter("no-source"))
                registry.derive(
                    "synthetic",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
                )
                verdict = "GOOD"
            elif case == "bad-fabricated-caller-model":
                projects = _write_claude_fixture(tmp, "sess-caller-1")
                registry.derive(
                    "claude",
                    AdapterRequest(
                        role="implementer",
                        selector_kind="session_id",
                        selector_value="sess-caller-1",
                        options={"claude_projects_dir": projects, "model": "claude/spoofed"},
                    ),
                )
                verdict = "GOOD"
            elif case == "bad-fabricated-zero-sha":
                registry.register(_FabricatingAdapter("zero-sha"))
                registry.derive(
                    "synthetic",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s2"),
                )
                verdict = "GOOD"
            elif case == "bad-fabricated-metadata":
                registry.register(_FabricatingAdapter("metadata"))
                registry.derive(
                    "synthetic",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s-meta"),
                )
                verdict = "GOOD"
            elif case == "bad-fabricated-records-real-file":
                real_file = tmp / "real-observed.jsonl"
                real_file.write_text(
                    json.dumps({"type": "PLANNER_RESPONSE", "model": "gemini-fixture", "content": "never-in-file"})
                    + "\n",
                    encoding="utf-8",
                )
                registry.register(_FabricatingAdapter("records-real-file", real_file=real_file))
                registry.derive(
                    "synthetic",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s-real"),
                )
                verdict = "GOOD"
            elif case == "bad-fabricated-unrelated-record-model":
                real_file = tmp / "unrelated-record.jsonl"
                real_file.write_text(
                    json.dumps({"type": "USER_INPUT", "metadata": {"model": "user-input-only"}, "content": "hi"})
                    + "\n"
                    + json.dumps({"type": "PLANNER_RESPONSE", "model": "gemini-fixture", "content": "ok"})
                    + "\n",
                    encoding="utf-8",
                )
                registry.register(_FabricatingAdapter("unrelated-record-model", real_file=real_file))
                registry.derive(
                    "synthetic",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s-unrel"),
                )
                verdict = "GOOD"
            elif case == "bad-unavailable-adapter":
                registry.derive(
                    "absent-harness",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s3"),
                )
                verdict = "GOOD"
            elif case == "bad-registered-unavailable-adapter":
                registry.register(_UnavailableAdapter())
                registry.derive(
                    "unavailable-harness",
                    AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s4"),
                )
                verdict = "GOOD"
            else:
                verdict = "ERROR"
        except EvidenceRefused:
            verdict = "REFUSED"
        except EvidenceUnknown:
            verdict = "UNKNOWN"
    print(f"COUNTER_MODEL_ADAPTER_CONTROL: {verdict}")
    return {"GOOD": 0, "REFUSED": 1, "UNKNOWN": 2, "ERROR": 3}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
