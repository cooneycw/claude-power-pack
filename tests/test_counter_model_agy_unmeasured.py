"""#2220 end to end: an AGY review from an UNMEASURED agy CLI still yields a receipt
that write, validate and enrolment accept.

agy-run now runs a well-formed unmeasured version with a stderr warning. That is
useless to the wave if a receipt consumer still refuses it, so this drives the
real agy-run against a stub reporting 9.9.9, takes the conversation id from its
packet, and writes, validates and enrols a receipt naming that conversation as the
reviewer. Receipt evidence comes from agy's own transcript, which carries no CLI
version, so the receipt pipeline must not depend on the measured set.
"""

from __future__ import annotations

import json
from pathlib import Path

from lib import agy_run
from tests.test_agy_run import ENV, make_fake, plan
from tests.test_agy_run import repo as repo  # noqa: F401 - pytest fixture
from tests.test_counter_model_agy import (
    _agy_full_review_records,
    _git,
    _make_repo,
    _run_cli,
    _write_agy_logs,
    _write_codex_rollout,
    _write_review_tree,
    requires_git,
)

_UNMEASURED = "9.9.9"
_CONVERSATION = "conv-rev-unmeasured-2220"


@requires_git
def test_2220_receipt_from_an_unmeasured_agy_review_writes_validates_and_enrols(
    repo, tmp_path: Path, capfd,  # noqa: F811 - the imported fixture
) -> None:
    assert _UNMEASURED not in agy_run.AGY_MEASURED_VERSIONS
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt").mkdir()
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED, conversation_id=_CONVERSATION)
    packet = agy_run.run(plan(repo, fake, command="ask"), ENV).packet
    _out, err = capfd.readouterr()
    assert packet["agy_version"] == _UNMEASURED and packet["agy_version_measured"] is False
    assert packet["conversation_id"] == _CONVERSATION
    assert "AGY_RUN_WARNING: agy version '9.9.9' is not in measured versions" in err

    target, head, _ = _make_repo(tmp_path / "receipt")
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, packet["conversation_id"], _agy_full_review_records("gemini-4-neon-high", head))
    _write_codex_rollout(sessions_dir, "codex-impl-2220", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"
    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2220", "--branch", "issue-2220-fixture",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-thread-id", "codex-impl-2220",
        "--reviewer-agy-conversation-id", packet["conversation_id"],
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["reviewer"] == "agy/gemini-4-neon-high"
    assert receipt["reviewer_evidence"]["agy_conversation_id"] == _CONVERSATION

    val = _run_cli(target, ["validate", "--dir", str(receipt_dir)])
    assert val.returncode == 0, val.stdout + val.stderr
    _git(target, "add", str(receipt_path.relative_to(target)))
    _git(target, "commit", "-m", "receipt from an unmeasured agy review")
    enrol = _run_cli(target, ["enrolment", "--root", str(target), "--branch", "issue-2220-fixture",
                              "--mode", "enrolment"])
    assert enrol.returncode == 10, enrol.stdout + enrol.stderr
    assert "FLOW_FINISH_GATE_COUNTER_MODEL: receipt:" in enrol.stdout


@requires_git
def test_2220_receipt_with_an_unmeasured_agy_implementer_writes_validates_and_enrols(
    tmp_path: Path, capfd,
) -> None:
    """Codex pass 1 (partial accept): the implementer direction too. agy exec on a 9.9.9
    stub runs with the warning; its conversation is the implementer evidence of a
    receipt that an independent Codex reviewer completes."""
    assert _UNMEASURED not in agy_run.AGY_MEASURED_VERSIONS
    (tmp_path / "agy-stub").mkdir()
    (tmp_path / "receipt").mkdir()
    work = tmp_path / "exec-work"
    work.mkdir()
    fake = make_fake(tmp_path / "agy-stub", version=_UNMEASURED, conversation_id="conv-impl-unmeasured-2220")
    env = dict(ENV, PATH=f"{fake.parent}:{ENV['PATH']}")
    packet = agy_run.run_exec(
        agy_run.ExecPlan(cwd=work, prompt_text="implement", output=tmp_path / "exec.json", agy=str(fake)), env,
    ).packet
    assert packet["agy_version"] == _UNMEASURED and packet["agy_version_measured"] is False
    assert "AGY_RUN_WARNING: agy version '9.9.9' is not in measured versions" in capfd.readouterr().err

    target, head, _ = _make_repo(tmp_path / "receipt")
    brain_dir = tmp_path / "agy-brain"
    sessions_dir = tmp_path / "codex-sessions"
    _write_agy_logs(brain_dir, packet["conversation_id"], [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "implement feature"},
        {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
         "model": "gemini-4-neon-high", "content": "implemented"},
    ])
    _write_codex_rollout(sessions_dir, "codex-rev-2220", "gpt-6.3-astra", head=head)
    tree = _write_review_tree(target, tmp_path / "tree.json", scope="full")
    receipt_dir = target / "docs" / "measurements" / "counter-model"
    res = _run_cli(target, [
        "write", "--dir", str(receipt_dir), "--issue", "2220", "--branch", "issue-2220-fixture",
        "--status", "ran", "--passes", "1", "--accepted", "0", "--rejected", "0", "--deferred", "0",
        "--scope", "full", "--network", "unverified", "--review-limitation", "network-unprobed",
        "--local-credentials", "unknown", "--review-base", "origin/main", "--review-tree", str(tree),
        "--head", head, "--at", "2026-12-24T00:00:00Z",
        "--agy-brain-dir", str(brain_dir), "--codex-sessions-dir", str(sessions_dir),
        "--implementer-agy-conversation-id", packet["conversation_id"],
        "--reviewer-thread-id", "codex-rev-2220",
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    receipt_path, = receipt_dir.glob("*.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["implementer"] == "agy/gemini-4-neon-high"
    assert receipt["implementer_evidence"]["agy_conversation_id"] == "conv-impl-unmeasured-2220"
    # The documented gap (#2220 PR body): the receipt records the conversation, not the
    # CLI version - the packet is where agy_version / agy_version_measured live.
    assert "9.9.9" not in receipt_path.read_text(encoding="utf-8")
    val = _run_cli(target, ["validate", "--dir", str(receipt_dir)])
    assert val.returncode == 0, val.stdout + val.stderr
    _git(target, "add", str(receipt_path.relative_to(target)))
    _git(target, "commit", "-m", "receipt with an unmeasured agy implementer")
    enrol = _run_cli(target, ["enrolment", "--root", str(target), "--branch", "issue-2220-fixture",
                              "--mode", "enrolment"])
    assert enrol.returncode == 10, enrol.stdout + enrol.stderr
