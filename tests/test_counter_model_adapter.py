"""Generic runtime-evidence adapter interface and parity tests (issue #1929)."""

from __future__ import annotations

import hashlib
import json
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
    RuntimeEvidenceAdapter,
    verify_adapter_result,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/counter-model-receipt.py"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="receipt parity tests require git")


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.PIPE).strip()


def _make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "fixture@example.invalid")
    _git(repo, "config", "user.name", "Fixture")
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
) -> Path:
    project = projects_dir / "-home-fixture-project"
    project.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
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
) -> Path:
    dated = sessions_dir / "2026" / "12" / "14"
    dated.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = [
        {"type": "session_meta", "payload": {"id": thread_id}},
        {"type": "turn_context", "payload": {"model": model}},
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


def _pre_extraction_script(tmp_path: Path) -> Path | None:
    """Load the pre-#1929 scripts/counter-model-receipt.py from origin/main when reachable."""
    probe = subprocess.run(
        ["git", "show", "origin/main:scripts/counter-model-receipt.py"],
        cwd=ROOT,
        capture_output=True,
    )
    if probe.returncode != 0 or b"from lib.counter_model" in probe.stdout:
        return None
    dest = tmp_path / "pre1929" / "scripts" / "counter-model-receipt.py"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(probe.stdout)
    return dest


def _run_writer(script: Path, repo: Path, out_dir: Path, extra_args: list[str]) -> bytes:
    out_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            sys.executable,
            str(script),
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
    assert res.returncode == 0, res.stdout + res.stderr
    receipts = list(out_dir.glob("*.json"))
    assert len(receipts) == 1
    return receipts[0].read_bytes()


@requires_git
@pytest.mark.parametrize("scenario", ["claude-codex-ran", "codex-claude-ran", "claude-skipped", "codex-skipped"])
def test_claude_and_codex_receipts_are_byte_identical_before_and_after_extraction(
    tmp_path: Path, scenario: str
) -> None:
    """#1929 acceptance: Claude and Codex receipts validate identically and match
    pre-extraction output byte-for-byte on identical fixtures."""
    repo, head, patch = _make_repo(tmp_path)
    claude_dir = tmp_path / "claude-projects"
    codex_dir = tmp_path / "codex-sessions"
    tree_path = _write_review_tree(repo, tmp_path / "review-tree.json")

    if scenario == "claude-codex-ran":
        _write_claude_transcript(claude_dir, "impl-claude-1", "claude-opus-5-5")
        _write_codex_rollout(codex_dir, "rev-codex-1", "gpt-6.2-sol", patch=patch)
        extra = [
            "--status",
            "ran",
            "--passes",
            "1",
            "--accepted",
            "0",
            "--rejected",
            "0",
            "--deferred",
            "0",
            "--implementer-session-id",
            "impl-claude-1",
            "--claude-projects-dir",
            str(claude_dir),
            "--reviewer-thread-id",
            "rev-codex-1",
            "--codex-sessions-dir",
            str(codex_dir),
            "--scope",
            "diff-only",
            "--network",
            "blocked",
            "--review-base",
            "origin/main",
            "--review-tree",
            str(tree_path),
            "--head",
            head,
        ]
    elif scenario == "codex-claude-ran":
        _write_codex_rollout(codex_dir, "impl-codex-1", "gpt-6.2-sol")
        _write_claude_transcript(claude_dir, "rev-claude-1", "claude-opus-5-5", head=head, patch=patch)
        extra = [
            "--status",
            "ran",
            "--passes",
            "1",
            "--accepted",
            "0",
            "--rejected",
            "0",
            "--deferred",
            "0",
            "--implementer-thread-id",
            "impl-codex-1",
            "--codex-sessions-dir",
            str(codex_dir),
            "--reviewer-session-id",
            "rev-claude-1",
            "--claude-projects-dir",
            str(claude_dir),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--review-base",
            "origin/main",
            "--review-tree",
            str(tree_path),
            "--head",
            head,
        ]
    elif scenario == "claude-skipped":
        _write_claude_transcript(claude_dir, "impl-claude-skip", "claude-opus-5-5")
        extra = [
            "--status",
            "skipped",
            "--reason",
            "reviewer-unavailable",
            "--implementer-session-id",
            "impl-claude-skip",
            "--claude-projects-dir",
            str(claude_dir),
            "--head",
            head,
        ]
    else:
        _write_codex_rollout(codex_dir, "impl-codex-skip", "gpt-6.2-sol")
        extra = [
            "--status",
            "skipped",
            "--reason",
            "reviewer-unavailable",
            "--implementer-thread-id",
            "impl-codex-skip",
            "--codex-sessions-dir",
            str(codex_dir),
            "--head",
            head,
        ]

    after_dir = tmp_path / f"after-{scenario}"
    after_bytes = _run_writer(SCRIPT, repo, after_dir, extra)

    validated = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(after_dir)],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert validated.returncode == 0, validated.stdout + validated.stderr
    assert "COUNTER_MODEL_RECEIPTS: ok" in validated.stdout

    parsed = json.loads(after_bytes)
    assert parsed["issue"] == "1929"
    assert parsed["branch"] == "feature-1929"
    assert parsed["head"] == head

    pre_script = _pre_extraction_script(tmp_path)
    if pre_script is not None:
        before_bytes = _run_writer(pre_script, repo, tmp_path / f"before-{scenario}", extra)
        assert after_bytes == before_bytes


def test_absent_or_unavailable_adapter_reports_unknown() -> None:
    registry = AdapterRegistry((ClaudeAdapter(),))
    with pytest.raises(EvidenceUnknown, match="unavailable"):
        registry.get("nonexistent-harness")
    with pytest.raises(EvidenceUnknown, match="unavailable"):
        registry.derive(
            "nonexistent-harness",
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )


class _BadAdapter:
    runtime = "synthetic"
    supported_roles = frozenset({"implementer", "reviewer"})
    selector_kinds = frozenset({"session_id"})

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


@pytest.mark.parametrize(
    ("result", "match"),
    [
        (
            AdapterResult("synthetic", "session_id", ("synthetic/m1",), {}, [], ()),
            "no observed runtime source",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/m1",),
                {},
                [],
                ({"path": "a.jsonl", "sha256": "0" * 64, "bytes": 10},),
            ),
            "non-zero 64-hex sha256",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/m1",),
                {},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 0},),
            ),
            "positive byte count",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("synthetic/<synthetic>",),
                {},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 10},),
            ),
            "sentinel or malformed",
        ),
        (
            AdapterResult(
                "synthetic",
                "session_id",
                ("claude/wrong-prefix",),
                {},
                [],
                ({"path": "a.jsonl", "sha256": "a" * 64, "bytes": 10},),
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


def test_ambiguous_reviewer_models_are_unknown() -> None:
    bad = _BadAdapter(
        AdapterResult(
            "synthetic",
            "session_id",
            ("synthetic/model-a", "synthetic/model-b"),
            {},
            [],
            ({"path": "a.jsonl", "sha256": "b" * 64, "bytes": 25},),
        )
    )
    registry = AdapterRegistry((bad,))
    with pytest.raises(EvidenceUnknown, match="exactly one model"):
        registry.derive(
            "synthetic",
            AdapterRequest(role="reviewer", selector_kind="session_id", selector_value="s1"),
        )


def test_interface_supports_new_adapter_plug_in_with_home_redaction(tmp_path: Path) -> None:
    """Proves #1886 (AGY) can implement RuntimeEvidenceAdapter cleanly on this seam."""
    artifact = tmp_path / "transcript.jsonl"
    raw = b'{"type":"PLANNER_RESPONSE","model":"gemini-fixture"}\n'
    artifact.write_bytes(raw)

    class _FixtureAgyAdapter:
        runtime = "agy"
        supported_roles = frozenset({"implementer", "reviewer"})
        selector_kinds = frozenset({"conversation_id"})

        def derive(self, request: AdapterRequest) -> AdapterResult:
            source, records, _ = request.snapshot_fn(artifact, None)
            model = records[0]["model"]
            return AdapterResult(
                runtime=self.runtime,
                kind=request.selector_kind,
                models=(f"agy/{model}",),
                evidence={
                    "conversation_id": request.selector_value,
                    "transcript": "/home/alice/.gemini/antigravity-cli/brain/c1/transcript.jsonl",
                },
                records=records,
                sources=(source,),
            )

        def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
            return []

        def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
            return []

        def review_report_text(self, record: dict[str, Any]) -> str:
            return ""

    adapter = _FixtureAgyAdapter()
    assert isinstance(adapter, RuntimeEvidenceAdapter)
    registry = AdapterRegistry((ClaudeAdapter(), adapter))
    res = registry.derive(
        "agy",
        AdapterRequest(role="implementer", selector_kind="conversation_id", selector_value="c1"),
        home=Path("/home/alice"),
    )
    assert res.models == ("agy/gemini-fixture",)
    assert res.sources[0]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert res.evidence["transcript"] == "/home/user/.gemini/antigravity-cli/brain/c1/transcript.jsonl"
    assert res.evidence["runtime"] == "agy"
    assert res.evidence["models"] == ["agy/gemini-fixture"]


def test_verify_adapter_result_rejects_mismatched_evidence_models() -> None:
    res = AdapterResult(
        runtime="synthetic",
        kind="session_id",
        models=("synthetic/real",),
        evidence={"models": ["synthetic/other"]},
        records=[],
        sources=({"path": "x.jsonl", "sha256": "c" * 64, "bytes": 8},),
    )
    with pytest.raises(EvidenceRefused, match="evidence models disagree"):
        verify_adapter_result(
            res,
            AdapterRequest(role="implementer", selector_kind="session_id", selector_value="s1"),
        )
