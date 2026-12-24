"""Bound CLI version and AGY measured-flag provenance in counter-model receipts (#2230).

Verifies that:
- AGY run packets (``agy-run/1`` and ``agy-run-exec/1``) and Claude review packets
  (``claude-run/1``) can be supplied via ``--reviewer-agy-packet``,
  ``--implementer-agy-packet``, and ``--reviewer-claude-packet`` (standalone or paired
  with explicit conversation/session selectors).
- ``write`` validates the packet once (no symlinks), cross-checks conversation/session
  identity, role/command, and ``source.head``, prepends the packet to ``sources`` while
  keeping the transcript last, and records ``run_packet``, ``cli_version``, and (for
  AGY only) strict boolean ``cli_version_measured``.
- ``validate`` enforces all-or-nothing shape offline (without retroactively re-judging
  historical ``cli_version_measured`` against a future ``AGY_MEASURED_VERSIONS``) and,
  when given a packet path, re-reads it and refuses any digest, version, measured-flag,
  or identity disagreement.
- All 665+ committed historical receipts under ``docs/measurements/counter-model``
  continue to validate unchanged.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lib import agy_run, claude_run
from tests.test_agy_run import ENV, make_fake, plan
from tests.test_agy_run import repo as agy_fixture_repo  # noqa: F401 - pytest fixture
from tests.test_counter_model_agy import (
    _agy_full_review_records,
    _git,
    _make_repo,
    _run_cli,
    _write_agy_logs,
    _write_codex_rollout,
    _write_review_tree,
)

requires_git = pytest.mark.skipif(
    shutil.which("git") is None, reason="git absent in the CI validate image"
)

ROOT = Path(__file__).resolve().parents[1]
CM_SCRIPT = ROOT / "scripts" / "counter-model-receipt.py"
COMMITTED_RECEIPTS_DIR = ROOT / "docs" / "measurements" / "counter-model"

_UNMEASURED_AGY = "9.9.9"
_CLAUDE_VERSION = "2.1.322 (Claude Code)"


def _write_claude_review_session(
    projects_dir: Path, session_id: str, model: str, patch_bytes: bytes, *, answer: str
) -> Path:
    proj = projects_dir / "fixture-proj"
    proj.mkdir(parents=True, exist_ok=True)
    transcript = proj / f"{session_id}.jsonl"
    patch_text = patch_bytes.decode("utf-8")
    user_text = f"Review this diff.\n<cpp-review-patch>\n{patch_text}</cpp-review-patch>"
    records = [
        {
            "type": "user",
            "message": {"role": "user", "content": [{"type": "text", "text": user_text}]},
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "model": model,
                "content": [{"type": "text", "text": answer}],
            },
        },
    ]
    transcript.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return transcript


def _write_claude_packet(
    packet_path: Path,
    *,
    session_id: str,
    projects_dir: Path,
    model: str,
    head: str,
    patch_bytes: bytes,
    cli_version: str = _CLAUDE_VERSION,
    answer: str = "## Findings\n\nNone - no defects found.\n",
) -> Path:
    packet: dict[str, Any] = {
        "schema": claude_run.PACKET_SCHEMA,
        "command": "code-review",
        "cli_version": cli_version,
        "session_id": session_id,
        "claude_projects_dir": str(projects_dir),
        "model": f"claude/{model}",
        "provenance": "session-persisted",
        "network": False,
        "read_only_layers": sorted(claude_run.ALL_LAYERS),
        "answer": answer,
        "tools": [],
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "source": {
            "root": "/tmp/fixture-repo",
            "head": head,
            "base": "origin/main",
            "patch_sha256": hashlib.sha256(patch_bytes).hexdigest(),
            "omitted": [],
        },
    }
    claude_run.validate_packet(packet)
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return packet_path


def _canonical_patch(repo: Path) -> bytes:
    out = subprocess.run(
        [sys.executable, str(CM_SCRIPT), "review-patch", "--base", "origin/main"],
        cwd=repo,
        capture_output=True,
        check=True,
    )
    return out.stdout


@requires_git
def test_agy_unmeasured_9_9_9_packet_writes_validates_renders_and_enrols(
    agy_fixture_repo, tmp_path: Path, capfd,  # noqa: F811
) -> None:
    """Stub AGY 9.9.9 produces a bound receipt with cli_version=9.9.9 and cli_version_measured=False."""
    assert _UNMEASURED_AGY not in agy_run.AGY_MEASURED_VERSIONS
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    conv_id = "conv-rev-2230-unmeasured"
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    run_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)
    _out, err = capfd.readouterr()
    assert "AGY_RUN_WARNING: agy version '9.9.9' is not in measured versions" in err

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    # Bind packet's source.head to the reviewed target repo head.
    packet = dict(run_res.packet)
    packet["source"] = dict(packet["source"], head=head)
    agy_run.validate_packet(packet)
    packet_path = tmp_path / "agy-review-packet.json"
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"

    # Standalone --reviewer-agy-packet resolves conversation_id automatically.
    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-fixture",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
        "--reviewer-agy-packet", str(packet_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    rev_ev = receipt["reviewer_evidence"]
    assert receipt["schema"] == 5
    assert receipt["reviewer"] == "agy/gemini-4-neon-high"
    assert rev_ev["agy_conversation_id"] == conv_id
    assert rev_ev["cli_version"] == _UNMEASURED_AGY
    assert rev_ev["cli_version_measured"] is False
    assert rev_ev["run_packet"] == packet_path.name
    assert len(rev_ev["sources"]) == 2
    assert rev_ev["sources"][0]["path"] == packet_path.name
    assert rev_ev["sources"][0]["sha256"] == hashlib.sha256(packet_path.read_bytes()).hexdigest()
    assert rev_ev["sources"][-1]["path"] == rev_ev["transcript"]

    # Offline validate and live packet-bound validate both accept it.
    assert _run_cli(target, ["validate", "--dir", str(receipt_dir)]).returncode == 0
    live_val = _run_cli(target, [
        "validate", "--file", str(receipt_path), "--reviewer-agy-packet", str(packet_path),
    ])
    assert live_val.returncode == 0, live_val.stdout + live_val.stderr

    # Render surfaces Reviewer CLI version and measured flag.
    rendered = _run_cli(target, ["render", "--required", "--receipt", str(receipt_path)])
    assert rendered.returncode == 0, rendered.stdout + rendered.stderr
    assert "Reviewer CLI: 9.9.9 (measured=false)" in rendered.stdout

    # Enrolment passes cleanly.
    _git(target, "add", str(receipt_path.relative_to(target)))
    _git(target, "commit", "-m", "record bound agy 9.9.9 receipt")
    enrol = _run_cli(target, [
        "enrolment", "--root", str(target), "--branch", "issue-2230-fixture", "--mode", "enrolment",
    ])
    assert enrol.returncode == 10, enrol.stdout + enrol.stderr


@requires_git
def test_validate_refuses_receipt_disagreeing_with_agy_packet(
    agy_fixture_repo, tmp_path: Path,  # noqa: F811
) -> None:
    """validate rejects tampered cli_version, cli_version_measured, or packet digest against the packet."""
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    conv_id = "conv-rev-2230-tamper"
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    run_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    packet = dict(run_res.packet)
    packet["source"] = dict(packet["source"], head=head)
    packet_path = tmp_path / "agy-review.json"
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"

    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-fixture",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
        "--reviewer-agy-conversation-id", conv_id,
        "--reviewer-agy-packet", str(packet_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    original = json.loads(receipt_path.read_text(encoding="utf-8"))

    # 1. Tamper cli_version to a different version.
    tampered_ver = json.loads(json.dumps(original))
    tampered_ver["reviewer_evidence"]["cli_version"] = agy_run.AGY_MEASURED_VERSIONS[0]
    ver_file = tmp_path / "tampered-version.json"
    ver_file.write_text(json.dumps(tampered_ver), encoding="utf-8")
    bad_ver = _run_cli(target, ["validate", "--file", str(ver_file), "--reviewer-agy-packet", str(packet_path)])
    assert bad_ver.returncode == 1
    assert "cli_version" in bad_ver.stdout

    # 2. Tamper cli_version_measured to True.
    tampered_meas = json.loads(json.dumps(original))
    tampered_meas["reviewer_evidence"]["cli_version_measured"] = True
    meas_file = tmp_path / "tampered-measured.json"
    meas_file.write_text(json.dumps(tampered_meas), encoding="utf-8")
    bad_meas = _run_cli(target, ["validate", "--file", str(meas_file), "--reviewer-agy-packet", str(packet_path)])
    assert bad_meas.returncode == 1
    assert "cli_version_measured" in bad_meas.stdout

    # 3. Offline validate refuses unbacked cli_version without run_packet source.
    unbacked = json.loads(json.dumps(original))
    unbacked["reviewer_evidence"].pop("run_packet")
    unbacked["reviewer_evidence"]["sources"] = [unbacked["reviewer_evidence"]["sources"][-1]]
    unbacked_file = tmp_path / "unbacked.json"
    unbacked_file.write_text(json.dumps(unbacked), encoding="utf-8")
    bad_unbacked = _run_cli(target, ["validate", "--file", str(unbacked_file)])
    assert bad_unbacked.returncode == 1
    assert "run_packet" in bad_unbacked.stdout

    # 4. Offline validate refuses non-bool cli_version_measured.
    non_bool = json.loads(json.dumps(original))
    non_bool["reviewer_evidence"]["cli_version_measured"] = 0
    non_bool_file = tmp_path / "non-bool.json"
    non_bool_file.write_text(json.dumps(non_bool), encoding="utf-8")
    bad_bool = _run_cli(target, ["validate", "--file", str(non_bool_file)])
    assert bad_bool.returncode == 1
    assert "cli_version_measured" in bad_bool.stdout

    # 5. Future-compat: offline validate accepts historical measured=False even for a currently measured version.
    future_compat = json.loads(json.dumps(original))
    future_compat["reviewer_evidence"]["cli_version"] = agy_run.AGY_MEASURED_VERSIONS[0]
    future_compat["reviewer_evidence"]["cli_version_measured"] = False
    fc_file = tmp_path / "future-compat.json"
    fc_file.write_text(json.dumps(future_compat), encoding="utf-8")
    ok_fc = _run_cli(target, ["validate", "--file", str(fc_file)])
    assert ok_fc.returncode == 0, ok_fc.stdout + ok_fc.stderr


@requires_git
def test_write_refuses_mismatched_conversation_head_and_symlinked_agy_packet(
    agy_fixture_repo, tmp_path: Path,  # noqa: F811
) -> None:
    """write refuses mismatched conversation_id, mismatched source.head, and symlinked packets."""
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    conv_id = "conv-rev-2230-good"
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    run_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    packet = dict(run_res.packet)
    packet["source"] = dict(packet["source"], head=head)
    packet_path = tmp_path / "agy-review.json"
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_agy_logs(brain_dir, "conv-other", _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"

    base_args = [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-fixture",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
    ]

    # 1. Mismatched conversation_id.
    bad_conv = _run_cli(target, [*base_args, "--reviewer-agy-conversation-id", "conv-other",
                                 "--reviewer-agy-packet", str(packet_path)])
    assert bad_conv.returncode == 1
    assert "conversation_id" in bad_conv.stderr

    # 2. Symlinked packet refused.
    link_pkt = tmp_path / "link-packet.json"
    link_pkt.symlink_to(packet_path)
    bad_link = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(link_pkt)])
    assert bad_link.returncode == 1
    assert "symlink" in bad_link.stderr.lower()

    # 3. Mismatched source.head refused.
    wrong_head_pkt = dict(packet)
    wrong_head_pkt["source"] = dict(packet["source"], head="0" * 40)
    wrong_head_path = tmp_path / "wrong-head.json"
    wrong_head_path.write_text(json.dumps(wrong_head_pkt, indent=2) + "\n", encoding="utf-8")
    bad_head = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(wrong_head_path)])
    assert bad_head.returncode == 1
    assert "head" in bad_head.stderr.lower()


@requires_git
def test_claude_reviewer_packet_writes_validates_renders_and_refuses_mismatch(tmp_path: Path) -> None:
    """--reviewer-claude-packet binds cli_version + run_packet (and refuses cli_version_measured)."""
    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    patch_bytes = _canonical_patch(target)
    projects_dir = tmp_path / "claude-projects"
    sessions_dir = tmp_path / "codex-sessions"
    session_id = "11111111-2222-3333-4444-555555555555"
    answer = "## Findings\n\nNone - no defects found.\n"
    _write_claude_review_session(projects_dir, session_id, "claude-opus-5-5", patch_bytes, answer=answer)
    _write_codex_rollout(sessions_dir, "codex-impl-claude-2230", "gpt-6.3-astra", head=head)
    packet_path = _write_claude_packet(
        tmp_path / "claude-review.json",
        session_id=session_id,
        projects_dir=projects_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=patch_bytes,
        answer=answer,
    )
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="diff-only")
    receipt_dir = target / "docs" / "measurements" / "counter-model"

    # Standalone --reviewer-claude-packet auto-resolves session_id and claude_projects_dir.
    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-claude",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "diff-only", "--network", "unverified",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-claude-2230",
        "--reviewer-claude-packet", str(packet_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    rev_ev = receipt["reviewer_evidence"]
    assert receipt["reviewer"] == "claude/claude-opus-5-5"
    assert rev_ev["session_id"] == session_id
    assert rev_ev["cli_version"] == _CLAUDE_VERSION
    assert "cli_version_measured" not in rev_ev
    assert rev_ev["run_packet"] == packet_path.name
    assert len(rev_ev["sources"]) == 2
    assert rev_ev["sources"][0]["path"] == packet_path.name
    assert rev_ev["sources"][-1]["path"] == rev_ev["transcript"]

    assert _run_cli(target, ["validate", "--file", str(receipt_path)]).returncode == 0
    assert _run_cli(target, [
        "validate", "--file", str(receipt_path), "--reviewer-claude-packet", str(packet_path),
    ]).returncode == 0

    rendered = _run_cli(target, ["render", "--receipt", str(receipt_path)])
    assert rendered.returncode == 0, rendered.stdout + rendered.stderr
    assert f"Reviewer CLI: {_CLAUDE_VERSION}" in rendered.stdout

    # Offline validate refuses cli_version_measured on Claude runtime.
    with_measured = json.loads(json.dumps(receipt))
    with_measured["reviewer_evidence"]["cli_version_measured"] = True
    wm_file = tmp_path / "claude-with-measured.json"
    wm_file.write_text(json.dumps(with_measured), encoding="utf-8")
    bad_wm = _run_cli(target, ["validate", "--file", str(wm_file)])
    assert bad_wm.returncode == 1
    assert "cli_version_measured" in bad_wm.stdout

    # Live validate refuses tampered cli_version against Claude packet.
    tampered = json.loads(json.dumps(receipt))
    tampered["reviewer_evidence"]["cli_version"] = "9.9.9 (Claude Code)"
    t_file = tmp_path / "claude-tampered.json"
    t_file.write_text(json.dumps(tampered), encoding="utf-8")
    bad_t = _run_cli(target, ["validate", "--file", str(t_file), "--reviewer-claude-packet", str(packet_path)])
    assert bad_t.returncode == 1
    assert "cli_version" in bad_t.stdout


@requires_git
def test_all_committed_historical_receipts_validate_unchanged() -> None:
    """All 665+ committed receipts under docs/measurements/counter-model stay valid."""
    res = subprocess.run(
        [sys.executable, str(CM_SCRIPT), "validate", "--dir", str(COMMITTED_RECEIPTS_DIR)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "COUNTER_MODEL_RECEIPTS: ok" in res.stdout
    assert shutil.which("python3") is not None


@requires_git
def test_agy_measured_reviewer_and_implementer_exec_packets(
    agy_fixture_repo, tmp_path: Path,  # noqa: F811
) -> None:
    """Measured AGY reviewer packet (measured=true) and AGY exec implementer packet bind cleanly."""
    measured_ver = agy_run.AGY_MEASURED_VERSIONS[0]
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    rev_conv = "conv-rev-2230-measured"
    impl_conv = "conv-impl-2230-exec"
    fake = make_fake(tmp_path / "agy-stub", version=measured_ver, conversation_id=rev_conv)
    run_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    rev_packet = dict(run_res.packet)
    rev_packet["source"] = dict(rev_packet["source"], head=head)
    agy_run.validate_packet(rev_packet)
    rev_packet_path = tmp_path / "agy-rev-measured.json"
    rev_packet_path.write_text(json.dumps(rev_packet, indent=2) + "\n", encoding="utf-8")

    exec_packet: dict[str, Any] = {
        "schema": agy_run.EXEC_PACKET_SCHEMA,
        "command": "exec",
        "agy_version": _UNMEASURED_AGY,
        "agy_version_measured": False,
        "cwd": str(target),
        "requested_mode": agy_run.EXEC_REQUESTED_MODE,
        "provenance": agy_run.PROVENANCE,
        "model": None,
        "network": agy_run.EXEC_NETWORK_POSTURE,
        "answer": "Implemented changes.",
        "conversation_id": impl_conv,
        "tool_attempts": 0,
        "tool_errors": 0,
        "tools": [],
        "web_tools_used": [],
    }
    agy_run.validate_exec_packet(exec_packet)
    exec_packet_path = tmp_path / "agy-impl-exec.json"
    exec_packet_path.write_text(json.dumps(exec_packet, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, rev_conv, _agy_full_review_records("gemini-4-neon-high", head))
    _write_agy_logs(brain_dir, impl_conv, [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "implement"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": "gemini-4-carbon-high",
            "content": "ok",
        },
    ])
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    _write_codex_rollout(sessions_dir, "codex-rev-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")

    # 1. Measured AGY reviewer receipt renders (measured=true).
    rev_dir = tmp_path / "counter-model-rev"
    res_rev = _run_cli(target, [
        "write", "--dir", str(rev_dir), "--issue", "2230", "--branch", "issue-2230-measured",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:01Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
        "--reviewer-agy-packet", str(rev_packet_path),
    ])
    assert res_rev.returncode == 0, res_rev.stdout + res_rev.stderr
    rev_receipt_path, = rev_dir.glob("*.json")
    rendered = _run_cli(target, ["render", "--required", "--receipt", str(rev_receipt_path)])
    assert rendered.returncode == 0, rendered.stdout + rendered.stderr
    assert f"Reviewer CLI: {measured_ver} (measured=true)" in rendered.stdout

    # 2. Implementer AGY exec packet (standalone) binds implementer_evidence.
    impl_dir = tmp_path / "counter-model-impl"
    res_impl = _run_cli(target, [
        "write", "--dir", str(impl_dir), "--issue", "2230", "--branch", "issue-2230-exec",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:02Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-agy-packet", str(exec_packet_path),
        "--reviewer-thread-id", "codex-rev-2230",
    ])
    assert res_impl.returncode == 0, res_impl.stdout + res_impl.stderr
    impl_receipt_path, = impl_dir.glob("*.json")
    impl_receipt = json.loads(impl_receipt_path.read_text(encoding="utf-8"))
    assert impl_receipt["implementer"] == "agy/gemini-4-carbon-high"
    assert impl_receipt["implementer_evidence"]["cli_version"] == _UNMEASURED_AGY
    assert impl_receipt["implementer_evidence"]["cli_version_measured"] is False
    assert impl_receipt["implementer_evidence"]["run_packet"] == exec_packet_path.name
    assert _run_cli(target, [
        "validate", "--file", str(impl_receipt_path), "--implementer-agy-packet", str(exec_packet_path),
    ]).returncode == 0

    # 3. Modifying the packet on disk causes live validate to fail on digest mismatch.
    tampered_disk = dict(exec_packet, answer="Modified after receipt write.")
    tampered_path = tmp_path / "agy-impl-exec-modified.json"
    tampered_path.write_text(json.dumps(tampered_disk, indent=2) + "\n", encoding="utf-8")
    bad_digest = _run_cli(target, [
        "validate", "--file", str(impl_receipt_path), "--implementer-agy-packet", str(tampered_path),
    ])
    assert bad_digest.returncode == 1
    assert "digest/size disagrees" in bad_digest.stdout


@requires_git
def test_refuses_ask_packet_forged_measured_wrong_pairing_and_dir_packet_flag(
    agy_fixture_repo, tmp_path: Path,  # noqa: F811
) -> None:
    """Refuse /agy:ask packet as reviewer, forged measured flag, wrong pairing, and --dir packet flag."""
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    conv_id = "conv-rev-2230-neg"
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    ask_res = agy_run.run(plan(agy_fixture_repo, fake, command="ask"), ENV)
    rev_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    ask_pkt = dict(ask_res.packet)
    ask_pkt["source"] = dict(ask_pkt["source"], head=head)
    ask_path = tmp_path / "agy-ask.json"
    ask_path.write_text(json.dumps(ask_pkt, indent=2) + "\n", encoding="utf-8")

    forged_pkt = dict(rev_res.packet)
    forged_pkt["source"] = dict(forged_pkt["source"], head=head)
    forged_pkt["agy_version_measured"] = True  # forged for 9.9.9
    forged_path = tmp_path / "agy-forged.json"
    forged_path.write_text(json.dumps(forged_pkt, indent=2) + "\n", encoding="utf-8")

    valid_pkt = dict(rev_res.packet)
    valid_pkt["source"] = dict(valid_pkt["source"], head=head)
    valid_path = tmp_path / "agy-valid.json"
    valid_path.write_text(json.dumps(valid_pkt, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"

    base_args = [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-neg",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
    ]

    # 1. /agy:ask packet refused as reviewer packet.
    bad_ask = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(ask_path)])
    assert bad_ask.returncode == 1
    assert "code-review" in bad_ask.stderr

    # 2. Forged agy_version_measured=True for 9.9.9 refused at write time.
    bad_forged = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(forged_path)])
    assert bad_forged.returncode == 1
    assert "agy_version_measured" in bad_forged.stderr

    # 3. Wrong runtime pairing (--reviewer-agy-packet + --reviewer-thread-id) refused by argparse.
    bad_pair = _run_cli(target, [*base_args, "--reviewer-thread-id", "codex-impl-2230",
                                 "--reviewer-agy-packet", str(valid_path)])
    assert bad_pair.returncode == 2
    assert "--reviewer-agy-packet" in bad_pair.stderr

    # 4. validate with packet flag requires --file (refuses --dir).
    bad_dir_val = _run_cli(target, [
        "validate", "--dir", str(COMMITTED_RECEIPTS_DIR), "--reviewer-agy-packet", str(valid_path),
    ])
    assert bad_dir_val.returncode == 2
    assert "--file" in bad_dir_val.stderr


@requires_git
def test_live_validate_preserves_historical_measured_flag_after_table_grows(
    agy_fixture_repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    """Live validate keeps accepting an honest historical receipt/packet pair after AGY_MEASURED_VERSIONS grows."""
    import importlib.util

    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt-repo").mkdir()
    conv_id = "conv-rev-2230-future-live"
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    run_res = agy_run.run(plan(agy_fixture_repo, fake, command="code-review"), ENV)

    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    packet = dict(run_res.packet)
    packet["source"] = dict(packet["source"], head=head)
    packet_path = tmp_path / "agy-rev-999.json"
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = tmp_path / "out-future"

    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-future",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
        "--reviewer-agy-packet", str(packet_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["reviewer_evidence"]["cli_version"] == _UNMEASURED_AGY
    assert receipt["reviewer_evidence"]["cli_version_measured"] is False

    # Simulate a later PR adding 9.9.9 to AGY_MEASURED_VERSIONS.
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", (*agy_run.AGY_MEASURED_VERSIONS, _UNMEASURED_AGY))
    spec = importlib.util.spec_from_file_location("_cm_live_future", CM_SCRIPT)
    assert spec is not None and spec.loader is not None
    cm_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm_mod)

    # Honest historical pair still passes live verification.
    assert cm_mod._verify_receipt_against_packets(
        receipt, str(receipt_path), reviewer_agy_packet=packet_path
    ) == []

    # Tampered receipt disagreeing with the historical packet still fails.
    tampered = json.loads(json.dumps(receipt))
    tampered["reviewer_evidence"]["cli_version_measured"] = True
    problems = cm_mod._verify_receipt_against_packets(
        tampered, str(receipt_path), reviewer_agy_packet=packet_path
    )
    assert any("cli_version_measured" in p for p in problems)


def test_gateway_receipt_rejects_injected_cli_version_and_measured_fields(tmp_path: Path) -> None:
    """Schema-5 gateway_log receipts refuse injected cli_version/run_packet/cli_version_measured."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_cm_gateway_neg", CM_SCRIPT)
    assert spec is not None and spec.loader is not None
    cm_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm_mod)

    # Minimal schema-5 gateway_log reviewer_evidence carrying injected cli_version.
    gateway_receipt: dict[str, Any] = {
        "schema": 5,
        "recorded_at": "2026-12-24T00:00:00Z",
        "branch": "issue-2230-gw",
        "issue": "2230",
        "status": "ran",
        "implementer": "codex/gpt-6.3-astra",
        "reviewer": "claude/claude-opus-5-5",
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
        "scope": "diff-only",
        "network": "unverified",
        "local_credentials": "unknown",
        "implementer_evidence": {
            "runtime": "codex",
            "kind": "thread_id",
            "thread_id": "t1",
            "rollout": "rollout.jsonl",
            "models": ["codex/gpt-6.3-astra"],
            "sources": [{"path": "rollout.jsonl", "sha256": "a" * 64, "bytes": 10}],
        },
        "reviewer_evidence": {
            "runtime": "claude",
            "kind": "gateway_log",
            "gateway_log": "gw.json",
            "models": ["claude/claude-opus-5-5"],
            "snapshot_sha256": "b" * 64,
            "sources": [{"path": "gw.json", "sha256": "c" * 64, "bytes": 10}],
            "cli_version": "injected-9.9.9",
            "cli_version_measured": True,
        },
        "reviewed_artifact": {"report_record": 1},
    }
    problems = cm_mod.validate(gateway_receipt, "gw.json")
    assert any("gateway evidence does not support packet-bound cli_version fields" in p for p in problems)
