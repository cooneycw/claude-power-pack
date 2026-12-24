"""Bound CLI version and AGY measured-flag provenance in counter-model receipts (#2230).

Verifies that:
- AGY run packets (``agy-run/1`` and ``agy-run-exec/1``) and Claude review packets
  (``claude-run/1``) bind via ``--reviewer-agy-packet``, ``--implementer-agy-packet``,
  and ``--reviewer-claude-packet`` (standalone or paired with explicit selectors).
- ``write`` reads each packet once via full-path no-symlink traversal, validates it via
  ``lib/agy_run.py`` or ``lib/claude_run.py``, cross-checks identity, command,
  ``source.head``, ``source.patch_sha256``, and (for Claude) trusted projects root and
  model, prepends the packet to ``sources[0]`` while keeping the transcript at
  ``sources[-1]``, and records ``run_packet``, ``cli_version``, and (for AGY only)
  strict boolean ``cli_version_measured``.
- ``validate`` enforces all-or-nothing shape offline without retroactively re-judging
  historical ``cli_version_measured`` flags; live ``validate --file <r> --*-packet <p>``
  preserves historical ``false`` flags after ``AGY_MEASURED_VERSIONS`` grows while still
  refusing forged ``true`` claims and any digest, version, flag, identity, model, head,
  or Claude patch mismatch, reporting ``COUNTER_MODEL_PACKET_VERIFIED`` /
  ``COUNTER_MODEL_PACKET_UNCHECKED``.
- All 665+ committed historical receipts under ``docs/measurements/counter-model``
  continue to validate unchanged.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lib import agy_run, claude_run
from lib.counter_model import EvidenceRefused, EvidenceUnknown
from lib.counter_model import adapter as cm_adapter
from tests.test_agy_run import ENV, make_fake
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


def _load_cm_module(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, CM_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_fake_agy_code_review(
    repo: Path,
    stub_dir: Path,
    *,
    version: str,
    conversation_id: str,
    base: str = "origin/main",
) -> agy_run.RunResult:
    stub_dir.mkdir(parents=True, exist_ok=True)
    fake = make_fake(stub_dir, version=version, conversation_id=conversation_id)
    p = agy_run.Plan(
        command="code-review",
        root=repo,
        prompt_text="Review #2230 fixture change",
        base=base,
        agy=str(fake),
        timeout=60,
        layers=frozenset(agy_run.ALL_LAYERS),
    )
    return agy_run.run(p, ENV)


def _agy_diff_only_review_records(model: str, patch_bytes: bytes) -> list[dict[str, Any]]:
    patch_text = patch_bytes.decode("utf-8")
    return [
        {
            "type": "USER_INPUT",
            "source": "USER_EXPLICIT",
            "status": "DONE",
            "content": f"Review this diff.\n<cpp-review-patch>\n{patch_text}</cpp-review-patch>",
        },
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": model,
            "content": "## Findings\n\nNone - no defects found.\n",
        },
    ]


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
    tmp_path: Path, capfd,
) -> None:
    """Unchanged stub AGY 9.9.9 packet on the real target repo binds diff-only and full receipts."""
    assert _UNMEASURED_AGY not in agy_run.AGY_MEASURED_VERSIONS
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    patch_bytes = _canonical_patch(target)
    conv_id = "conv-rev-2230-unmeasured"

    # Run fake AGY CLI directly against target: packet is written unchanged.
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    _out, err = capfd.readouterr()
    assert "AGY_RUN_WARNING: agy version '9.9.9' is not in measured versions" in err
    packet_path = tmp_path / "agy-review-packet.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_diff_only_review_records("gemini-4-neon-high", patch_bytes))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree_diff = _write_review_tree(target, tmp_path / "tree-diff.json", scope="diff-only")
    diff_dir = tmp_path / "out-diff-only"

    # 1. Documented diff-only path with unchanged runner packet.
    res_diff = _run_cli(target, [
        "write", "--dir", str(diff_dir), "--issue", "2230", "--branch", "issue-2230-diff",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "diff-only", "--network", "unverified",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree_diff),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2230",
        "--reviewer-agy-packet", str(packet_path),
    ])
    assert res_diff.returncode == 0, res_diff.stdout + res_diff.stderr
    diff_receipt_path, = diff_dir.glob("*.json")
    diff_receipt = json.loads(diff_receipt_path.read_text(encoding="utf-8"))
    assert diff_receipt["reviewer_evidence"]["cli_version"] == _UNMEASURED_AGY
    assert diff_receipt["reviewer_evidence"]["cli_version_measured"] is False

    # 2. Full-scope enrolment path on the same unchanged packet.
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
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

    # Offline validate reports unchecked packet role; live validate reports verified packet role.
    offline_val = _run_cli(target, ["validate", "--dir", str(receipt_dir)])
    assert offline_val.returncode == 0, offline_val.stdout + offline_val.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: none" in offline_val.stdout
    assert "COUNTER_MODEL_PACKET_UNCHECKED: reviewer:agy" in offline_val.stdout

    live_val = _run_cli(target, [
        "validate", "--file", str(receipt_path), "--reviewer-agy-packet", str(packet_path),
    ])
    assert live_val.returncode == 0, live_val.stdout + live_val.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: reviewer:agy" in live_val.stdout
    assert "COUNTER_MODEL_PACKET_UNCHECKED: none" in live_val.stdout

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
def test_validate_refuses_receipt_disagreeing_with_agy_packet(tmp_path: Path) -> None:
    """validate rejects tampered cli_version, cli_version_measured, or forged positive measurement."""
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-tamper"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    packet_path = tmp_path / "agy-review.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = tmp_path / "out-tamper"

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

    # 2. Tamper cli_version_measured to True against original false packet.
    tampered_meas = json.loads(json.dumps(original))
    tampered_meas["reviewer_evidence"]["cli_version_measured"] = True
    meas_file = tmp_path / "tampered-measured.json"
    meas_file.write_text(json.dumps(tampered_meas), encoding="utf-8")
    bad_meas = _run_cli(target, ["validate", "--file", str(meas_file), "--reviewer-agy-packet", str(packet_path)])
    assert bad_meas.returncode == 1
    assert "cli_version_measured" in bad_meas.stdout

    # 3. Live validate ALSO refuses a forged positive packet+receipt pair (both claiming 9.9.9 measured=True).
    forged_pkt = dict(run_res.packet, agy_version_measured=True)
    forged_pkt_path = tmp_path / "forged-positive-packet.json"
    forged_raw = (json.dumps(forged_pkt, indent=2) + "\n").encode("utf-8")
    forged_pkt_path.write_bytes(forged_raw)
    forged_rec = json.loads(json.dumps(original))
    forged_rec["reviewer_evidence"]["cli_version_measured"] = True
    forged_rec["reviewer_evidence"]["run_packet"] = forged_pkt_path.name
    forged_rec["reviewer_evidence"]["sources"][0] = {
        "path": forged_pkt_path.name,
        "sha256": hashlib.sha256(forged_raw).hexdigest(),
        "bytes": len(forged_raw),
    }
    forged_rec_path = tmp_path / "forged-positive-receipt.json"
    forged_rec_path.write_text(json.dumps(forged_rec), encoding="utf-8")
    bad_forged_live = _run_cli(target, [
        "validate", "--file", str(forged_rec_path), "--reviewer-agy-packet", str(forged_pkt_path),
    ])
    assert bad_forged_live.returncode == 1
    assert "unmeasured version" in bad_forged_live.stdout

    # 4. Offline validate refuses unbacked cli_version without run_packet source.
    unbacked = json.loads(json.dumps(original))
    unbacked["reviewer_evidence"].pop("run_packet")
    unbacked["reviewer_evidence"]["sources"] = [unbacked["reviewer_evidence"]["sources"][-1]]
    unbacked_file = tmp_path / "unbacked.json"
    unbacked_file.write_text(json.dumps(unbacked), encoding="utf-8")
    bad_unbacked = _run_cli(target, ["validate", "--file", str(unbacked_file)])
    assert bad_unbacked.returncode == 1
    assert "run_packet" in bad_unbacked.stdout

    # 5. Offline validate refuses non-bool cli_version_measured.
    non_bool = json.loads(json.dumps(original))
    non_bool["reviewer_evidence"]["cli_version_measured"] = 0
    non_bool_file = tmp_path / "non-bool.json"
    non_bool_file.write_text(json.dumps(non_bool), encoding="utf-8")
    bad_bool = _run_cli(target, ["validate", "--file", str(non_bool_file)])
    assert bad_bool.returncode == 1
    assert "cli_version_measured" in bad_bool.stdout

    # 6. Future-compat: offline validate accepts historical measured=False even for a currently measured version.
    future_compat = json.loads(json.dumps(original))
    future_compat["reviewer_evidence"]["cli_version"] = agy_run.AGY_MEASURED_VERSIONS[0]
    future_compat["reviewer_evidence"]["cli_version_measured"] = False
    fc_file = tmp_path / "future-compat.json"
    fc_file.write_text(json.dumps(future_compat), encoding="utf-8")
    ok_fc = _run_cli(target, ["validate", "--file", str(fc_file)])
    assert ok_fc.returncode == 0, ok_fc.stdout + ok_fc.stderr


@requires_git
def test_write_refuses_mismatched_conversation_head_patch_and_symlinks(tmp_path: Path) -> None:
    """write refuses mismatched conversation_id, head, patch_sha256, final symlink, and intermediate dir symlink."""
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-good"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    real_dir = tmp_path / "real-packets"
    real_dir.mkdir()
    packet_path = real_dir / "agy-review.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_agy_logs(brain_dir, "conv-other", _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = tmp_path / "out-neg"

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

    # 2. Final-component symlink refused.
    link_pkt = tmp_path / "link-packet.json"
    link_pkt.symlink_to(packet_path)
    bad_link = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(link_pkt)])
    assert bad_link.returncode == 1
    assert "symlink" in bad_link.stderr.lower()

    # 3. Intermediate directory symlink refused.
    link_dir = tmp_path / "link-dir"
    link_dir.symlink_to(real_dir)
    bad_dir_link = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(link_dir / "agy-review.json")])
    assert bad_dir_link.returncode == 1
    assert "symlink" in bad_dir_link.stderr.lower()

    # 4. Mismatched source.head refused.
    wrong_head_pkt = dict(run_res.packet)
    wrong_head_pkt["source"] = dict(run_res.packet["source"], head="0" * 40)
    wrong_head_path = tmp_path / "wrong-head.json"
    wrong_head_path.write_text(json.dumps(wrong_head_pkt, indent=2) + "\n", encoding="utf-8")
    bad_head = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(wrong_head_path)])
    assert bad_head.returncode == 1
    assert "head" in bad_head.stderr.lower()

    # 5. Same identity + same head + different source.patch_sha256 refused.
    wrong_patch_pkt = dict(run_res.packet)
    wrong_patch_pkt["source"] = dict(run_res.packet["source"], patch_sha256="f" * 64)
    wrong_patch_path = tmp_path / "wrong-patch.json"
    wrong_patch_path.write_text(json.dumps(wrong_patch_pkt, indent=2) + "\n", encoding="utf-8")
    bad_patch = _run_cli(target, [*base_args, "--reviewer-agy-packet", str(wrong_patch_path)])
    assert bad_patch.returncode == 1
    assert "patch_sha256" in bad_patch.stderr


@requires_git
def test_claude_reviewer_packet_writes_validates_renders_and_enforces_trusted_root(tmp_path: Path) -> None:
    """--reviewer-claude-packet binds cli_version, requires trusted projects root, and checks patch_sha256."""
    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    patch_bytes = _canonical_patch(target)
    projects_dir = tmp_path / "claude-projects"
    attacker_dir = tmp_path / "attacker-projects"
    sessions_dir = tmp_path / "codex-sessions"
    session_id = "11111111-2222-3333-4444-555555555555"
    answer = "## Findings\n\nNone - no defects found.\n"
    _write_claude_review_session(projects_dir, session_id, "claude-opus-5-5", patch_bytes, answer=answer)
    _write_claude_review_session(attacker_dir, session_id, "claude-opus-5-5", patch_bytes, answer=answer)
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
    receipt_dir = tmp_path / "out-claude"

    base_args = [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-claude",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "diff-only", "--network", "unverified",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-claude-2230",
    ]

    # 1. Packet pointing claude_projects_dir to an untrusted dir without matching --claude-projects-dir is REFUSED.
    attacker_pkt = _write_claude_packet(
        tmp_path / "attacker-packet.json",
        session_id=session_id,
        projects_dir=attacker_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=patch_bytes,
        answer=answer,
    )
    bad_root = _run_cli(target, [
        *base_args, "--claude-projects-dir", str(projects_dir), "--reviewer-claude-packet", str(attacker_pkt),
    ])
    assert bad_root.returncode == 1
    assert "trusted projects root" in bad_root.stderr

    # 2. Packet with matching identity + head + different patch_sha256 is REFUSED.
    wrong_patch_pkt = _write_claude_packet(
        tmp_path / "claude-wrong-patch.json",
        session_id=session_id,
        projects_dir=projects_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=b"different diff bytes\n",
        answer=answer,
    )
    bad_patch = _run_cli(target, [
        *base_args, "--claude-projects-dir", str(projects_dir), "--reviewer-claude-packet", str(wrong_patch_pkt),
    ])
    assert bad_patch.returncode == 1
    assert "patch_sha256" in bad_patch.stderr

    # 3. Matching trusted projects root + valid packet writes, validates, and renders cleanly.
    res = _run_cli(target, [
        *base_args, "--claude-projects-dir", str(projects_dir), "--reviewer-claude-packet", str(packet_path),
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
    live = _run_cli(target, [
        "validate", "--file", str(receipt_path), "--reviewer-claude-packet", str(packet_path),
    ])
    assert live.returncode == 0, live.stdout + live.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: reviewer:claude" in live.stdout

    rendered = _run_cli(target, ["render", "--receipt", str(receipt_path)])
    assert rendered.returncode == 0, rendered.stdout + rendered.stderr
    assert f"Reviewer CLI: {_CLAUDE_VERSION}" in rendered.stdout

    # 4. Offline validate refuses cli_version_measured on Claude runtime.
    with_measured = json.loads(json.dumps(receipt))
    with_measured["reviewer_evidence"]["cli_version_measured"] = True
    wm_file = tmp_path / "claude-with-measured.json"
    wm_file.write_text(json.dumps(with_measured), encoding="utf-8")
    bad_wm = _run_cli(target, ["validate", "--file", str(wm_file)])
    assert bad_wm.returncode == 1
    assert "cli_version_measured" in bad_wm.stdout

    # 5. Live validate refuses tampered cli_version against Claude packet.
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
    expected_count = len(list(COMMITTED_RECEIPTS_DIR.glob("*.json")))
    assert expected_count >= 665
    res = subprocess.run(
        [sys.executable, str(CM_SCRIPT), "validate", "--dir", str(COMMITTED_RECEIPTS_DIR)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"COUNTER_MODEL_EXAMINED: {expected_count}" in res.stdout
    assert "COUNTER_MODEL_RECEIPTS: ok" in res.stdout


@requires_git
def test_agy_measured_reviewer_and_implementer_exec_and_skipped_packets(tmp_path: Path) -> None:
    """Measured AGY reviewer (measured=true), AGY exec implementer (ran & skipped), and digest tamper."""
    measured_ver = agy_run.AGY_MEASURED_VERSIONS[0]
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    rev_conv = "conv-rev-2230-measured"
    impl_conv = "conv-impl-2230-exec"

    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=measured_ver, conversation_id=rev_conv
    )
    rev_packet_path = tmp_path / "agy-rev-measured.json"
    agy_run.write_packet(run_res.packet, rev_packet_path, target)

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

    # 2. Implementer AGY exec packet (ran) binds implementer_evidence.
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

    # 3. Skipped receipt with --implementer-agy-packet writes & validates; partial fields refused.
    skip_dir = tmp_path / "counter-model-skip"
    res_skip = _run_cli(target, [
        "write", "--dir", str(skip_dir), "--issue", "2230", "--branch", "issue-2230-skip",
        "--status", "skipped", "--reason", "codex-absent",
        "--head", head, "--at", "2026-12-24T00:00:03Z",
        "--agy-brain-dir", str(brain_dir),
        "--implementer-agy-packet", str(exec_packet_path),
    ])
    assert res_skip.returncode == 0, res_skip.stdout + res_skip.stderr
    skip_receipt_path, = skip_dir.glob("*.json")
    assert _run_cli(target, [
        "validate", "--file", str(skip_receipt_path), "--implementer-agy-packet", str(exec_packet_path),
    ]).returncode == 0
    partial_skip = json.loads(skip_receipt_path.read_text(encoding="utf-8"))
    partial_skip["implementer_evidence"].pop("cli_version_measured")
    partial_skip_file = tmp_path / "partial-skip.json"
    partial_skip_file.write_text(json.dumps(partial_skip), encoding="utf-8")
    assert _run_cli(target, ["validate", "--file", str(partial_skip_file)]).returncode == 1

    # 4. Modifying the packet on disk causes live validate to fail on digest mismatch.
    tampered_disk = dict(exec_packet, answer="Modified after receipt write.")
    tampered_path = tmp_path / "agy-impl-exec-modified.json"
    tampered_path.write_text(json.dumps(tampered_disk, indent=2) + "\n", encoding="utf-8")
    bad_digest = _run_cli(target, [
        "validate", "--file", str(impl_receipt_path), "--implementer-agy-packet", str(tampered_path),
    ])
    assert bad_digest.returncode == 1
    assert "digest/size disagrees" in bad_digest.stdout


@requires_git
def test_refuses_ask_packet_forged_measured_wrong_pairing_and_dir_packet_flag(tmp_path: Path) -> None:
    """Refuse /agy:ask packet as reviewer, forged measured flag, wrong pairing, and --dir packet flag."""
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-neg"
    (tmp_path / "agy-stub").mkdir()
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id)
    ask_res = agy_run.run(
        agy_run.Plan(
            command="ask", root=target, prompt_text="Question?", base="origin/main", agy=str(fake), timeout=60
        ),
        ENV,
    )
    rev_res = agy_run.run(
        agy_run.Plan(
            command="code-review", root=target, prompt_text="Review", base="origin/main", agy=str(fake), timeout=60
        ),
        ENV,
    )

    ask_path = tmp_path / "agy-ask.json"
    agy_run.write_packet(ask_res.packet, ask_path, target)

    forged_pkt = dict(rev_res.packet, agy_version_measured=True)
    forged_path = tmp_path / "agy-forged.json"
    forged_path.write_text(json.dumps(forged_pkt, indent=2) + "\n", encoding="utf-8")

    valid_path = tmp_path / "agy-valid.json"
    agy_run.write_packet(rev_res.packet, valid_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = tmp_path / "out-neg-flags"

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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live validate keeps accepting an honest historical receipt/packet pair after AGY_MEASURED_VERSIONS grows."""
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-future-live"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    packet_path = tmp_path / "agy-rev-999.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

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
    cm_mod = _load_cm_module("_cm_live_future")

    # Honest historical pair still passes live verification.
    assert cm_mod._verify_receipt_against_packets(
        receipt, str(receipt_path), reviewer_agy_packet=packet_path, repo_root=target
    ) == []

    # Tampered receipt disagreeing with the historical packet still fails.
    tampered = json.loads(json.dumps(receipt))
    tampered["reviewer_evidence"]["cli_version_measured"] = True
    problems = cm_mod._verify_receipt_against_packets(
        tampered, str(receipt_path), reviewer_agy_packet=packet_path, repo_root=target
    )
    assert any("cli_version_measured" in p for p in problems)


def test_gateway_receipt_rejects_injected_cli_version_and_measured_fields() -> None:
    """Schema-5 gateway_log receipts refuse injected cli_version/run_packet/cli_version_measured."""
    cm_mod = _load_cm_module("_cm_gateway_neg")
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


@pytest.mark.parametrize(
    "payload,expected_fragment",
    [
        (b"", "empty"),
        (b"\xff\xfe", "UTF-8"),
        (b'{"a": 1, "a": 2}', "duplicate"),
        (b'{"a": NaN}', "non-standard"),
        (b"[1, 2, 3]", "JSON object"),
        (b'{"a": ' + b"[" * 130 + b"1" + b"]" * 130 + b"}", "nesting depth"),
    ],
)
def test_snapshot_json_object_rejects_corrupt_packets(
    tmp_path: Path, payload: bytes, expected_fragment: str
) -> None:
    """Strict packet loader refuses empty, invalid UTF-8, duplicate keys, NaN, non-object, and deep JSON."""
    pkt = tmp_path / "corrupt.json"
    pkt.write_bytes(payload)
    with pytest.raises(EvidenceUnknown, match=expected_fragment):
        cm_adapter.snapshot_json_object(pkt, label="test packet")


def test_snapshot_json_object_rejects_oversize_and_dotdot_and_symlinks(tmp_path: Path) -> None:
    """Strict packet loader refuses >16 MiB files, '..' components, final symlinks, and intermediate dir symlinks."""
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    good = real_dir / "pkt.json"
    good.write_text('{"ok": true}\n', encoding="utf-8")

    # 1. Oversize (> _MAX_PACKET_BYTES) refused.
    huge = real_dir / "huge.json"
    with huge.open("wb") as fh:
        fh.seek(cm_adapter._MAX_PACKET_BYTES)
        fh.write(b"x")
    with pytest.raises(EvidenceUnknown, match="maximum size"):
        cm_adapter.snapshot_json_object(huge, label="test packet")

    # 2. '..' component refused.
    with pytest.raises(EvidenceRefused, match=r"\.\."):
        cm_adapter.snapshot_json_object(real_dir / ".." / "real" / "pkt.json", label="test packet")

    # 3. Intermediate directory symlink refused.
    link_dir = tmp_path / "link-dir"
    link_dir.symlink_to(real_dir)
    with pytest.raises(EvidenceRefused, match="symlink"):
        cm_adapter.snapshot_json_object(link_dir / "pkt.json", label="test packet")

    # 4. Final file symlink refused.
    link_file = tmp_path / "link-pkt.json"
    link_file.symlink_to(good)
    with pytest.raises(EvidenceRefused, match="symlink"):
        cm_adapter.snapshot_json_object(link_file, label="test packet")


@requires_git
def test_standalone_packet_selection_snapshots_packet_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standalone --reviewer-agy-packet reads and validates the packet via snapshot_json_object exactly once."""
    import argparse

    from lib.counter_model import agy as cm_agy

    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-single-read"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    packet_path = tmp_path / "agy-single.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))

    calls = 0
    orig_snapshot = cm_agy.snapshot_json_object

    def counting_snapshot(path: Path, label: str = "evidence") -> tuple[dict[str, Any], dict[str, Any]]:
        nonlocal calls
        calls += 1
        return orig_snapshot(path, label=label)

    monkeypatch.setattr(cm_agy, "snapshot_json_object", counting_snapshot)
    monkeypatch.chdir(target)
    cm_mod = _load_cm_module("_cm_single_read")
    args = argparse.Namespace(
        reviewer_thread_id=None,
        reviewer_rollout=None,
        reviewer_session_id=None,
        reviewer_exec_log=None,
        reviewer_facts=None,
        reviewer_gateway_log=None,
        reviewer_agy_conversation_id=None,
        reviewer_agy_transcript=None,
        reviewer_agy_packet=packet_path,
        reviewer_claude_packet=None,
        agy_brain_dir=brain_dir,
        claude_projects_dir=None,
        codex_sessions_dir=None,
        head=head,
        review_base="origin/main",
    )
    models, evidence, _records = cm_mod._adapter(args, "reviewer")
    assert models == ["agy/gemini-4-neon-high"]
    assert evidence["cli_version"] == _UNMEASURED_AGY
    assert calls == 1


@requires_git
def test_live_agy_validate_checks_patch_sha256_and_fails_explicitly_when_unverifiable(
    tmp_path: Path,
) -> None:
    """Live AGY validate rejects mismatched source.patch_sha256 and fails explicitly when diff is unavailable."""
    (tmp_path / "receipt-repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "receipt-repo")
    conv_id = "conv-rev-2230-live-patch"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    packet_path = tmp_path / "agy-rev-live-patch.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2230", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = tmp_path / "out-live-patch"

    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2230", "--branch", "issue-2230-live-patch",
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
    original = json.loads(receipt_path.read_text(encoding="utf-8"))

    # 1. Swap packet source.patch_sha256 and refresh sources[0] digest/bytes -> live validate MUST reject.
    swapped_pkt = json.loads(json.dumps(run_res.packet))
    swapped_pkt["source"]["patch_sha256"] = "e" * 64
    swapped_path = tmp_path / "agy-swapped-patch.json"
    swapped_raw = (json.dumps(swapped_pkt, indent=2) + "\n").encode("utf-8")
    swapped_path.write_bytes(swapped_raw)

    swapped_rec = json.loads(json.dumps(original))
    swapped_rec["reviewer_evidence"]["run_packet"] = swapped_path.name
    swapped_rec["reviewer_evidence"]["sources"][0] = {
        "path": swapped_path.name,
        "sha256": hashlib.sha256(swapped_raw).hexdigest(),
        "bytes": len(swapped_raw),
    }
    swapped_rec_path = tmp_path / "swapped-receipt.json"
    swapped_rec_path.write_text(json.dumps(swapped_rec), encoding="utf-8")
    bad_patch = _run_cli(target, [
        "validate", "--file", str(swapped_rec_path), "--reviewer-agy-packet", str(swapped_path),
    ])
    assert bad_patch.returncode == 1
    assert "source.patch_sha256" in bad_patch.stdout

    # 2. Outside any checkout (no git history to recompute diff) -> explicit named unverifiable failure.
    non_git = tmp_path / "not-a-repo"
    non_git.mkdir()
    unver = _run_cli(non_git, [
        "validate", "--file", str(receipt_path), "--reviewer-agy-packet", str(packet_path),
    ])
    assert unver.returncode == 1
    assert "unverifiable" in unver.stdout


@requires_git
def test_per_role_packet_verification_reports_independent_pass_when_other_role_fails(
    tmp_path: Path,
) -> None:
    """Two-packet receipt reports surviving role in COUNTER_MODEL_PACKET_VERIFIED while exiting 1."""
    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    patch_bytes = _canonical_patch(target)
    brain_dir = tmp_path / "agy-brain"
    projects_dir = tmp_path / "claude-projects"
    impl_conv = "conv-impl-2230-two-role"
    rev_session = "22222222-3333-4444-5555-666666666666"
    answer = "## Findings\n\nNone - no defects found.\n"

    _write_agy_logs(brain_dir, impl_conv, [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "impl"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": "gemini-4-carbon-high",
            "content": "done",
        },
    ])
    _write_claude_review_session(projects_dir, rev_session, "claude-opus-5-5", patch_bytes, answer=answer)

    exec_pkt: dict[str, Any] = {
        "schema": agy_run.EXEC_PACKET_SCHEMA,
        "command": "exec",
        "agy_version": _UNMEASURED_AGY,
        "agy_version_measured": False,
        "cwd": str(target),
        "requested_mode": agy_run.EXEC_REQUESTED_MODE,
        "provenance": agy_run.PROVENANCE,
        "model": None,
        "network": agy_run.EXEC_NETWORK_POSTURE,
        "answer": "Done.",
        "conversation_id": impl_conv,
        "tool_attempts": 0,
        "tool_errors": 0,
        "tools": [],
        "web_tools_used": [],
    }
    exec_pkt_path = tmp_path / "impl-exec.json"
    exec_pkt_path.write_text(json.dumps(exec_pkt, indent=2) + "\n", encoding="utf-8")
    claude_pkt_path = _write_claude_packet(
        tmp_path / "rev-claude.json",
        session_id=rev_session,
        projects_dir=projects_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=patch_bytes,
        answer=answer,
    )
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="diff-only")
    out_dir = tmp_path / "out-two-role"

    res = _run_cli(target, [
        "write", "--dir", str(out_dir), "--issue", "2230", "--branch", "issue-2230-two-role",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "diff-only", "--network", "unverified",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--claude-projects-dir", str(projects_dir),
        "--implementer-agy-packet", str(exec_pkt_path),
        "--reviewer-claude-packet", str(claude_pkt_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = out_dir.glob("*.json")

    # 1. Both valid.
    ok_both = _run_cli(target, [
        "validate", "--file", str(receipt_path),
        "--implementer-agy-packet", str(exec_pkt_path),
        "--reviewer-claude-packet", str(claude_pkt_path),
    ])
    assert ok_both.returncode == 0, ok_both.stdout + ok_both.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: implementer:agy, reviewer:claude" in ok_both.stdout

    # 2. Tamper only reviewer Claude packet -> implementer:agy STILL reported verified, exit 1.
    bad_claude = _write_claude_packet(
        tmp_path / "rev-claude-bad.json",
        session_id=rev_session,
        projects_dir=projects_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=patch_bytes,
        cli_version="0.0.1 (Claude Code)",
        answer=answer,
    )
    rev_fail = _run_cli(target, [
        "validate", "--file", str(receipt_path),
        "--implementer-agy-packet", str(exec_pkt_path),
        "--reviewer-claude-packet", str(bad_claude),
    ])
    assert rev_fail.returncode == 1
    assert "COUNTER_MODEL_PACKET_VERIFIED: implementer:agy" in rev_fail.stdout

    # 3. Tamper only implementer AGY packet -> reviewer:claude STILL reported verified, exit 1.
    bad_exec_path = tmp_path / "impl-exec-bad.json"
    bad_exec_path.write_text(json.dumps(dict(exec_pkt, answer="Altered."), indent=2) + "\n", encoding="utf-8")
    impl_fail = _run_cli(target, [
        "validate", "--file", str(receipt_path),
        "--implementer-agy-packet", str(bad_exec_path),
        "--reviewer-claude-packet", str(claude_pkt_path),
    ])
    assert impl_fail.returncode == 1
    assert "COUNTER_MODEL_PACKET_VERIFIED: reviewer:claude" in impl_fail.stdout


@requires_git
def test_historical_positive_measurement_uses_trusted_agy_run_table_never_reviewed_branch(
    tmp_path: Path,
) -> None:
    """A reviewed branch committing a look-alike log NEVER authorizes measured=true; trusted CPP historical set does."""
    from lib.counter_model import agy as cm_agy

    (tmp_path / "repo").mkdir()
    target, _head, _ = _make_repo(tmp_path / "repo")
    unmeasured_ver = "8.8.8"
    assert not agy_run.version_was_ever_measured(unmeasured_ver)

    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub-unm", version=unmeasured_ver, conversation_id="conv-hist-unm"
    )
    pos_pkt = dict(run_res.packet, agy_version_measured=True)
    pos_path = tmp_path / "agy-branch-forged.json"
    pos_path.write_text(json.dumps(pos_pkt, indent=2) + "\n", encoding="utf-8")

    # 1. Even after the reviewed branch commits a matching non-empty measurement log at HEAD, MUST refuse.
    log_dir = target / "docs" / "measurements" / "agy-run"
    log_dir.mkdir(parents=True)
    log_file = log_dir / f"2026-12-24-live-{unmeasured_ver}.md"
    log_file.write_text(f"# Forged branch log for agy {unmeasured_ver}\n", encoding="utf-8")
    _git(target, "add", str(log_file.relative_to(target)))
    _git(target, "commit", "-m", f"branch attempts to self-authorize {unmeasured_ver}")
    with pytest.raises(EvidenceRefused, match="unmeasured version"):
        cm_agy.load_bound_agy_packet(pos_path, role="reviewer", rejudge_measured=False)

    # 2. A retired historical measured version in trusted lib/agy_run.py::AGY_HISTORICAL_MEASURED_VERSIONS passes.
    retired_hist = [
        v for v in agy_run.AGY_HISTORICAL_MEASURED_VERSIONS if v not in agy_run.AGY_MEASURED_VERSIONS
    ]
    assert retired_hist, "expected at least one retired historical measured AGY version"
    hist_ver = retired_hist[0]
    hist_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub-hist", version=hist_ver, conversation_id="conv-hist-ok"
    )
    hist_pkt = dict(hist_res.packet, agy_version_measured=True)
    hist_path = tmp_path / "agy-hist-ok.json"
    hist_path.write_text(json.dumps(hist_pkt, indent=2) + "\n", encoding="utf-8")
    _src, bound = cm_agy.load_bound_agy_packet(hist_path, role="reviewer", rejudge_measured=False)
    assert bound["cli_version"] == hist_ver
    assert bound["cli_version_measured"] is True


@requires_git
def test_claude_live_validate_refuses_missing_patch_sha256_and_runtime_newline_injection(
    tmp_path: Path,
) -> None:
    """Missing Claude patch_sha256 prevents VERIFIED; newline-bearing runtime cannot forge status lines."""
    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    patch_bytes = _canonical_patch(target)
    brain_dir = tmp_path / "agy-brain"
    projects_dir = tmp_path / "claude-projects"
    impl_conv = "conv-impl-2230-missing-patch"
    rev_session = "33333333-4444-5555-6666-777777777777"
    answer = "## Findings\n\nNone - no defects found.\n"

    _write_agy_logs(brain_dir, impl_conv, [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "impl"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": "gemini-4-carbon-high",
            "content": "done",
        },
    ])
    _write_claude_review_session(projects_dir, rev_session, "claude-opus-5-5", patch_bytes, answer=answer)

    exec_pkt: dict[str, Any] = {
        "schema": agy_run.EXEC_PACKET_SCHEMA,
        "command": "exec",
        "agy_version": _UNMEASURED_AGY,
        "agy_version_measured": False,
        "cwd": str(target),
        "requested_mode": agy_run.EXEC_REQUESTED_MODE,
        "provenance": agy_run.PROVENANCE,
        "model": None,
        "network": agy_run.EXEC_NETWORK_POSTURE,
        "answer": "Done.",
        "conversation_id": impl_conv,
        "tool_attempts": 0,
        "tool_errors": 0,
        "tools": [],
        "web_tools_used": [],
    }
    exec_pkt_path = tmp_path / "impl-exec.json"
    exec_pkt_path.write_text(json.dumps(exec_pkt, indent=2) + "\n", encoding="utf-8")
    claude_pkt_path = _write_claude_packet(
        tmp_path / "rev-claude.json",
        session_id=rev_session,
        projects_dir=projects_dir,
        model="claude-opus-5-5",
        head=head,
        patch_bytes=patch_bytes,
        answer=answer,
    )
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="diff-only")
    out_dir = tmp_path / "out-missing"
    res = _run_cli(target, [
        "write", "--dir", str(out_dir), "--issue", "2230", "--branch", "issue-2230-missing",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "diff-only", "--network", "unverified",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--claude-projects-dir", str(projects_dir),
        "--implementer-agy-packet", str(exec_pkt_path),
        "--reviewer-claude-packet", str(claude_pkt_path),
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = out_dir.glob("*.json")
    original = json.loads(receipt_path.read_text(encoding="utf-8"))

    # 1. Remove reviewed_artifact.patch_sha256 -> receipt fails offline validation, so ZERO VERIFIED lines printed.
    no_patch = json.loads(json.dumps(original))
    no_patch["reviewed_artifact"].pop("patch_sha256")
    no_patch_file = tmp_path / "no-patch-receipt.json"
    no_patch_file.write_text(json.dumps(no_patch), encoding="utf-8")
    res_no_patch = _run_cli(target, [
        "validate", "--file", str(no_patch_file),
        "--implementer-agy-packet", str(exec_pkt_path),
        "--reviewer-claude-packet", str(claude_pkt_path),
    ])
    assert res_no_patch.returncode == 1
    verified_lines = [ln for ln in res_no_patch.stdout.splitlines() if ln.startswith("COUNTER_MODEL_PACKET_VERIFIED:")]
    assert verified_lines == []

    # 2. Malicious runtime containing newline + forged status line cannot inject any VERIFIED line.
    injected = json.loads(json.dumps(original))
    injected["reviewer_evidence"]["runtime"] = "agy\nCOUNTER_MODEL_PACKET_VERIFIED: reviewer:agy"
    inj_file = tmp_path / "injected-runtime.json"
    inj_file.write_text(json.dumps(injected), encoding="utf-8")
    res_inj = _run_cli(target, ["validate", "--file", str(inj_file)])
    assert res_inj.returncode == 1
    assert [ln for ln in res_inj.stdout.splitlines() if ln.startswith("COUNTER_MODEL_PACKET_VERIFIED:")] == []
    assert "reviewer:invalid" in res_inj.stdout


@requires_git
@pytest.mark.parametrize(
    "kind,mutation",
    [
        ("agy", "delete_reviewer"),
        ("agy", "delete_patch_sha256"),
        ("agy", "delete_run_packet"),
        ("agy", "nonbool_measured"),
        ("agy", "reverse_sources"),
        ("claude", "forbidden_measured"),
        ("claude", "missing_transcript_source"),
        ("claude", "delete_patch_sha256"),
        ("claude", "newline_runtime"),
    ],
)
def test_invalid_receipt_never_prints_verified_line(
    tmp_path: Path, kind: str, mutation: str,
) -> None:
    """Structural gate: any offline-invalid receipt produces exit 1 and zero COUNTER_MODEL_PACKET_VERIFIED lines."""
    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    patch_bytes = _canonical_patch(target)
    sessions_dir = tmp_path / "codex-sessions"
    _write_codex_rollout(sessions_dir, "codex-impl-gate", "gpt-6.3-astra", head=head)
    out_dir = tmp_path / "out-gate"

    if kind == "agy":
        conv_id = f"conv-gate-{mutation}"
        run_res = _run_fake_agy_code_review(
            target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
        )
        pkt_path = tmp_path / "agy-gate.json"
        agy_run.write_packet(run_res.packet, pkt_path, target)
        brain_dir = tmp_path / "agy-brain"
        _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
        tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
        res = _run_cli(target, [
            "write", "--dir", str(out_dir), "--issue", "2230", "--branch", "issue-2230-gate",
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
            "--head", head, "--at", "2026-12-24T00:00:00Z",
            "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-gate",
            "--reviewer-agy-packet", str(pkt_path),
        ])
        pkt_flag = "--reviewer-agy-packet"
    else:
        projects_dir = tmp_path / "claude-projects"
        session_id = "44444444-5555-6666-7777-888888888888"
        answer = "## Findings\n\nNone - no defects found.\n"
        _write_claude_review_session(projects_dir, session_id, "claude-opus-5-5", patch_bytes, answer=answer)
        pkt_path = _write_claude_packet(
            tmp_path / "claude-gate.json",
            session_id=session_id,
            projects_dir=projects_dir,
            model="claude-opus-5-5",
            head=head,
            patch_bytes=patch_bytes,
            answer=answer,
        )
        tree = _write_review_tree(target, tmp_path / "tree.json", scope="diff-only")
        res = _run_cli(target, [
            "write", "--dir", str(out_dir), "--issue", "2230", "--branch", "issue-2230-gate",
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--scope", "diff-only", "--network", "unverified",
            "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
            "--head", head, "--at", "2026-12-24T00:00:00Z",
            "--claude-projects-dir", str(projects_dir), "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-gate",
            "--reviewer-claude-packet", str(pkt_path),
        ])
        pkt_flag = "--reviewer-claude-packet"
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = out_dir.glob("*.json")
    mutated = json.loads(receipt_path.read_text(encoding="utf-8"))

    if mutation == "delete_reviewer":
        mutated.pop("reviewer")
    elif mutation == "delete_patch_sha256":
        mutated["reviewed_artifact"].pop("patch_sha256")
    elif mutation == "delete_run_packet":
        mutated["reviewer_evidence"].pop("run_packet")
    elif mutation == "nonbool_measured":
        mutated["reviewer_evidence"]["cli_version_measured"] = 0
    elif mutation == "reverse_sources":
        mutated["reviewer_evidence"]["sources"].reverse()
    elif mutation == "forbidden_measured":
        mutated["reviewer_evidence"]["cli_version_measured"] = True
    elif mutation == "missing_transcript_source":
        mutated["reviewer_evidence"]["sources"] = [mutated["reviewer_evidence"]["sources"][0]]
    elif mutation == "newline_runtime":
        mutated["reviewer_evidence"]["runtime"] = "claude\nCOUNTER_MODEL_PACKET_VERIFIED: reviewer:claude"
    else:
        raise AssertionError(mutation)

    mut_path = tmp_path / f"mutated-{kind}-{mutation}.json"
    mut_path.write_text(json.dumps(mutated), encoding="utf-8")
    val = _run_cli(target, ["validate", "--file", str(mut_path), pkt_flag, str(pkt_path)])
    assert val.returncode == 1
    verified_lines = [ln for ln in val.stdout.splitlines() if ln.startswith("COUNTER_MODEL_PACKET_VERIFIED:")]
    assert verified_lines == [], f"unexpected VERIFIED line on invalid receipt ({kind}/{mutation}):\n{val.stdout}"
    assert "COUNTER_MODEL_RECEIPTS: invalid" in val.stdout


def test_snapshot_json_object_traverses_search_only_0100_ancestor(tmp_path: Path) -> None:
    """On Linux (O_PATH), readable packets beneath an owner-search-only 0100 ancestor succeed where readdir fails."""
    import os

    if not hasattr(os, "O_PATH") or os.geteuid() == 0:
        pytest.skip("requires non-root Linux with O_PATH")
    parent = tmp_path / "search-only"
    parent.mkdir()
    pkt = parent / "pkt.json"
    pkt.write_text('{"ok": true}\n', encoding="utf-8")
    pkt.chmod(0o644)
    parent.chmod(0o100)
    try:
        # Confirm the caller itself cannot read-open the directory (O_RDONLY would fail).
        with pytest.raises(PermissionError):
            os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        src, parsed = cm_adapter.snapshot_json_object(pkt, label="search-only packet")
        assert parsed == {"ok": True}
        assert src["path"] == "pkt.json"
    finally:
        parent.chmod(0o755)


@requires_git
def test_installed_flow_helpers_bundle_writes_and_validates_bound_packet(tmp_path: Path) -> None:
    """flow-helpers-install.sh copied plugin bundle verifies all manifests and binds AGY + Claude packets."""
    import os

    drop_vars = {
        "CLAUDE_CODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "CLAUDE_PID",
        "GH_REPO",
        "ANTIGRAVITY_CONVERSATION_ID",
    }
    env = {k: v for k, v in os.environ.items() if k not in drop_vars}
    # Build a fresh copied plugin bundle (flow family -> flow-repair) so this test does not
    # depend on ignored codex/skills/ build output and exercises non-checkout manifest verification.
    bundle_root = tmp_path / "codex-skills"
    sync = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "codex-skill-sync.py"),
            "--write",
            "--output-root",
            str(bundle_root),
            "flow",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sync.returncode == 0, sync.stdout + sync.stderr
    bundle_installer = bundle_root / "flow-repair" / "scripts" / "flow-helpers-install.sh"
    assert bundle_installer.is_file()

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    env["FLOW_HELPERS_HOME"] = str(fake_home)
    inst = subprocess.run(
        ["bash", str(bundle_installer)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inst.returncode == 0, inst.stdout + inst.stderr
    assert "FLOW_HELPERS_SOURCE_KIND: plugin" in inst.stdout
    assert "FLOW_HELPERS_MANIFEST: verified" in inst.stdout
    installed_cm = fake_home / ".claude" / "scripts" / "counter-model-receipt.py"
    installed_lib = fake_home / ".claude" / "lib"
    assert installed_cm.is_file() and not installed_cm.is_symlink()
    for rel in (
        "agy_run.py",
        "agy_run.MANIFEST.sha256",
        "claude_run.py",
        "claude_run.MANIFEST.sha256",
        "counter_model/MANIFEST.sha256",
        "counter_model/agy.py",
        "counter_model/claude.py",
    ):
        p = installed_lib / rel
        assert p.is_file() and not p.is_symlink(), f"missing copied lib file: {rel}"

    # Verify the copied counter-model-receipt.py imports both runners from fake_home/.claude/lib.
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util, pathlib, sys; "
                "cm_path = pathlib.Path(sys.argv[1]); "
                "lib_root = pathlib.Path(sys.argv[2]).resolve(); "
                "sys.path.insert(0, str(cm_path.parent)); "
                "spec = importlib.util.spec_from_file_location('cm', cm_path); "
                "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
                "import lib.agy_run as ar, lib.claude_run as cr; "
                "assert pathlib.Path(ar.__file__).resolve().is_relative_to(lib_root), ar.__file__; "
                "assert pathlib.Path(cr.__file__).resolve().is_relative_to(lib_root), cr.__file__"
            ),
            str(installed_cm),
            str(installed_lib),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr

    (tmp_path / "repo").mkdir()
    target, head, _ = _make_repo(tmp_path / "repo")
    conv_id = "conv-installed-bundle-2230"
    run_res = _run_fake_agy_code_review(
        target, tmp_path / "agy-stub", version=_UNMEASURED_AGY, conversation_id=conv_id
    )
    packet_path = tmp_path / "agy-installed.json"
    agy_run.write_packet(run_res.packet, packet_path, target)

    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, conv_id, _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-inst", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    out_dir = tmp_path / "out-installed-agy"

    write_res = subprocess.run(
        [
            sys.executable, str(installed_cm), "write",
            "--dir", str(out_dir), "--issue", "2230", "--branch", "issue-2230-inst",
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
            "--head", head, "--at", "2026-12-24T00:00:00Z",
            "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-inst",
            "--reviewer-agy-packet", str(packet_path),
        ],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert write_res.returncode == 0, write_res.stdout + write_res.stderr
    receipt_path, = out_dir.glob("*.json")
    val_res = subprocess.run(
        [
            sys.executable, str(installed_cm), "validate",
            "--file", str(receipt_path), "--reviewer-agy-packet", str(packet_path),
        ],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_res.returncode == 0, val_res.stdout + val_res.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: reviewer:agy" in val_res.stdout

    # Also write and live-validate a bound Claude packet through the same copied installed bundle.
    claude_projects = tmp_path / "claude-projects"
    claude_session = "11111111-2222-3333-4444-555555555555"
    patch_bytes = _canonical_patch(target)
    _write_claude_review_session(
        claude_projects,
        claude_session,
        "claude-fable-5-2",
        patch_bytes,
        answer="## Findings\n\nNone - no defects found.\n",
    )
    claude_pkt = _write_claude_packet(
        tmp_path / "claude-installed.json",
        session_id=claude_session,
        projects_dir=claude_projects,
        model="claude-fable-5-2",
        head=head,
        patch_bytes=patch_bytes,
    )
    out_claude = tmp_path / "out-installed-claude"
    claude_tree = _write_review_tree(target, tmp_path / "tree-claude.json", scope="diff-only")
    cwrite = subprocess.run(
        [
            sys.executable, str(installed_cm), "write",
            "--dir", str(out_claude), "--issue", "2230", "--branch", "issue-2230-inst-claude",
            "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
            "--scope", "diff-only", "--network", "unverified",
            "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(claude_tree),
            "--head", head, "--at", "2026-12-24T00:00:00Z",
            "--claude-projects-dir", str(claude_projects), "--codex-sessions-dir", str(sessions_dir),
            "--implementer-thread-id", "codex-impl-inst",
            "--reviewer-claude-packet", str(claude_pkt),
        ],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cwrite.returncode == 0, cwrite.stdout + cwrite.stderr
    creceipt_path, = out_claude.glob("*.json")
    cval = subprocess.run(
        [
            sys.executable, str(installed_cm), "validate",
            "--file", str(creceipt_path),
            "--reviewer-claude-packet", str(claude_pkt),
        ],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cval.returncode == 0, cval.stdout + cval.stderr
    assert "COUNTER_MODEL_PACKET_VERIFIED: reviewer:claude" in cval.stdout
