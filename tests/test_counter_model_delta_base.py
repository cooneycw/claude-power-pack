"""Regression tests for delta (`--since`) review-base `scope: full` refusal (#2137)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "counter-model-receipt.py"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="git absent in the CI validate image"
)


@dataclass(frozen=True)
class DeltaFixture:
    repo: Path
    m0: str
    c1: str
    c2: str
    brain: Path
    conv_id: str
    codex_sessions: Path
    exec_log: Path
    obs_full: Path
    obs_unverified: Path
    env: dict[str, str]


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        text=True,
    ).strip()


def _clean_env(tmp_path: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(tmp_path / "tmp"),
    }


def _setup_two_commit_branch_and_evidence(tmp_path: Path) -> DeltaFixture:
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tmp").mkdir(parents=True, exist_ok=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "mod.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, "add", "mod.py")
    _git(repo, "commit", "-qm", "base M0")
    m0 = _git(repo, "rev-parse", "HEAD")
    _git(repo, "update-ref", "refs/remotes/origin/main", m0)

    _git(repo, "checkout", "-qb", "issue-2137-delta")
    (repo / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "mod.py")
    _git(repo, "commit", "-qm", "pass-1 commit C1")
    c1 = _git(repo, "rev-parse", "HEAD")

    (repo / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "mod.py")
    _git(repo, "commit", "-qm", "pass-2 fix C2")
    c2 = _git(repo, "rev-parse", "HEAD")

    brain = tmp_path / "agy-brain"
    conv_id = "2137aaaa-bbbb-4ccc-8ddd-eeeeeeee2137"
    logs = brain / conv_id / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    (logs / "transcript_full.jsonl").write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": "gemini-4-carbon-high",
        })
        + "\n",
        encoding="utf-8",
    )

    codex_sessions = tmp_path / "codex-sessions" / "2026" / "12" / "17"
    codex_sessions.mkdir(parents=True)
    thread_id = "rev-2137-thread"
    clean_report = "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
    exec_log = tmp_path / "rev-exec.jsonl"
    exec_log.write_text(
        "\n".join([
            json.dumps({"type": "thread.started", "thread_id": thread_id}),
            json.dumps({
                "type": "item.completed",
                "item": {"id": "cmd_1", "type": "command_execution", "exit_code": 0, "status": "completed"},
            }),
            json.dumps({
                "type": "item.completed",
                "item": {"type": "agent_message", "text": clean_report},
            }),
            json.dumps({"type": "turn.completed"}),
        ])
        + "\n",
        encoding="utf-8",
    )
    delta_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", c1, "--head", c2],
        cwd=repo,
        env=_clean_env(tmp_path),
        text=True,
    )
    (codex_sessions / f"rollout-2026-12-17T12-00-00-{thread_id}.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": thread_id}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
            json.dumps({
                "type": "response_item",
                "payload": {"role": "user", "content": f"<cpp-review-patch>\n{delta_patch}</cpp-review-patch>"},
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "call-1",
                    "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call-1",
                    "output": json.dumps({"exit_code": 0, "output": f"{c2}\n"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": clean_report}],
                },
            }),
        ])
        + "\n",
        encoding="utf-8",
    )

    before_full = tmp_path / "tree-before-full.json"
    obs_full = tmp_path / "tree-full.json"
    obs_unverified = tmp_path / "tree-unverified.json"
    env = _clean_env(tmp_path)
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(before_full)],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(before_full),
            "--output",
            str(obs_full),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(exec_log),
        ],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(before_full),
            "--output",
            str(obs_unverified),
            "--scope",
            "unverified",
            "--network",
            "blocked",
            "--exec-log",
            str(exec_log),
        ],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )
    return DeltaFixture(
        repo=repo,
        m0=m0,
        c1=c1,
        c2=c2,
        brain=brain,
        conv_id=conv_id,
        codex_sessions=codex_sessions,
        exec_log=exec_log,
        obs_full=obs_full,
        obs_unverified=obs_unverified,
        env=env,
    )


@pytest.mark.parametrize("required_flag", [[], ["--required"]], ids=["plain", "required"])
def test_write_refuses_full_scope_on_delta_base_and_accepts_same_review_on_default_base(
    tmp_path: Path, required_flag: list[str]
) -> None:
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    out_delta = tmp_path / "out-delta"
    common = [
        sys.executable,
        str(SCRIPT),
        "write",
        "--issue",
        "2137",
        "--branch",
        "issue-2137-delta",
        "--status",
        "ran",
        "--implementer-agy-conversation-id",
        fx.conv_id,
        "--agy-brain-dir",
        str(fx.brain),
        "--reviewer-exec-log",
        str(fx.exec_log),
        "--codex-sessions-dir",
        str(fx.codex_sessions),
        "--review-tree",
        str(fx.obs_full),
        "--scope",
        "full",
        "--network",
        "blocked",
        "--local-credentials",
        "absent",
        "--passes",
        "2",
        "--accepted",
        "1",
        "--rejected",
        "0",
        "--deferred",
        "0",
        *required_flag,
    ]
    bad = subprocess.run(
        [*common, "--dir", str(out_delta), "--review-base", fx.c1],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0, bad.stdout
    assert "delta" in bad.stderr.lower(), bad.stderr
    assert fx.c1 in bad.stderr, bad.stderr
    assert not out_delta.exists() or list(out_delta.glob("*.json")) == []

    # Re-binding the exact same review to origin/main is accepted and records review_delta=False.
    out_full = fx.repo / "docs" / "measurements" / "counter-model"
    good = subprocess.run(
        [*common, "--dir", str(out_full), "--review-base", "origin/main"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert good.returncode == 0, good.stderr
    [receipt_path] = list(out_full.glob("*.json"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["reviewed_artifact"]["review_delta"] is False
    val = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val.returncode == 0, val.stderr


def test_delta_receipt_records_review_delta_true_and_validate_required_refuses_forged_full_scope(
    tmp_path: Path,
) -> None:
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    out_dir = fx.repo / "docs" / "measurements" / "counter-model"

    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(out_dir),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-delta",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            fx.conv_id,
            "--agy-brain-dir",
            str(fx.brain),
            "--reviewer-exec-log",
            str(fx.exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_unverified),
            "--scope",
            "unverified",
            "--review-base",
            fx.c1,
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--required-review-skip-reason",
            "Pass 2 delta review; full review runs on receipt-binding pass",
            "--passes",
            "2",
            "--accepted",
            "1",
            "--rejected",
            "0",
            "--deferred",
            "0",
        ],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    [receipt_path] = list(out_dir.glob("*.json"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["reviewed_artifact"]["review_delta"] is True

    # Forging scope="full" on a delta-base receipt (even with skip_reason present) is refused
    # by both validate --required and enrolment.
    forged = json.loads(json.dumps(receipt))
    forged["scope"] = "full"
    forged["reviewed_artifact"]["method"] = "runtime-head"
    forged["reviewed_artifact"]["tree_observation"]["measurements"]["scope"] = "full"
    receipt_path.write_text(json.dumps(forged, indent=2) + "\n", encoding="utf-8")

    val = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val.returncode != 0, val.stdout
    val_out = val.stdout + val.stderr
    assert "delta" in val_out.lower() and fx.c1 in val_out, val_out

    enrol = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol.returncode != 10, enrol.stdout
    assert "delta" in (enrol.stdout + enrol.stderr).lower()

    # Non-boolean review_delta forgery is also refused across validate and enrolment.
    non_bool = json.loads(json.dumps(forged))
    non_bool["reviewed_artifact"]["review_delta"] = "false"
    receipt_path.write_text(json.dumps(non_bool, indent=2) + "\n", encoding="utf-8")
    enrol_non_bool = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_non_bool.returncode != 10, enrol_non_bool.stdout

    # Historical shape compatibility: removing review_delta restores pre-#2137 acceptance.
    historical = json.loads(json.dumps(forged))
    historical["reviewed_artifact"].pop("review_delta")
    historical.pop("required_review_skip_reason", None)
    receipt_path.write_text(json.dumps(historical, indent=2) + "\n", encoding="utf-8")
    val_hist = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_hist.returncode == 0, val_hist.stderr


def test_write_fails_closed_when_default_branch_cannot_be_resolved(tmp_path: Path) -> None:
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    _git(fx.repo, "update-ref", "-d", "refs/remotes/origin/main")
    _git(fx.repo, "branch", "-D", "main")
    out_dir = tmp_path / "out-no-default"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(out_dir),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-delta",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            fx.conv_id,
            "--agy-brain-dir",
            str(fx.brain),
            "--reviewer-exec-log",
            str(fx.exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_full),
            "--scope",
            "full",
            "--review-base",
            fx.c1,
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--passes",
            "1",
            "--accepted",
            "0",
            "--rejected",
            "0",
            "--deferred",
            "0",
        ],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0, proc.stdout
    assert "default" in proc.stderr.lower() or "merge-base" in proc.stderr.lower(), proc.stderr
