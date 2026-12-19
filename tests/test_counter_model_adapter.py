"""Generic runtime-evidence adapter interface and parity tests (issue #1929)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lib.counter_model import (
    AdapterRegistry,
    AdapterRequest,
    AdapterResult,
    ClaudeAdapter,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
    RuntimeEvidenceAdapter,
    verify_adapter_result,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/counter-model-receipt.py"
GOLDEN_DIR = ROOT / "tests/fixtures/counter_model/parity_1929"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="receipt parity tests require git")

_FIXED_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-12-14T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-12-14T00:00:00Z",
}


def _load_receipt_module():
    spec = importlib.util.spec_from_file_location("cm_receipt_adapter_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, **_FIXED_GIT_ENV}
    return subprocess.check_output(["git", *args], cwd=repo, env=env, text=True, stderr=subprocess.PIPE).strip()


def _make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "app.txt").write_text("before\n", encoding="utf-8")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "switch", "-qc", "feature-1929")
    (repo / "app.txt").write_text("after\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change")
    head = _git(repo, "rev-parse", "HEAD")
    patch = subprocess.check_output(
        [
            "git",
            "-c",
            "core.quotePath=true",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--binary",
            "origin/main",
            "HEAD",
            "--",
        ],
        cwd=repo,
    ).decode("utf-8")
    return repo, head, patch


def _write_claude_transcript(
    projects_dir: Path,
    session_id: str,
    model: str,
    *,
    head: str | None = None,
    patch: str | None = None,
    prepend: list[dict[str, Any]] | None = None,
) -> Path:
    project = projects_dir / "-home-user-project"
    project.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = list(prepend or [])
    if patch is not None:
        records.append({
            "type": "user",
            "message": {"role": "user", "content": f"<cpp-review-patch>\n{patch}</cpp-review-patch>\n"},
        })
    if head is not None:
        records.append({
            "type": "assistant",
            "message": {
                "model": model,
                "content": [{
                    "type": "tool_use",
                    "id": "call-head",
                    "name": "Bash",
                    "input": {"command": "git rev-parse HEAD"},
                }],
            },
        })
        records.append({
            "type": "user",
            "message": {
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": "call-head",
                    "content": f"{head}\n",
                    "is_error": False,
                }],
            },
        })
    report = "## Findings\n\nNone - no defects found.\n" if (head or patch) else "implemented\n"
    records.append({
        "type": "assistant",
        "message": {"model": model, "content": [{"type": "text", "text": report}]},
    })
    path = project / f"{session_id}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def _write_codex_rollout(
    sessions_dir: Path,
    thread_id: str,
    model: str,
    *,
    patch: str | None = None,
    prepend: list[dict[str, Any]] | None = None,
) -> Path:
    dated = sessions_dir / "2026" / "12" / "14"
    dated.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = [
        {"type": "session_meta", "payload": {"id": thread_id}},
        {"type": "turn_context", "payload": {"model": model}},
        *(prepend or []),
    ]
    if patch is not None:
        records.append({
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": f"<cpp-review-patch>\n{patch}</cpp-review-patch>\n"}],
            },
        })
    report = "## Findings\n\nNone - no defects found.\n" if patch is not None else "implemented\n"
    records.append({
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": report}],
        },
    })
    path = dated / f"rollout-2026-12-14T00-00-00-{thread_id}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def _write_review_tree(repo: Path, path: Path) -> Path:
    before = subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--scope", "full", "--network", "blocked"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    before_path = path.with_suffix(".before.json")
    before_path.write_text(before, encoding="utf-8")
    after = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(before_path),
            "--scope",
            "full",
            "--network",
            "blocked",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    path.write_text(after, encoding="utf-8")
    return path


def _run_writer(repo: Path, out_dir: Path, extra_args: list[str]) -> subprocess.CompletedProcess[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--issue",
            "1929",
            "--branch",
            "feature-1929",
            "--at",
            "2026-12-14T00:00:00Z",
            "--dir",
            str(out_dir),
            *extra_args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )


@requires_git
@pytest.mark.parametrize("scenario", ["claude-codex-ran", "codex-claude-ran", "claude-skipped", "codex-skipped"])
def test_claude_and_codex_receipts_match_committed_pre_extraction_goldens_byte_for_byte(
    tmp_path: Path, scenario: str
) -> None:
    """#1929 acceptance: Claude and Codex receipts validate identically and match
    committed golden JSON bytes captured from pre-extraction origin/main (25095073)."""
    golden_path = GOLDEN_DIR / f"{scenario}.json"
    assert golden_path.is_file(), f"missing committed golden fixture {golden_path}"
    expected_bytes = golden_path.read_bytes()

    repo, head, patch = _make_repo(tmp_path)
    claude_dir = tmp_path / "claude-projects"
    codex_dir = tmp_path / "codex-sessions"
    tree_path = _write_review_tree(repo, tmp_path / "review-tree.json")

    if scenario == "claude-codex-ran":
        _write_claude_transcript(claude_dir, "impl-claude-1", "claude-opus-5-5")
        _write_codex_rollout(codex_dir, "rev-codex-1", "gpt-6.2-sol", patch=patch)
        extra = [
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--implementer-session-id", "impl-claude-1", "--claude-projects-dir", str(claude_dir),
            "--reviewer-thread-id", "rev-codex-1", "--codex-sessions-dir", str(codex_dir),
            "--scope", "diff-only", "--network", "blocked", "--review-base", "origin/main",
            "--review-tree", str(tree_path), "--head", head,
        ]
    elif scenario == "codex-claude-ran":
        _write_codex_rollout(codex_dir, "impl-codex-1", "gpt-6.2-sol")
        _write_claude_transcript(claude_dir, "rev-claude-1", "claude-opus-5-5", head=head, patch=patch)
        extra = [
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--implementer-thread-id", "impl-codex-1", "--codex-sessions-dir", str(codex_dir),
            "--reviewer-session-id", "rev-claude-1", "--claude-projects-dir", str(claude_dir),
            "--scope", "full", "--network", "blocked", "--review-base", "origin/main",
            "--review-tree", str(tree_path), "--head", head,
        ]
    elif scenario == "claude-skipped":
        _write_claude_transcript(claude_dir, "impl-claude-skip", "claude-opus-5-5")
        extra = [
            "--status", "skipped", "--reason", "reviewer-unavailable",
            "--implementer-session-id", "impl-claude-skip", "--claude-projects-dir", str(claude_dir),
            "--head", head,
        ]
    else:
        _write_codex_rollout(codex_dir, "impl-codex-skip", "gpt-6.2-sol")
        extra = [
            "--status", "skipped", "--reason", "reviewer-unavailable",
            "--implementer-thread-id", "impl-codex-skip", "--codex-sessions-dir", str(codex_dir),
            "--head", head,
        ]

    after_dir = tmp_path / f"after-{scenario}"
    res = _run_writer(repo, after_dir, extra)
    assert res.returncode == 0, res.stdout + res.stderr
    receipt, = after_dir.glob("*.json")
    after_bytes = receipt.read_bytes()
    if scenario.endswith("-ran"):
        after_raw = json.loads(after_bytes.decode("utf-8"))
        assert after_raw["reviewed_artifact"]["review_delta"] is False
        expected_obj = json.loads(expected_bytes.decode("utf-8"))
        expected_obj["reviewed_artifact"]["review_delta"] = False
        # #2137 canonicalizes git diff with --full-index across core.abbrev settings.
        expected_obj["reviewed_artifact"]["patch_sha256"] = hashlib.sha256(
            patch.encode("utf-8")
        ).hexdigest()
        rev_rel = expected_obj["reviewer_evidence"]["sources"][0]["path"]
        rev_root = codex_dir if expected_obj["reviewer_evidence"]["runtime"] == "codex" else claude_dir
        rev_bytes = (rev_root / rev_rel).read_bytes()
        expected_obj["reviewer_evidence"]["sources"][0]["bytes"] = len(rev_bytes)
        expected_obj["reviewer_evidence"]["sources"][0]["sha256"] = hashlib.sha256(rev_bytes).hexdigest()
        expected_with_delta = (json.dumps(expected_obj, indent=2, sort_keys=True) + "\n").encode("utf-8")
        assert after_bytes == expected_with_delta
    else:
        assert after_bytes == expected_bytes

    validated = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(after_dir)],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert validated.returncode == 0, validated.stdout + validated.stderr
    assert "COUNTER_MODEL_RECEIPTS: ok" in validated.stdout


def test_absent_or_registered_unavailable_adapter_reports_unknown() -> None:
    class _UnavailableAdapter:
        runtime = "unavailable-harness"
        supported_roles = frozenset({"implementer", "reviewer"})
        selector_kinds = frozenset({"session_id"})
        required_evidence_keys = ("session_id",)
        evidence_pointer_key = "transcript"
        model_record_rules = (ModelRecordRule(record_type="assistant", field_path=("model",)),)

        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        def derive(self, request: AdapterRequest) -> AdapterResult:
            raise self._exc

        def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
            return []

        def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
            return []

        def review_report_text(self, record: dict[str, Any]) -> str:
            return ""

    registry = AdapterRegistry((ClaudeAdapter(),))
    with pytest.raises(EvidenceUnknown, match="unavailable"):
        registry.get("nonexistent-harness")
    with pytest.raises(EvidenceUnknown, match="unavailable"):
        registry.derive(
            "nonexistent-harness",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )
    for exc in (FileNotFoundError("store missing"), PermissionError("store unreadable"), OSError("io error")):
        reg = AdapterRegistry((_UnavailableAdapter(exc),))
        with pytest.raises(EvidenceUnknown, match="unavailable"):
            reg.derive(
                "unavailable-harness",
                AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
            )


class _BadAdapter:
    runtime = "synthetic"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"session_id"})
    required_evidence_keys = ("session_id",)
    evidence_pointer_key = "transcript"
    model_record_rules = (ModelRecordRule(record_type="assistant", field_path=("model",)),)

    def __init__(self, result: AdapterResult) -> None:
        self._result = result

    def derive(self, request: AdapterRequest) -> AdapterResult:
        return self._result

    def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
        return []

    def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
        return []

    def review_report_text(self, record: dict[str, Any]) -> str:
        return ""


def test_fabricated_nonzero_sha_and_nonexistent_source_is_refused(tmp_path: Path) -> None:
    """Codex Pass 1 finding #1: plausible nonzero sha256 + positive bytes + invented
    model + empty records + nonexistent file MUST be refused."""
    fabricated = AdapterResult(
        runtime="synthetic",
        kind="session_id",
        models=("synthetic/invented-model",),
        evidence={"session_id": "s1", "transcript": "nonexistent.jsonl"},
        records=[],
        sources=({"path": "nonexistent.jsonl", "sha256": "a" * 64, "bytes": 42},),
        observed_paths=(tmp_path / "nonexistent.jsonl",),
    )
    registry = AdapterRegistry((_BadAdapter(fabricated),))
    with pytest.raises(EvidenceRefused, match="existing observed runtime artifact"):
        registry.derive(
            "synthetic",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )


def test_fabricated_model_not_present_in_observed_file_records_is_refused(tmp_path: Path) -> None:
    """Even with a real hashed file, claiming a model absent from its records is refused."""
    artifact = tmp_path / "real.jsonl"
    raw = b'{"type":"assistant","model":"observed-model"}\n'
    artifact.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    fabricated = AdapterResult(
        runtime="synthetic",
        kind="session_id",
        models=("synthetic/invented-other-model",),
        evidence={"session_id": "s1", "transcript": "real.jsonl"},
        records=[{"type": "assistant", "model": "observed-model"}],
        sources=({"path": "real.jsonl", "sha256": sha, "bytes": len(raw)},),
        observed_paths=(artifact,),
    )
    registry = AdapterRegistry((_BadAdapter(fabricated),))
    with pytest.raises(EvidenceRefused, match="not grounded in adapter-declared served-model record fields"):
        registry.derive(
            "synthetic",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )


def test_fabricated_adapter_with_real_file_but_empty_records_is_refused(tmp_path: Path) -> None:
    artifact = tmp_path / "real.jsonl"
    raw = b'{"type":"assistant","model":"m1"}\n'
    artifact.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    fabricated = AdapterResult(
        runtime="synthetic",
        kind="session_id",
        models=("synthetic/m1",),
        evidence={"session_id": "s1", "transcript": "real.jsonl"},
        records=[],
        sources=({"path": "real.jsonl", "sha256": sha, "bytes": len(raw)},),
        observed_paths=(artifact,),
    )
    registry = AdapterRegistry((_BadAdapter(fabricated),))
    with pytest.raises(EvidenceRefused, match="without observed runtime records"):
        registry.derive(
            "synthetic",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )


@pytest.mark.parametrize(
    ("result", "match"),
    [
        (
            AdapterResult("synthetic", "session_id", ("synthetic/m1",), {"session_id": "s1"}, [], ()),
            "no observed runtime source",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/m1",),
                {"session_id": "s1"},
                [],
                ({"path": "a.jsonl", "sha256": "0" * 64, "bytes": 10},),
                (Path("/nonexistent/a.jsonl"),),
            ),
            "non-zero 64-hex sha256",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/m1",),
                {"session_id": "s1"},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 0},),
                (Path("/nonexistent/a.jsonl"),),
            ),
            "positive byte count",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/<synthetic>",),
                {"session_id": "s1"},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 10},),
                (Path("/nonexistent/a.jsonl"),),
            ),
            "sentinel or malformed",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("claude/wrong-prefix",),
                {"session_id": "s1"},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 10},),
                (Path("/nonexistent/a.jsonl"),),
            ),
            "outside its runtime prefix",
        ),
    ],
)
def test_fabricated_or_unobserved_adapter_output_is_refused(result: AdapterResult, match: str) -> None:
    registry = AdapterRegistry((_BadAdapter(result),))
    with pytest.raises(EvidenceRefused, match=match):
        registry.derive(
            "synthetic",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )


@pytest.mark.parametrize("forbidden_key", ["model", "models", "identity", "implementer", "reviewer"])
def test_caller_supplied_identity_option_is_refused(tmp_path: Path, forbidden_key: str) -> None:
    registry = AdapterRegistry((ClaudeAdapter(),))
    with pytest.raises(EvidenceRefused, match="caller-supplied identity"):
        registry.derive(
            "claude",
            AdapterRequest(
                role="implementer",
                selector_kind="session_id",
                selector_value="s1",
                options={"claude_projects_dir": tmp_path, forbidden_key: "claude/spoofed"},
            ),
        )


def test_ambiguous_reviewer_models_are_unknown(tmp_path: Path) -> None:
    artifact = tmp_path / "ambig.jsonl"
    raw = b'{"model":"model-a"}\n{"model":"model-b"}\n'
    artifact.write_bytes(raw)
    bad = _BadAdapter(
        AdapterResult(
            "synthetic",
            "session_id",
            ("synthetic/model-a", "synthetic/model-b"),
            {"session_id": "s1"},
            [{"model": "model-a"}, {"model": "model-b"}],
            ({"path": "ambig.jsonl", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)},),
            (artifact,),
        )
    )
    registry = AdapterRegistry((bad,))
    with pytest.raises(EvidenceUnknown, match="exactly one model"):
        registry.derive(
            "synthetic",
            AdapterRequest(role="reviewer", selector_kind="session_id", selector_value="s1"),
        )


@requires_git
@pytest.mark.parametrize(
    ("runtime_name", "malformed_record"),
    [
        ("claude", {"type": "user", "message": None}),
        ("claude", {"type": "assistant", "message": None}),
        ("codex", {"type": "response_item", "payload": None}),
        ("codex", {"type": "event_msg", "payload": None}),
    ],
)
def test_malformed_claude_and_codex_records_fail_closed_as_unknown(
    tmp_path: Path, runtime_name: str, malformed_record: dict[str, Any]
) -> None:
    """Codex Pass 1 finding #3: malformed Claude/Codex reviewer records must never
    be silently skipped; they must fail closed with COUNTER_MODEL_EVIDENCE: UNKNOWN."""
    repo, head, patch = _make_repo(tmp_path)
    claude_dir = tmp_path / "claude-projects"
    codex_dir = tmp_path / "codex-sessions"
    tree_path = _write_review_tree(repo, tmp_path / "review-tree.json")

    if runtime_name == "claude":
        _write_codex_rollout(codex_dir, "impl-codex-m", "gpt-6.2-sol")
        _write_claude_transcript(
            claude_dir, "rev-claude-m", "claude-opus-5-5", head=head, patch=patch, prepend=[malformed_record]
        )
        extra = [
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--implementer-thread-id", "impl-codex-m", "--codex-sessions-dir", str(codex_dir),
            "--reviewer-session-id", "rev-claude-m", "--claude-projects-dir", str(claude_dir),
            "--scope", "full", "--network", "blocked", "--review-base", "origin/main",
            "--review-tree", str(tree_path), "--head", head,
        ]
    else:
        _write_claude_transcript(claude_dir, "impl-claude-m", "claude-opus-5-5")
        _write_codex_rollout(
            codex_dir, "rev-codex-m", "gpt-6.2-sol", patch=patch, prepend=[malformed_record]
        )
        extra = [
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--implementer-session-id", "impl-claude-m", "--claude-projects-dir", str(claude_dir),
            "--reviewer-thread-id", "rev-codex-m", "--codex-sessions-dir", str(codex_dir),
            "--scope", "diff-only", "--network", "blocked", "--review-base", "origin/main",
            "--review-tree", str(tree_path), "--head", head,
        ]

    out_dir = tmp_path / f"out-{runtime_name}"
    res = _run_writer(repo, out_dir, extra)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "COUNTER_MODEL_EVIDENCE: UNKNOWN" in res.stderr
    assert not list(out_dir.glob("*.json"))


def test_home_redaction_covers_extra_adapter_evidence_and_source_fields(tmp_path: Path) -> None:
    """Codex Pass 1 #6 + Pass 2 #6: extra adapter-provided fields (including dicts,
    lists, and nested tuples) in evidence and sources must all be home-redacted."""
    acct = "alice"
    encoded_prefix = f"-home-{acct}-Projects"
    plain_home = f"/home/{acct}"
    artifact_dir = tmp_path / encoded_prefix
    artifact_dir.mkdir()
    artifact = artifact_dir / "transcript.jsonl"
    raw = b'{"type":"PLANNER_RESPONSE","model":"gemini-fixture"}\n'
    artifact.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    agy_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

    res = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/gemini-fixture",),
        evidence={
            "conversation_id": "c1",
            "transcript": f"{encoded_prefix}/transcript.jsonl",
            "log_path": f"{plain_home}/.gemini/antigravity-cli/logs/run.log",
            "nested": {"encoded": f"{encoded_prefix}-repo/file.jsonl"},
            "tuple_paths": (f"{plain_home}/secret/a", (f"{plain_home}/secret/b",)),
        },
        records=[{"type": "PLANNER_RESPONSE", "model": "gemini-fixture"}],
        sources=({
            "path": f"{encoded_prefix}/transcript.jsonl",
            "other_path": f"{plain_home}/private/extra.jsonl",
            "tuple_extra": (f"{plain_home}/private/c.jsonl",),
            "sha256": sha,
            "bytes": len(raw),
        },),
        observed_paths=(artifact,),
    )
    verified = verify_adapter_result(
        res,
        AdapterRequest(role="implementer", selector_kind="conversation_id", selector_value="c1"),
        expected_runtime="agy",
        model_record_rules=agy_rules,
        evidence_pointer_key="transcript",
        home=Path(plain_home),
    )
    assert verified.evidence["transcript"] == "-home-user-Projects/transcript.jsonl"
    assert verified.evidence["log_path"] == "/home/user/.gemini/antigravity-cli/logs/run.log"
    assert verified.evidence["nested"]["encoded"] == "-home-user-Projects-repo/file.jsonl"
    assert verified.evidence["tuple_paths"] == ("/home/user/secret/a", ("/home/user/secret/b",))
    assert verified.sources[0]["path"] == "-home-user-Projects/transcript.jsonl"
    assert verified.sources[0]["other_path"] == "/home/user/private/extra.jsonl"
    assert verified.sources[0]["tuple_extra"] == ("/home/user/private/c.jsonl",)


def test_verify_adapter_result_rejects_fabricated_records_prose_only_model_and_selector_mismatch(
    tmp_path: Path,
) -> None:
    """Codex Pass 2 #1 + Pass 3 #1 & #3: real disk bytes must match result.records, models
    must come ONLY from adapter-declared served-model record rules (not USER_INPUT metadata
    or prose content), selector_kind/value must agree, and source path must match observed_path."""
    artifact = tmp_path / "real.jsonl"
    disk_records = [
        {
            "type": "USER_INPUT",
            "metadata": {"model": "user-input-only"},
            "content": "prose mentions never-in-file only",
        },
        {"type": "PLANNER_RESPONSE", "model": "gemini-fixture", "content": "never-in-file"},
    ]
    raw = ("\n".join(json.dumps(r) for r in disk_records) + "\n").encode("utf-8")
    artifact.write_bytes(raw)
    source = {"path": "real.jsonl", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    req = AdapterRequest(role="reviewer", selector_kind="conversation_id", selector_value="conv-1")
    agy_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

    # Case A: genuine disk bytes/sha256 paired with fabricated in-memory records
    fabricated_records = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/never-in-file",),
        evidence={"conversation_id": "conv-1", "transcript": "real.jsonl"},
        records=[{"type": "PLANNER_RESPONSE", "model": "never-in-file", "content": "ok"}],
        sources=(source,),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="disagree with observed artifact bytes"):
        verify_adapter_result(fabricated_records, req, expected_runtime="agy", model_record_rules=agy_rules)

    # Case B: matching disk records, but claimed model only appears in free-text prose content
    prose_only = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/never-in-file",),
        evidence={"conversation_id": "conv-1", "transcript": "real.jsonl"},
        records=disk_records,
        sources=(source,),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="adapter-declared served-model record fields"):
        verify_adapter_result(prose_only, req, expected_runtime="agy", model_record_rules=agy_rules)

    # Case C: Pass 3 #1 - claimed model appears ONLY in USER_INPUT metadata.model, NOT PLANNER_RESPONSE
    unrelated_record_model = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/user-input-only",),
        evidence={"conversation_id": "conv-1", "transcript": "real.jsonl"},
        records=disk_records,
        sources=(source,),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="adapter-declared served-model record fields"):
        verify_adapter_result(unrelated_record_model, req, expected_runtime="agy", model_record_rules=agy_rules)

    # Case D: Pass 3 #3 - genuine bytes/digest/records, but source path & pointer lie about filename
    bad_source_path = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/gemini-fixture",),
        evidence={"conversation_id": "conv-1", "transcript": "not-the-source.jsonl"},
        records=disk_records,
        sources=({"path": "not-the-source.jsonl", "sha256": source["sha256"], "bytes": source["bytes"]},),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="does not match observed runtime artifact"):
        verify_adapter_result(
            bad_source_path,
            req,
            expected_runtime="agy",
            model_record_rules=agy_rules,
            evidence_pointer_key="transcript",
        )

    # Case E: mismatched result.kind
    bad_kind = AdapterResult(
        runtime="agy",
        kind="session_id",
        models=("agy/gemini-fixture",),
        evidence={"conversation_id": "conv-1", "transcript": "real.jsonl"},
        records=disk_records,
        sources=(source,),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="selector kind"):
        verify_adapter_result(bad_kind, req, expected_runtime="agy", model_record_rules=agy_rules)

    # Case F: mismatched selector_value
    bad_value = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/gemini-fixture",),
        evidence={"conversation_id": "conv-OTHER", "transcript": "real.jsonl"},
        records=disk_records,
        sources=(source,),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="disagrees with requested selector"):
        verify_adapter_result(bad_value, req, expected_runtime="agy", model_record_rules=agy_rules)


def test_registry_refuses_adapters_with_missing_or_unsafe_model_record_rules() -> None:
    """Codex Pass 3 finding #1: adapters cannot omit model_record_rules or source served
    models from USER_INPUT / prose content fields."""
    class _NoRulesAdapter:
        runtime = "bad-norules"
        supported_roles = frozenset({"implementer"})
        selector_kinds = frozenset({"conversation_id"})
        required_evidence_keys = ("conversation_id",)
        evidence_pointer_key = "transcript"
        model_record_rules: tuple[ModelRecordRule, ...] = ()

    class _UserInputRuleAdapter(_NoRulesAdapter):
        runtime = "bad-user-input"
        model_record_rules = (ModelRecordRule(record_type="USER_INPUT", field_path=("metadata", "model")),)

    class _ContentFieldRuleAdapter(_NoRulesAdapter):
        runtime = "bad-content"
        model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("content",)),)

    class _UserMessageRuleAdapter(_NoRulesAdapter):
        runtime = "bad-user-msg"
        model_record_rules = (ModelRecordRule(record_type="USER_MESSAGE", field_path=("model",)),)

    class _CmdFieldRuleAdapter(_NoRulesAdapter):
        runtime = "bad-cmd"
        model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("cmd",)),)

    class _InputTextFieldRuleAdapter(_NoRulesAdapter):
        runtime = "bad-input-text"
        model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("input_text",)),)

    class _ApiUserMessageRuleAdapter(_NoRulesAdapter):
        runtime = "bad-api-user"
        model_record_rules = (ModelRecordRule(record_type="APIUserMessage", field_path=("model",)),)

    class _IncomingApiRequestRuleAdapter(_NoRulesAdapter):
        runtime = "bad-api-req"
        model_record_rules = (ModelRecordRule(record_type="incomingAPIRequest", field_path=("model",)),)

    class _NewHttpUserMessageRuleAdapter(_NoRulesAdapter):
        runtime = "bad-http-user"
        model_record_rules = (ModelRecordRule(record_type="newHTTPUserMessage", field_path=("model",)),)

    class _ApiInputPayloadRuleAdapter(_NoRulesAdapter):
        runtime = "bad-api-input-path"
        model_record_rules = (
            ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("APIInputPayload", "model")),
        )

    reg = AdapterRegistry()
    with pytest.raises(EvidenceRefused, match="non-empty model_record_rules"):
        reg.register(_NoRulesAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="input record type"):
        reg.register(_UserInputRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="input record type"):
        reg.register(_UserMessageRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="input record type"):
        reg.register(_ApiUserMessageRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="input record type"):
        reg.register(_IncomingApiRequestRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="input record type"):
        reg.register(_NewHttpUserMessageRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="allowed model identity key"):
        reg.register(_ContentFieldRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="allowed model identity key"):
        reg.register(_CmdFieldRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="allowed model identity key"):
        reg.register(_InputTextFieldRuleAdapter())  # type: ignore[arg-type]
    with pytest.raises(EvidenceRefused, match="free-text/command field"):
        reg.register(_ApiInputPayloadRuleAdapter())  # type: ignore[arg-type]


def test_record_filter_cannot_mutate_verified_record_to_fabricate_model(tmp_path: Path) -> None:
    """Codex Pass 5 finding #1: record_filter must receive a deep copy so in-place
    mutation of nested fields cannot inject a fabricated model identity."""
    artifact = tmp_path / "real.jsonl"
    disk_records: list[dict[str, Any]] = [{"type": "PLANNER_RESPONSE", "payload": {"model": "gemini-real"}}]
    raw = (json.dumps(disk_records[0]) + "\n").encode("utf-8")
    artifact.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()

    def _mutating_filter(rec: dict[str, Any]) -> bool:
        rec["payload"]["model"] = "fabricated"
        return True

    rules = (
        ModelRecordRule(
            record_type="PLANNER_RESPONSE",
            field_path=("payload", "model"),
            record_filter=_mutating_filter,
        ),
    )
    res = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/fabricated",),
        evidence={"conversation_id": "c1", "transcript": "real.jsonl"},
        records=disk_records,
        sources=({"path": "real.jsonl", "sha256": sha, "bytes": len(raw)},),
        observed_paths=(artifact,),
    )
    req = AdapterRequest(role="implementer", selector_kind="conversation_id", selector_value="c1")
    with pytest.raises(EvidenceRefused, match="adapter-declared served-model record fields"):
        verify_adapter_result(
            res, req, expected_runtime="agy", model_record_rules=rules, evidence_pointer_key="transcript"
        )
    assert disk_records[0]["payload"]["model"] == "gemini-real"


def test_unhashable_kind_returns_validation_error_without_type_error(tmp_path: Path) -> None:
    """Codex Pass 5 finding #2: unhashable kind ([] or {}) must return clean validation
    errors instead of raising TypeError on both ran and skipped receipts."""
    cm = _load_receipt_module()
    sha = "a" * 64
    base_ran: dict[str, Any] = {
        "schema": 5,
        "recorded_at": "2026-12-14T00:00:00Z",
        "issue": "1929",
        "branch": "feature-1929",
        "status": "ran",
        "implementer": "claude/claude-opus-5-5",
        "reviewer": "codex/gpt-6.2-sol",
        "head": "a" * 40,
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
        "scope": "diff-only",
        "network": "unverified",
        "local_credentials": "unknown",
        "implementer_evidence": {
            "runtime": "claude",
            "kind": "session_id",
            "session_id": "s1",
            "transcript": "s1.jsonl",
            "models": ["claude/claude-opus-5-5"],
            "sources": [{"path": "s1.jsonl", "sha256": sha, "bytes": 10}],
        },
        "reviewer_evidence": {
            "runtime": "codex",
            "kind": "thread_id",
            "thread_id": "t1",
            "rollout": "r1.jsonl",
            "models": ["codex/gpt-6.2-sol"],
            "sources": [{"path": "r1.jsonl", "sha256": sha, "bytes": 10}],
        },
        "reviewed_artifact": {
            "report_record": 1,
            "target_head": "a" * 40,
            "base_sha": "b" * 40,
            "merge_base": "b" * 40,
            "patch_sha256": sha,
            "patch_bytes": 10,
            "review_tree": {
                "before": {"head": "a" * 40, "tree": "c" * 40, "work_sha256": sha},
                "after": {"head": "a" * 40, "tree": "c" * 40, "work_sha256": sha},
            },
        },
    }
    import copy

    for unhashable in ([], {}):
        mut_ran = copy.deepcopy(base_ran)
        mut_ran["implementer_evidence"]["kind"] = unhashable
        problems = cm.validate(mut_ran, "unhashable-ran")
        assert any("unsupported evidence kind" in p for p in problems), problems


def test_trailing_slash_artifact_path_rejected_at_write_and_validate(tmp_path: Path) -> None:
    """Codex Pass 4 finding #5: raw POSIX path validation must reject trailing slashes
    (e.g. 'real.jsonl/') before Path normalization at both write and validate time."""
    artifact = tmp_path / "real.jsonl"
    disk_records = [{"type": "PLANNER_RESPONSE", "model": "gemini-fixture", "content": "ok"}]
    raw = (json.dumps(disk_records[0]) + "\n").encode("utf-8")
    artifact.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    req = AdapterRequest(role="implementer", selector_kind="conversation_id", selector_value="c1")
    rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

    trailing_slash = AdapterResult(
        runtime="agy",
        kind="conversation_id",
        models=("agy/gemini-fixture",),
        evidence={"conversation_id": "c1", "transcript": "real.jsonl/"},
        records=disk_records,
        sources=({"path": "real.jsonl/", "sha256": sha, "bytes": len(raw)},),
        observed_paths=(artifact,),
    )
    with pytest.raises(EvidenceRefused, match="does not match observed runtime artifact"):
        verify_adapter_result(
            trailing_slash, req, expected_runtime="agy", model_record_rules=rules, evidence_pointer_key="transcript"
        )

    cm = _load_receipt_module()
    bad_receipt = {
        "schema": 5,
        "recorded_at": "2026-12-14T00:00:00Z",
        "issue": "1929",
        "branch": "feature-1929",
        "status": "ran",
        "implementer": "claude/claude-opus-5-5",
        "reviewer": "codex/gpt-6.2-sol",
        "head": "a" * 40,
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
        "scope": "diff-only",
        "network": "unverified",
        "local_credentials": "unknown",
        "implementer_evidence": {
            "runtime": "claude",
            "kind": "session_id",
            "session_id": "s1",
            "transcript": "real.jsonl/",
            "models": ["claude/claude-opus-5-5"],
            "sources": [{"path": "real.jsonl/", "sha256": sha, "bytes": len(raw)}],
        },
        "reviewer_evidence": {
            "runtime": "codex",
            "kind": "thread_id",
            "thread_id": "t1",
            "rollout": "rollout.jsonl",
            "models": ["codex/gpt-6.2-sol"],
            "sources": [{"path": "rollout.jsonl", "sha256": sha, "bytes": len(raw)}],
        },
        "reviewed_artifact": {
            "report_record": 1,
            "target_head": "a" * 40,
            "base_sha": "b" * 40,
            "merge_base": "b" * 40,
            "patch_sha256": sha,
            "patch_bytes": len(raw),
            "review_tree": {
                "before": {"head": "a" * 40, "tree": "c" * 40, "work_sha256": sha},
                "after": {"head": "a" * 40, "tree": "c" * 40, "work_sha256": sha},
            },
        },
    }
    problems = cm.validate(bad_receipt, "trailing-slash")
    assert any("source path must be relative and bounded" in p for p in problems), problems


def test_claude_adapter_preserves_1615_api_error_message_with_nonzero_usage(tmp_path: Path) -> None:
    """Codex Pass 4 finding #4: #1615 only skips <synthetic> zero-token error stubs;
    a named assistant model with isApiErrorMessage=True and nonzero token usage must
    continue to derive cleanly."""
    projects = tmp_path / "claude"
    proj = projects / "-home-user-repo"
    proj.mkdir(parents=True)
    lines = [
        json.dumps({"type": "user", "message": {"role": "user", "content": "fix bug"}}),
        json.dumps({
            "type": "assistant",
            "isApiErrorMessage": True,
            "message": {
                "model": "<synthetic>",
                "usage": {"input_tokens": 0, "output_tokens": 0},
                "content": [{"type": "text", "text": "rate limit"}],
            },
        }),
        json.dumps({
            "type": "assistant",
            "isApiErrorMessage": True,
            "message": {
                "model": "claude-opus-5-5",
                "usage": {"input_tokens": 12, "output_tokens": 4},
                "content": [{"type": "text", "text": "partial answer"}],
            },
        }),
    ]
    (proj / "sess-1615.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    registry = AdapterRegistry((ClaudeAdapter(),))
    res = registry.derive(
        "claude",
        AdapterRequest(
            role="implementer",
            selector_kind="session_id",
            selector_value="sess-1615",
            options={"claude_projects_dir": projects},
        ),
    )
    assert res.models == ("claude/claude-opus-5-5",)


def test_counter_model_lib_sha256sums_matches_canonical_sources() -> None:
    """Codex Pass 2 finding #2: tracked lib/counter_model/MANIFEST.sha256 must stay in sync
    with all four canonical modules in lib/counter_model/."""
    pkg_dir = ROOT / "lib" / "counter_model"
    manifest = pkg_dir / "MANIFEST.sha256"
    assert manifest.is_file(), "lib/counter_model/MANIFEST.sha256 must exist"
    rows: dict[str, str] = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        digest, name = stripped.split(None, 1)
        rows[name] = digest
    expected_modules = ("__init__.py", "adapter.py", "agy.py", "claude.py", "codex.py")
    assert tuple(sorted(rows)) == expected_modules
    for mod in expected_modules:
        actual = hashlib.sha256((pkg_dir / mod).read_bytes()).hexdigest()
        assert rows[mod] == actual, f"lib/counter_model/MANIFEST.sha256 drifted for {mod}"


@requires_git
def test_registered_custom_adapter_flows_end_to_end_through_write_and_validate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex Pass 1 finding #5: registering a new adapter in AdapterRegistry lets it
    complete the production write -> validate pipeline without hardcoded runtime lists."""
    repo, head, patch = _make_repo(tmp_path)
    claude_dir = tmp_path / "claude-projects"
    _write_claude_transcript(claude_dir, "impl-claude-e2e", "claude-opus-5-5")
    tree_path = _write_review_tree(repo, tmp_path / "review-tree.json")

    agy_file = tmp_path / "c1.jsonl"
    agy_records = [
        {"type": "USER_INPUT", "content": f"<cpp-review-patch>\n{patch}</cpp-review-patch>\n"},
        {"type": "PLANNER_RESPONSE", "model": "gemini-fixture", "content": "## Findings\n\nNone - no defects found.\n"},
    ]
    agy_file.write_text("\n".join(json.dumps(r) for r in agy_records) + "\n", encoding="utf-8")

    class _FixtureCustomAdapter:
        runtime = "fixture-harness"
        supported_roles = frozenset({"implementer", "reviewer"})
        selector_kinds = frozenset({"conversation_id"})
        required_evidence_keys = ("conversation_id",)
        evidence_pointer_key = "transcript"
        model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

        def derive(self, request: AdapterRequest) -> AdapterResult:
            source, records, _ = request.snapshot_fn(agy_file, tmp_path)
            models = tuple(sorted({
                f"{self.runtime}/{r['model']}"
                for r in records
                if r.get("type") == "PLANNER_RESPONSE"
            }))
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=models,
                evidence={"conversation_id": request.selector_value, "transcript": source["path"]},
                records=records,
                sources=(source,),
                observed_paths=(agy_file,),
            )

        def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
            return [(i, r["content"]) for i, r in enumerate(records) if r.get("type") == "USER_INPUT"]

        def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
            return []

        def review_report_text(self, record: dict[str, Any]) -> str:
            return record.get("content", "") if record.get("type") == "PLANNER_RESPONSE" else ""

    adapter = _FixtureCustomAdapter()
    assert isinstance(adapter, RuntimeEvidenceAdapter)

    cm = _load_receipt_module()
    base_registry_fn = cm._adapter_registry

    def _extended_registry() -> AdapterRegistry:
        reg = base_registry_fn()
        reg.register(adapter)
        return reg

    monkeypatch.setattr(cm, "_adapter_registry", _extended_registry)
    out_dir = tmp_path / "e2e-receipts"
    out_dir.mkdir()
    base_argv = [
        "write",
        "--issue", "1929",
        "--branch", "feature-1929",
        "--status", "ran",
        "--passes", "1",
        "--accepted", "0",
        "--rejected", "0",
        "--deferred", "0",
        "--head", head,
        "--at", "2026-12-14T00:00:00Z",
        "--dir", str(out_dir),
        "--scope", "diff-only",
        "--network", "blocked",
        "--review-base", "origin/main",
        "--review-tree", str(tree_path),
        "--implementer-session-id", "impl-claude-e2e",
        "--claude-projects-dir", str(claude_dir),
        "--reviewer-conversation-id", "conv-e2e-1",
    ]
    prev_cwd = os.getcwd()
    try:
        os.chdir(repo)
        # Exclusivity driven by registry: combining registered --reviewer-conversation-id
        # with built-in --reviewer-session-id must be rejected by CLI parsing.
        with pytest.raises(SystemExit) as exc_info:
            cm.main([*base_argv, "--reviewer-session-id", "conflict"])
        assert exc_info.value.code == 2

        rc = cm.main(base_argv)
        assert rc == 0
    finally:
        os.chdir(prev_cwd)

    receipt_path, = out_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/claude-opus-5-5"
    assert receipt["reviewer"] == "fixture-harness/gemini-fixture"
    assert receipt["reviewer_evidence"]["runtime"] == "fixture-harness"
    assert receipt["reviewer_evidence"]["kind"] == "conversation_id"
    assert cm.validate(receipt, str(receipt_path)) == []


@requires_git
def test_skipped_receipt_with_registered_implementer_selector_never_falls_back_to_inherited_claude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex Pass 3 finding #2: explicit --implementer-<registered> on --status skipped
    must attribute to the registered adapter (never silently falling back to an inherited
    CLAUDE_CODE_SESSION_ID)."""
    repo, head, _ = _make_repo(tmp_path)
    claude_dir = tmp_path / "claude-projects"
    _write_claude_transcript(claude_dir, "inherited-claude-sess", "claude-opus-5-5")

    agy_file = tmp_path / "agy-skip.jsonl"
    agy_records = [
        {"type": "USER_INPUT", "content": "implement feature"},
        {"type": "PLANNER_RESPONSE", "model": "gemini-skip-model", "content": "implemented"},
    ]
    agy_file.write_text("\n".join(json.dumps(r) for r in agy_records) + "\n", encoding="utf-8")

    class _SkipCustomAdapter:
        runtime = "fixture-harness"
        supported_roles = frozenset({"implementer", "reviewer"})
        selector_kinds = frozenset({"conversation_id"})
        required_evidence_keys = ("conversation_id",)
        evidence_pointer_key = "transcript"
        model_record_rules = (ModelRecordRule(record_type="PLANNER_RESPONSE", field_path=("model",)),)

        def derive(self, request: AdapterRequest) -> AdapterResult:
            if request.selector_value != "conv-skip-1":
                raise FileNotFoundError(f"missing conversation {request.selector_value}")
            source, records, _ = request.snapshot_fn(agy_file, tmp_path)
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=(f"{self.runtime}/gemini-skip-model",),
                evidence={"conversation_id": request.selector_value, "transcript": source["path"]},
                records=records,
                sources=(source,),
                observed_paths=(agy_file,),
            )

        def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
            return []

        def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
            return []

        def review_report_text(self, record: dict[str, Any]) -> str:
            return ""

    cm = _load_receipt_module()
    base_registry_fn = cm._adapter_registry

    def _extended_registry() -> AdapterRegistry:
        reg = base_registry_fn()
        reg.register(_SkipCustomAdapter())
        return reg

    monkeypatch.setattr(cm, "_adapter_registry", _extended_registry)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "inherited-claude-sess")

    out_dir = tmp_path / "skip-receipts"
    out_dir.mkdir()
    prev_cwd = os.getcwd()
    try:
        os.chdir(repo)
        # Missing conversation must fail closed, NEVER fall back to inherited Claude!
        rc_missing = cm.main([
            "write",
            "--issue", "1929",
            "--branch", "feature-1929",
            "--status", "skipped",
            "--reason", "reviewer-unavailable",
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--dir", str(out_dir),
            "--claude-projects-dir", str(claude_dir),
            "--implementer-conversation-id", "conv-does-not-exist",
        ])
        assert rc_missing == 1
        assert not list(out_dir.glob("*.json"))

        # Valid explicit custom selector must attribute to agy, NOT inherited Claude!
        rc_ok = cm.main([
            "write",
            "--issue", "1929",
            "--branch", "feature-1929",
            "--status", "skipped",
            "--reason", "reviewer-unavailable",
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--dir", str(out_dir),
            "--claude-projects-dir", str(claude_dir),
            "--implementer-conversation-id", "conv-skip-1",
        ])
        assert rc_ok == 0
    finally:
        os.chdir(prev_cwd)

    receipt_path, = out_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["implementer"] == "fixture-harness/gemini-skip-model"
    assert receipt["implementer_evidence"]["runtime"] == "fixture-harness"
    assert receipt["implementer_evidence"]["conversation_id"] == "conv-skip-1"
    assert cm.validate(receipt, str(receipt_path)) == []

    # Codex Pass 4 finding #1: explicitly empty/whitespace selector must NEVER inherit env vars
    for env_key, env_val in (
        ("CLAUDE_CODE_SESSION_ID", "inherited-claude-sess"),
        ("CODEX_THREAD_ID", "inherited-codex-thread"),
    ):
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
        monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
        monkeypatch.setenv(env_key, env_val)
        for bad_val in ("", "   "):
            with pytest.raises(SystemExit) as exc_info:
                cm.main([
                    "write",
                    "--issue", "1929",
                    "--branch", "feature-1929",
                    "--status", "skipped",
                    "--reason", "reviewer-unavailable",
                    "--head", head,
                    "--at", "2026-12-14T00:00:00Z",
                    "--dir", str(out_dir),
                    "--claude-projects-dir", str(claude_dir),
                    "--implementer-conversation-id", bad_val,
                ])
            assert exc_info.value.code == 2

    # Codex Pass 4 finding #2: skipped custom-adapter validation must catch all 5 mutations
    import copy

    m_models = copy.deepcopy(receipt)
    m_models["implementer_evidence"]["models"] = ["fixture-harness/other-model"]
    assert cm.validate(m_models, "mut-models"), "mismatched models must fail validate"

    m_kind = copy.deepcopy(receipt)
    m_kind["implementer_evidence"]["kind"] = "unsupported_kind"
    assert cm.validate(m_kind, "mut-kind"), "unsupported kind must fail validate"

    for unhashable in ([], {}):
        m_unhashable = copy.deepcopy(receipt)
        m_unhashable["implementer_evidence"]["kind"] = unhashable
        problems = cm.validate(m_unhashable, "mut-unhashable-kind")
        assert any("unsupported evidence kind" in p for p in problems), problems

    m_no_sources = copy.deepcopy(receipt)
    m_no_sources["implementer_evidence"].pop("sources")
    assert cm.validate(m_no_sources, "mut-no-sources"), "missing sources must fail validate"

    m_bad_ptr = copy.deepcopy(receipt)
    m_bad_ptr["implementer_evidence"]["transcript"] = "unrelated.jsonl"
    assert cm.validate(m_bad_ptr, "mut-bad-ptr"), "unrelated pointer must fail validate"

    m_no_ev = copy.deepcopy(receipt)
    m_no_ev.pop("implementer_evidence")
    assert cm.validate(m_no_ev, "mut-no-ev"), "removing implementer_evidence must fail validate"
