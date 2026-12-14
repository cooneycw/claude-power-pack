"""Tests for the native Antigravity (AGY) runtime-evidence adapter (#1886)."""

from __future__ import annotations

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
    AgyAdapter,
    EvidenceRefused,
    RuntimeEvidenceAdapter,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "counter-model-receipt.py"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="AGY receipt tests require git")

_FIXED_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-12-14T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-12-14T00:00:00Z",
}


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for key in (
        "CLAUDE_CODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_APP_DATA_DIR",
        "AGY_BRAIN_DIR",
    ):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def _git(repo: Path, *args: str) -> str:
    env = {**_clean_env(), **_FIXED_GIT_ENV}
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout


def _make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "sample.py").write_text("X = 1\n", encoding="utf-8")
    _git(repo, "add", "sample.py")
    _git(repo, "commit", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-b", "issue-1886-fixture")
    (repo / "sample.py").write_text("X = 2\n", encoding="utf-8")
    _git(repo, "add", "sample.py")
    _git(repo, "commit", "-m", "change")
    head = _git(repo, "rev-parse", "HEAD").strip()
    patch = subprocess.run(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", head],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    ).stdout
    return repo, head, patch


def _write_review_tree(repo: Path, dest: Path, scope: str = "full") -> Path:
    before = dest.parent / f"{dest.stem}-before.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(before)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(before),
            "--output",
            str(dest),
            "--scope",
            scope,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    )
    return dest


def _write_agy_logs(
    brain_dir: Path,
    conv_id: str,
    records: list[dict[str, Any]],
    *,
    filename: str = "transcript_full.jsonl",
    raw_extra: str = "",
) -> Path:
    logs_dir = brain_dir / conv_id / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / filename
    text = "\n".join(json.dumps(r) for r in records) + ("\n" if records else "") + raw_extra
    path.write_text(text, encoding="utf-8")
    return path


def _write_codex_rollout(
    sessions_dir: Path,
    thread_id: str,
    model: str,
    *,
    head: str | None = None,
) -> Path:
    dated = sessions_dir / "2026" / "12" / "14"
    dated.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = [
        {"type": "session_meta", "payload": {"id": thread_id}},
        {"type": "turn_context", "payload": {"model": model}},
    ]
    if head is not None:
        records.extend([
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "call-1",
                    "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call-1",
                    "output": json.dumps({"exit_code": 0, "output": f"{head}\n"}),
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "## Findings\n\nNone - no defects found.\n"}],
                },
            },
        ])
    else:
        records.append({
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Implemented."}],
            },
        })
    path = dated / f"rollout-2026-12-14T00-00-00-{thread_id}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def _agy_full_review_records(model: str, head: str) -> list[dict[str, Any]]:
    return [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "Review this commit"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": model,
            "tool_calls": [
                {"name": "read_file", "args": {"Path": "/tmp/sample.py"}},
                {"name": "run_command", "args": {"CommandLine": "git rev-parse HEAD"}},
            ],
        },
        {
            "type": "GENERIC",
            "source": "MODEL",
            "status": "DONE",
            "content": "Created At: 2026-12-14T00:00:00Z\nCompleted At: 2026-12-14T00:00:00Z\n1: X = 2\n",
        },
        {
            "type": "GENERIC",
            "source": "MODEL",
            "status": "DONE",
            "exit_code": 0,
            "content": (
                "Created At: 2026-12-14T00:00:00Z\n"
                "Completed At: 2026-12-14T00:00:01Z\n"
                "Command exited with code 0.\n\n"
                f"Command output:\n{head}\r\n"
            ),
        },
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": model,
            "content": "## Findings\n\nNone - no defects found.\n",
        },
    ]


def _run_cli(
    repo: Path,
    args: list[str],
    *,
    extra_env: dict[str, str] | None = None,
    python_flags: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *python_flags, str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(extra_env),
    )


def test_agy_adapter_conforms_to_protocol() -> None:
    adapter = AgyAdapter()
    assert isinstance(adapter, RuntimeEvidenceAdapter)
    assert adapter.runtime == "agy"
    assert adapter.selector_kinds == frozenset({"agy_conversation_id", "agy_transcript"})


@requires_git
def test_agy_implementer_and_codex_reviewer_write_validate_and_enrol(tmp_path: Path) -> None:
    """Core #1886 acceptance: AGY implementer + independent Codex reviewer produces a
    valid schema-5 receipt that validate and real enrolment both accept."""
    repo, head, _ = _make_repo(tmp_path)
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    tree_path = _write_review_tree(repo, tmp_path / "review-tree.json", scope="full")

    _write_agy_logs(
        brain_dir,
        "conv-impl-1",
        [
            {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "implement feature"},
            {
                "type": "PLANNER_RESPONSE",
                "source": "MODEL",
                "status": "DONE",
                "model": "gemini-4-neon-high[1m]",
                "content": "implemented",
            },
        ],
    )
    _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)

    receipt_dir = repo / "docs" / "measurements" / "counter-model"
    res = _run_cli(
        repo,
        [
            "write",
            "--dir", str(receipt_dir),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--passes", "1",
            "--accepted", "0",
            "--rejected", "0",
            "--deferred", "0",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree_path),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--agy-brain-dir", str(brain_dir),
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-agy-conversation-id", "conv-impl-1",
            "--reviewer-thread-id", "codex-rev-1",
        ],
        python_flags=("-O",),  # Verify PYTHONOPTIMIZE=1 works without relying on asserts
    )
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == 5
    assert receipt["implementer"] == "agy/gemini-4-neon-high"  # [1m] context tag stripped (#1710)
    assert receipt["reviewer"] == "codex/gpt-6.3-astra"
    assert receipt["implementer_evidence"]["runtime"] == "agy"
    assert receipt["implementer_evidence"]["kind"] == "agy_conversation_id"
    assert receipt["implementer_evidence"]["agy_conversation_id"] == "conv-impl-1"
    assert receipt["implementer_evidence"]["transcript"] == "conv-impl-1/.system_generated/logs/transcript_full.jsonl"

    val = _run_cli(repo, ["validate", "--dir", str(receipt_dir)])
    assert val.returncode == 0, val.stdout + val.stderr
    assert "COUNTER_MODEL_RECEIPTS: ok" in val.stdout

    # Track the receipt and confirm real enrolment accepts it
    _git(repo, "add", str(receipt_path.relative_to(repo)))
    _git(repo, "commit", "-m", "record genuine AGY+Codex receipt")
    enrol = _run_cli(repo, ["enrolment", "--root", str(repo), "--branch", "issue-1886-fixture", "--mode", "enrolment"])
    assert enrol.returncode == 10, enrol.stdout + enrol.stderr
    assert "FLOW_FINISH_GATE_COUNTER_MODEL: receipt:" in enrol.stdout


@requires_git
def test_codex_implementer_and_agy_full_and_diff_only_reviewer_directions(tmp_path: Path) -> None:
    """AGY works as a reviewer in both full-scope (HEAD probe) and diff-only (patch frame)
    modes, via both --reviewer-agy-conversation-id and --reviewer-agy-transcript."""
    repo, head, patch = _make_repo(tmp_path)
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")

    # Full-scope via conversation id
    _write_agy_logs(brain_dir, "conv-rev-full", _agy_full_review_records("gemini-4-neon-high", head))
    tree_full = _write_review_tree(repo, tmp_path / "tree-full.json", scope="full")
    out_full = tmp_path / "out-full"
    res_full = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_full),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree_full),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--agy-brain-dir", str(brain_dir),
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-1",
            "--reviewer-agy-conversation-id", "conv-rev-full",
        ],
    )
    assert res_full.returncode == 0, res_full.stdout + res_full.stderr
    r_full = json.loads(next(out_full.glob("*.json")).read_text(encoding="utf-8"))
    assert r_full["reviewer"] == "agy/gemini-4-neon-high"
    assert r_full["reviewed_artifact"]["method"] == "runtime-head"
    assert _run_cli(repo, ["validate", "--dir", str(out_full)]).returncode == 0

    # Diff-only via explicit --reviewer-agy-transcript file path
    transcript_file = tmp_path / "explicit-review.jsonl"
    diff_records = [
        {
            "type": "USER_INPUT",
            "source": "USER_EXPLICIT",
            "content": f"Review patch:\n<cpp-review-patch>\n{patch}</cpp-review-patch>\n",
        },
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "model": "gemini-4-neon-high",
            "content": "## Findings\n\nNone - no defects found.\n",
        },
    ]
    transcript_file.write_text("\n".join(json.dumps(r) for r in diff_records) + "\n", encoding="utf-8")
    tree_diff = _write_review_tree(repo, tmp_path / "tree-diff.json", scope="diff-only")
    out_diff = tmp_path / "out-diff"
    res_diff = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_diff),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "diff-only",
            "--network", "unverified",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree_diff),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-1",
            "--reviewer-agy-transcript", str(transcript_file),
        ],
    )
    assert res_diff.returncode == 0, res_diff.stdout + res_diff.stderr
    r_diff = json.loads(next(out_diff.glob("*.json")).read_text(encoding="utf-8"))
    assert r_diff["reviewer_evidence"]["kind"] == "agy_transcript"
    assert r_diff["reviewer_evidence"]["transcript"] == "explicit-review.jsonl"
    assert _run_cli(repo, ["validate", "--dir", str(out_diff)]).returncode == 0


@pytest.mark.parametrize(
    "bad_id",
    ["../escape", "a/b", "a\\b", "..", ".", "conv\x00id", " conv-1", "conv-1 "],
)
def test_agy_conversation_id_rejects_traversal_and_path_separators(tmp_path: Path, bad_id: str) -> None:
    brain_dir = tmp_path / "agy-brain"
    brain_dir.mkdir()
    reg = AdapterRegistry((AgyAdapter(),))
    with pytest.raises(EvidenceRefused, match="invalid AGY conversation id"):
        reg.derive(
            "agy",
            AdapterRequest(
                role="implementer",
                selector_kind="agy_conversation_id",
                selector_value=bad_id,
                options={"agy_brain_dir": brain_dir},
            ),
        )


def test_agy_conversation_rejects_symlink_escape(tmp_path: Path) -> None:
    brain_dir = tmp_path / "agy-brain"
    brain_dir.mkdir()
    outside = tmp_path / "outside"
    logs = outside / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    (logs / "transcript_full.jsonl").write_text(
        json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "model": "gemini-4-neon-high"}) + "\n",
        encoding="utf-8",
    )
    (brain_dir / "symlink-conv").symlink_to(outside)

    reg = AdapterRegistry((AgyAdapter(),))
    with pytest.raises(EvidenceRefused, match="must not be a symlink"):
        reg.derive(
            "agy",
            AdapterRequest(
                role="implementer",
                selector_kind="agy_conversation_id",
                selector_value="symlink-conv",
                options={"agy_brain_dir": brain_dir},
            ),
        )

    # Symlinked transcript file inside a regular conversation directory is also refused
    real_logs = brain_dir / "real-conv" / ".system_generated" / "logs"
    real_logs.mkdir(parents=True)
    (real_logs / "transcript_full.jsonl").symlink_to(logs / "transcript_full.jsonl")
    with pytest.raises(EvidenceRefused, match="must not be a symlink"):
        reg.derive(
            "agy",
            AdapterRequest(
                role="implementer",
                selector_kind="agy_conversation_id",
                selector_value="real-conv",
                options={"agy_brain_dir": brain_dir},
            ),
        )


@requires_git
def test_agy_prefers_transcript_full_and_fails_closed_on_truncated_compact_review(tmp_path: Path) -> None:
    """Conversation-id lookup prefers untruncated transcript_full.jsonl over compact
    transcript.jsonl; explicit compact transcript.jsonl with truncated reviewer fields
    fails closed as UNKNOWN rather than silently accepting partial data."""
    repo, head, _ = _make_repo(tmp_path)
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
    tree = _write_review_tree(repo, tmp_path / "tree.json", scope="full")

    truncated_records = [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "Review"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "model": "gemini-4-neon-high",
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git rev-parse HEAD"}}],
            "truncated_fields": ["tool_calls"],
        },
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "model": "gemini-4-neon-high",
            "content": "## Findings\n\nNone - no defects found.\n",
        },
    ]
    compact_path = _write_agy_logs(brain_dir, "conv-both", truncated_records, filename="transcript.jsonl")
    _write_agy_logs(brain_dir, "conv-both", _agy_full_review_records("gemini-4-neon-high", head))

    # Passing compact transcript.jsonl explicitly MUST fail closed due to truncated tool_calls
    out_bad = tmp_path / "out-bad"
    res_bad = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_bad),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-1",
            "--reviewer-agy-transcript", str(compact_path),
        ],
    )
    assert res_bad.returncode == 1
    assert "truncated" in res_bad.stderr.lower()
    assert not list(out_bad.glob("*.json"))

    # Resolving by conversation id selects transcript_full.jsonl and succeeds cleanly
    out_ok = tmp_path / "out-ok"
    res_ok = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_ok),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--agy-brain-dir", str(brain_dir),
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-1",
            "--reviewer-agy-conversation-id", "conv-both",
        ],
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr


@requires_git
def test_agy_ambient_env_resolution_and_multi_env_ambiguity_and_empty_flag_refusal(tmp_path: Path) -> None:
    """ANTIGRAVITY_CONVERSATION_ID resolves when alone, refuses when combined with
    CLAUDE_CODE_SESSION_ID or CODEX_THREAD_ID, and explicit empty AGY flags fail closed."""
    repo, head, _ = _make_repo(tmp_path)
    brain_dir = tmp_path / "agy-brain"
    _write_agy_logs(
        brain_dir,
        "conv-ambient-1",
        [{"type": "PLANNER_RESPONSE", "source": "MODEL", "model": "gemini-4-neon-high", "content": "done"}],
    )

    base_skip = [
        "write",
        "--issue", "1886",
        "--branch", "issue-1886-fixture",
        "--status", "skipped",
        "--reason", "reviewer-unavailable",
        "--head", head,
        "--at", "2026-12-14T00:00:00Z",
        "--agy-brain-dir", str(brain_dir),
    ]

    # Ambient ANTIGRAVITY_CONVERSATION_ID alone succeeds and validates cleanly
    out_ambient = tmp_path / "out-ambient"
    res_ok = _run_cli(
        repo,
        [*base_skip, "--dir", str(out_ambient)],
        extra_env={"ANTIGRAVITY_CONVERSATION_ID": "conv-ambient-1"},
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    receipt = json.loads(next(out_ambient.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "agy/gemini-4-neon-high"
    assert _run_cli(repo, ["validate", "--dir", str(out_ambient)]).returncode == 0

    # Ambiguous env (ANTIGRAVITY_CONVERSATION_ID + CODEX_THREAD_ID) refuses
    out_ambig = tmp_path / "out-ambig"
    res_ambig = _run_cli(
        repo,
        [*base_skip, "--dir", str(out_ambig)],
        extra_env={"ANTIGRAVITY_CONVERSATION_ID": "conv-ambient-1", "CODEX_THREAD_ID": "codex-1"},
    )
    assert res_ambig.returncode == 1
    assert "ambiguous implementer" in res_ambig.stderr
    assert not list(out_ambig.glob("*.json"))

    # Explicit empty AGY flags refuse immediately (never inheriting env or becoming Path("."))
    for flag in ("--implementer-agy-conversation-id", "--implementer-agy-transcript"):
        res_empty = _run_cli(
            repo,
            [*base_skip, "--dir", str(tmp_path / "out-empty"), flag, ""],
            extra_env={"ANTIGRAVITY_CONVERSATION_ID": "conv-ambient-1"},
        )
        assert res_empty.returncode == 2, res_empty.stdout + res_empty.stderr


@requires_git
def test_agy_multi_model_implementer_set_and_self_review_overlap_refusal(tmp_path: Path) -> None:
    """Multi-model AGY implementer retains its full sorted set; a reviewer overlapping
    any retained model is refused."""
    repo, head, _ = _make_repo(tmp_path)
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    tree = _write_review_tree(repo, tmp_path / "tree.json", scope="full")

    _write_agy_logs(
        brain_dir,
        "conv-multi",
        [
            {"type": "PLANNER_RESPONSE", "source": "MODEL", "model": "gemini-4-neon-high", "content": "step 1"},
            {"type": "PLANNER_RESPONSE", "source": "MODEL", "model": "gemini-3-flash", "content": "step 2"},
        ],
    )
    _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)
    _write_agy_logs(brain_dir, "conv-rev-overlap", _agy_full_review_records("gemini-3-flash", head))

    # Independent Codex reviewer succeeds with multi-model implementers list
    out_ok = tmp_path / "out-multi-ok"
    res_ok = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_ok),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--agy-brain-dir", str(brain_dir),
            "--codex-sessions-dir", str(sessions_dir),
            "--implementer-agy-conversation-id", "conv-multi",
            "--reviewer-thread-id", "codex-rev-1",
        ],
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    receipt = json.loads(next(out_ok.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementers"] == ["agy/gemini-3-flash", "agy/gemini-4-neon-high"]
    assert _run_cli(repo, ["validate", "--dir", str(out_ok)]).returncode == 0

    # Overlapping AGY reviewer (gemini-3-flash) is refused
    out_overlap = tmp_path / "out-overlap"
    res_overlap = _run_cli(
        repo,
        [
            "write",
            "--dir", str(out_overlap),
            "--issue", "1886",
            "--branch", "issue-1886-fixture",
            "--status", "ran",
            "--scope", "full",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
            "--review-base", "origin/main",
            "--review-tree", str(tree),
            "--head", head,
            "--at", "2026-12-14T00:00:00Z",
            "--agy-brain-dir", str(brain_dir),
            "--implementer-agy-conversation-id", "conv-multi",
            "--reviewer-agy-conversation-id", "conv-rev-overlap",
        ],
    )
    assert res_overlap.returncode == 1
    assert "overlaps" in res_overlap.stderr.lower()
    assert not list(out_overlap.glob("*.json"))
