"""Regression tests for delta (`--since`) review-base `scope: full` refusal (#2137)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "counter-model-receipt.py"
FINISH_GATE = ROOT / "scripts" / "flow-finish-gate.sh"
CONTROL_DIR = ROOT / "controls" / "counter-model-delta-base"
CONTROL_RUNNER = CONTROL_DIR / "run-case.py"
CONTROL_ANCHOR = CONTROL_DIR / "anchors" / "pre-2137-counter-model-receipt.py"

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
    full_exec_log: Path
    delta_exec_log: Path
    obs_full: Path
    obs_delta_unverified: Path
    env: dict[str, str]


def _load_receipt_module():
    spec = importlib.util.spec_from_file_location("cm_receipt_2137", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _base_env(tmp_path: Path) -> dict[str, str]:
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tmp").mkdir(parents=True, exist_ok=True)
    return isolated_git_environment({
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(tmp_path / "tmp"),
        "PYTHONPATH": str(ROOT),
    })


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    ).strip()


def _write_codex_review_artifacts(
    *,
    tmp_path: Path,
    codex_sessions: Path,
    thread_id: str,
    patch: str,
    head_sha: str,
    label: str,
) -> Path:
    clean_report = (
        "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
    )
    exec_log = tmp_path / f"rev-exec-{label}.jsonl"
    exec_log.write_text(
        "\n".join([
            json.dumps({"type": "thread.started", "thread_id": thread_id}),
            json.dumps({
                "type": "item.completed",
                "item": {
                    "id": "cmd_1",
                    "type": "command_execution",
                    "exit_code": 0,
                    "status": "completed",
                },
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
    (codex_sessions / f"rollout-2026-12-17T12-00-00-{thread_id}.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": thread_id}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "role": "user",
                    "content": f"<cpp-review-patch>\n{patch}</cpp-review-patch>",
                },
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
                    "output": json.dumps({"exit_code": 0, "output": f"{head_sha}\n"}),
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
    return exec_log


def _setup_two_commit_branch_and_evidence(tmp_path: Path) -> DeltaFixture:
    repo = tmp_path / "repo"
    env = init_disposable_repository(
        repo, initial_branch="main", environment=_base_env(tmp_path)
    )
    (repo / "mod.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, env, "add", "mod.py")
    _git(repo, env, "commit", "-qm", "base M0")
    m0 = _git(repo, env, "rev-parse", "HEAD")
    _git(repo, env, "update-ref", "refs/remotes/origin/main", m0)

    _git(repo, env, "checkout", "-qb", "issue-2137-delta")
    (repo / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, env, "add", "mod.py")
    _git(repo, env, "commit", "-qm", "pass-1 commit C1")
    c1 = _git(repo, env, "rev-parse", "HEAD")

    (repo / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, env, "add", "mod.py")
    _git(repo, env, "commit", "-qm", "pass-2 fix C2")
    c2 = _git(repo, env, "rev-parse", "HEAD")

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

    full_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", c2],
        cwd=repo,
        env=env,
        text=True,
    )
    delta_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", c1, "--head", c2],
        cwd=repo,
        env=env,
        text=True,
    )
    full_exec_log = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=codex_sessions,
        thread_id="rev-2137-full",
        patch=full_patch,
        head_sha=c2,
        label="full",
    )
    delta_exec_log = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=codex_sessions,
        thread_id="rev-2137-delta",
        patch=delta_patch,
        head_sha=c2,
        label="delta",
    )

    before = tmp_path / "tree-before.json"
    obs_full = tmp_path / "tree-full.json"
    obs_delta_unverified = tmp_path / "tree-delta-unverified.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(before)],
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
            str(before),
            "--output",
            str(obs_full),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(full_exec_log),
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
            str(before),
            "--output",
            str(obs_delta_unverified),
            "--scope",
            "unverified",
            "--network",
            "blocked",
            "--exec-log",
            str(delta_exec_log),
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
        full_exec_log=full_exec_log,
        delta_exec_log=delta_exec_log,
        obs_full=obs_full,
        obs_delta_unverified=obs_delta_unverified,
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
        str(fx.full_exec_log),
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
    assert bad.returncode == 1, bad.stdout
    assert "refuses scope=full on a delta (--since) review base" in bad.stderr, bad.stderr
    assert fx.c1 in bad.stderr, bad.stderr
    assert not out_delta.exists() or list(out_delta.glob("*.json")) == []

    # Binding that genuinely full review of C2 to origin/main succeeds with review_delta=False.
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

    # Validate and render from outside fx.repo (Run-location lane) as well as inside fx.repo.
    val = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=tmp_path,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val.returncode == 0, val.stderr
    rendered = subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rendered.returncode == 0, rendered.stderr

    # Linked-worktree checkout lane: run negative delta write FIRST on clean linked worktree (HIGH 3),
    # then run positive default-base write and enrolment inside the linked worktree.
    linked = tmp_path / "linked-wt"
    _git(fx.repo, fx.env, "worktree", "add", "-q", "--detach", str(linked), fx.c2)
    linked_bad_out = tmp_path / "out-linked-delta"
    bad_linked = subprocess.run(
        [*common, "--dir", str(linked_bad_out), "--review-base", fx.c1],
        cwd=linked,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_linked.returncode == 1, bad_linked.stdout
    assert "refuses scope=full on a delta (--since) review base" in bad_linked.stderr, bad_linked.stderr
    assert fx.c1 in bad_linked.stderr, bad_linked.stderr
    assert not linked_bad_out.exists() or list(linked_bad_out.glob("*.json")) == []

    linked_out = linked / "docs" / "measurements" / "counter-model"
    good_linked = subprocess.run(
        [*common, "--dir", str(linked_out), "--review-base", "origin/main"],
        cwd=linked,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert good_linked.returncode == 0, good_linked.stderr
    enrol_linked = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(linked),
            "--branch",
            "issue-2137-delta",
            "--mode",
            "enrolment",
        ],
        cwd=tmp_path,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_linked.returncode == 10, enrol_linked.stdout + enrol_linked.stderr


def test_delta_receipt_refuses_true_false_missing_and_non_boolean_forgeries_across_all_readers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
            str(fx.delta_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_delta_unverified),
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

    # Honest unverified delta receipt with explicit skip reason passes enrolment (exit 10).
    enrol_honest = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_honest.returncode == 10, enrol_honest.stdout + enrol_honest.stderr
    assert "honestly skipped" in enrol_honest.stdout

    # 1. Forging scope="full" with review_delta=True is refused by validate (both modes) and enrolment.
    forged_true = json.loads(json.dumps(receipt))
    forged_true["scope"] = "full"
    forged_true["reviewed_artifact"]["method"] = "runtime-head"
    forged_true["reviewed_artifact"]["tree_observation"]["measurements"]["scope"] = "full"
    receipt_path.write_text(json.dumps(forged_true, indent=2) + "\n", encoding="utf-8")

    for req_args in ([], ["--required"]):
        val = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", *req_args, "--file", str(receipt_path)],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert val.returncode == 1, val.stdout
        assert "refuses scope=full on a delta" in val.stdout and fx.c1 in val.stdout, val.stdout

    enrol = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol.returncode == 16, enrol.stdout
    assert "refuses scope=full on a delta" in enrol.stdout

    # 2. HIGH 1: Forging review_delta=False while retaining merge_base=C1 is refused by
    # in-memory validate(required=True), required_review_problems(), CLI validate --required
    # (from inside and outside fx.repo), render --required, enrolment --mode gate, AND
    # scripts/flow-finish-gate.sh --enrolment-only.
    forged_false = json.loads(json.dumps(forged_true))
    forged_false["reviewed_artifact"]["review_delta"] = False
    forged_false.pop("required_review_skip_reason", None)
    receipt_path.write_text(json.dumps(forged_false, indent=2) + "\n", encoding="utf-8")

    mod = _load_receipt_module()
    monkeypatch.chdir(fx.repo)
    assert mod.required_review_problems(forged_false), (
        "in-memory required_review_problems accepted forged review_delta=False"
    )
    assert mod.validate(forged_false, required=True), (
        "in-memory validate(required=True) accepted forged review_delta=False"
    )

    for run_cwd in (fx.repo, tmp_path):
        val_false = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
            cwd=run_cwd,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert val_false.returncode == 1, val_false.stdout
        assert fx.c1 in val_false.stdout and fx.m0 in val_false.stdout, val_false.stdout

    render_false = subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert render_false.returncode == 1, render_false.stdout

    enrol_false = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=tmp_path,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_false.returncode == 16, enrol_false.stdout
    assert fx.c1 in enrol_false.stdout and fx.m0 in enrol_false.stdout, enrol_false.stdout

    if shutil.which("bash") is not None:
        gate_env = {**fx.env, "CM_RECEIPT_HELPER": str(SCRIPT), "FLOW_GATE_CPP_DIR": str(ROOT)}
        gate_res = subprocess.run(
            ["bash", str(FINISH_GATE), "--enrolment-only", "--branch", "issue-2137-delta"],
            cwd=fx.repo,
            env=gate_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert gate_res.returncode == 1, gate_res.stdout + gate_res.stderr
        assert "FLOW_FINISH_GATE: fail (counter-model line unknown)" in gate_res.stdout

    # 2b. Pass-2 HIGH 1: Forging review_delta=False AND replacing merge_base with M0 (while retaining
    # base_sha=C1 and delta patch_sha256) — AND replacing both base_sha and merge_base with M0 while
    # retaining delta patch_sha256 — must be refused by in-memory and CLI required checks + enrolment.
    forged_mb = json.loads(json.dumps(forged_false))
    forged_mb["reviewed_artifact"]["merge_base"] = fx.m0
    receipt_path.write_text(json.dumps(forged_mb, indent=2) + "\n", encoding="utf-8")
    assert mod.required_review_problems(forged_mb), "accepted forged merge_base=M0 with base_sha=C1"
    assert mod.validate(forged_mb, required=True), "validate(required=True) accepted forged merge_base=M0"
    val_forged_mb = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_forged_mb.returncode == 1, val_forged_mb.stdout
    enrol_forged_mb = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_forged_mb.returncode == 16, enrol_forged_mb.stdout

    forged_both = json.loads(json.dumps(forged_mb))
    forged_both["reviewed_artifact"]["base_sha"] = fx.m0
    receipt_path.write_text(json.dumps(forged_both, indent=2) + "\n", encoding="utf-8")
    assert mod.required_review_problems(forged_both), "accepted forged base_sha=M0 + merge_base=M0 with delta patch"
    enrol_forged_both = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_forged_both.returncode == 16, enrol_forged_both.stdout

    # 2c. Pass-2 HIGH 2: Unavailable merge_base object, missing artifact identity keys, and validation
    # outside any git repository must all fail closed rather than silently disabling enforcement.
    unavail_mb = json.loads(json.dumps(forged_false))
    unavail_mb["reviewed_artifact"]["merge_base"] = "f" * 40
    receipt_path.write_text(json.dumps(unavail_mb, indent=2) + "\n", encoding="utf-8")
    assert mod.required_review_problems(unavail_mb), "accepted unavailable 40-hex merge_base"
    val_unavail = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_unavail.returncode == 1, val_unavail.stdout
    enrol_unavail = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_unavail.returncode == 16, enrol_unavail.stdout

    for missing_key in ("target_head", "base_sha", "merge_base"):
        stripped_id = json.loads(json.dumps(forged_false))
        stripped_id["reviewed_artifact"].pop(missing_key)
        receipt_path.write_text(json.dumps(stripped_id, indent=2) + "\n", encoding="utf-8")
        enrol_missing_id = subprocess.run(
            [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert enrol_missing_id.returncode == 16, f"{missing_key}: {enrol_missing_id.stdout}"

    outside_dir = tmp_path / "outside-any-git"
    outside_dir.mkdir()
    outside_receipt = outside_dir / "forged.json"
    outside_receipt.write_text(json.dumps(forged_false, indent=2) + "\n", encoding="utf-8")
    val_outside = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(outside_receipt)],
        cwd=outside_dir,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_outside.returncode == 1, val_outside.stdout

    # 3. Deleting review_delta on a C1-based receipt (even when backdated before 2026-12-17, AND even
    # when base_sha/merge_base are replaced with unavailable 40-hex SHAs while target_head=C2 is reachable):
    # standalone historical shape check (validate without --required) remains compatible, while current
    # merge-evidence enforcement (validate --required, required_review_problems, and enrolment) refuses!
    deleted_flag = json.loads(json.dumps(forged_false))
    deleted_flag["reviewed_artifact"].pop("review_delta")
    deleted_flag["recorded_at"] = "2026-11-01T00:00:00Z"
    receipt_path.write_text(json.dumps(deleted_flag, indent=2) + "\n", encoding="utf-8")

    val_shape_only = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_shape_only.returncode == 0, val_shape_only.stdout + val_shape_only.stderr

    val_deleted_req = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_deleted_req.returncode == 1, val_deleted_req.stdout

    enrol_deleted = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_deleted.returncode == 16, enrol_deleted.stdout

    # Pass-3 HIGH 1: Backdated + review_delta deleted + unavailable 40-hex base_sha/merge_base on reachable C2.
    backdated_unavail = json.loads(json.dumps(deleted_flag))
    backdated_unavail["reviewed_artifact"]["base_sha"] = "e" * 40
    backdated_unavail["reviewed_artifact"]["merge_base"] = "e" * 40
    receipt_path.write_text(json.dumps(backdated_unavail, indent=2) + "\n", encoding="utf-8")
    assert mod.required_review_problems(backdated_unavail), (
        "backdated receipt with omitted review_delta and unavailable base objects bypassed required_review_problems"
    )
    assert mod.validate(backdated_unavail, required=True), (
        "backdated receipt with omitted review_delta and unavailable base objects bypassed validate(required=True)"
    )
    enrol_backdated_unavail = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_backdated_unavail.returncode == 16, enrol_backdated_unavail.stdout

    # Pass-3 HIGH 2 & Pass-4 HIGH 2 / MEDIUM 7:
    # Start from a completely valid schema-1 carrier (with counts, red_cases, passes, and
    # review-limitation network-unprobed so no unrelated missing-field or proxy error fires).
    obs_no_probe = json.loads(json.dumps(forged_false["reviewed_artifact"]["tree_observation"]))
    obs_no_probe["measurements"] = {
        "scope": "full",
        "network": "unverified",
        "network_source": "unverified",
        "exec_log_sha256": None,
    }
    valid_schema1_base = {
        "schema": 1,
        "recorded_at": "2026-12-17T12:00:00Z",
        "issue": "2137",
        "branch": "issue-2137-delta",
        "head": fx.c2,
        "status": "ran",
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
        "implementer": "claude/claude-opus-4-6",
        "reviewer": "codex/gpt-6.3-astra",
        "scope": "full",
        "network": "unverified",
        "local_credentials": "absent",
        "review_limitations": ["network-unprobed"],
        "reviewed_artifact": {
            "tree_observation": obs_no_probe,
        },
    }
    # Baseline: historical plain validate() accepts the legacy schema-1 shape without modern keys.
    assert mod.validate(valid_schema1_base) == [], mod.validate(valid_schema1_base)

    # Observation-only schema-1 downgrade (no modern keys): required verification & enrolment MUST
    # refuse because full-scope merge evidence requires schema 5 with complete artifact identities!
    receipt_path.write_text(json.dumps(valid_schema1_base, indent=2) + "\n", encoding="utf-8")
    obs_only_probs = mod.required_review_problems(valid_schema1_base, repo_root=fx.repo)
    assert any("full-scope merge evidence requires schema 5" in p for p in obs_only_probs), obs_only_probs
    val_obs_only = mod.validate(valid_schema1_base, required=True, repo_root=fx.repo)
    assert any("full-scope merge evidence requires schema 5" in p for p in val_obs_only), val_obs_only
    for mode in ("gate", "enrolment"):
        enrol_obs = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "enrolment",
                "--root",
                str(fx.repo),
                "--branch",
                "issue-2137-delta",
                "--mode",
                mode,
            ],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert enrol_obs.returncode == 16, enrol_obs.stdout
        assert "full-scope merge evidence requires schema 5" in enrol_obs.stdout

    # Schema-1 with modern binding fields added: plain validate(), validate(required=True), and enrolment
    # MUST all fail with the exact schema-specific diagnostic.
    downgraded = json.loads(json.dumps(valid_schema1_base))
    downgraded["reviewed_artifact"].update({
        "review_delta": False,
        "base_sha": fx.c1,
        "merge_base": fx.c1,
    })
    receipt_path.write_text(json.dumps(downgraded, indent=2) + "\n", encoding="utf-8")
    plain_dg = mod.validate(downgraded)
    assert any("modern reviewed_artifact binding fields require schema 5" in p for p in plain_dg), plain_dg
    req_dg = mod.required_review_problems(downgraded, repo_root=fx.repo)
    assert any("modern reviewed_artifact binding fields require schema 5" in p for p in req_dg), req_dg
    enrol_downgraded = subprocess.run(
        [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_downgraded.returncode == 16, enrol_downgraded.stdout
    assert "modern reviewed_artifact binding fields require schema 5" in enrol_downgraded.stdout

    # 4. Non-boolean review_delta values ("false", 0, 1, None) are refused in both
    # validate --required (exit 1) and enrolment --mode gate (exit 16) with the boolean diagnostic.
    for bad_value in ("false", 0, 1, None):
        non_bool = json.loads(json.dumps(forged_false))
        non_bool["reviewed_artifact"]["review_delta"] = bad_value
        receipt_path.write_text(json.dumps(non_bool, indent=2) + "\n", encoding="utf-8")

        val_nb = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(receipt_path)],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert val_nb.returncode == 1, f"{bad_value!r}: {val_nb.stdout}"
        assert "reviewed_artifact.review_delta must be a boolean" in val_nb.stdout

        enrol_nb = subprocess.run(
            [sys.executable, str(SCRIPT), "enrolment", "--root", str(fx.repo), "--mode", "gate"],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert enrol_nb.returncode == 16, f"{bad_value!r}: {enrol_nb.stdout}"
        assert "reviewed_artifact.review_delta must be a boolean" in enrol_nb.stdout


def test_default_branch_resolver_handles_non_main_default_and_refuses_ambiguous_or_stale_refs(
    tmp_path: Path,
) -> None:
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    _git(fx.repo, fx.env, "branch", "-D", "main")

    def run_write(out_name: str, base_ref: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "write",
                "--dir",
                str(tmp_path / out_name),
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
                str(fx.full_exec_log),
                "--codex-sessions-dir",
                str(fx.codex_sessions),
                "--review-tree",
                str(fx.obs_full),
                "--scope",
                "full",
                "--review-base",
                base_ref,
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

    # 1. Competing conventional refs without origin/HEAD (origin/develop=M0 and retained origin/main=C1)
    # must fail closed as ambiguous rather than picking origin/main and misclassifying C1 as full.
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/develop", fx.m0)
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/main", fx.c1)
    ambig = run_write("out-ambiguous", fx.c1)
    assert ambig.returncode == 1, ambig.stdout
    assert "ambiguous" in ambig.stderr.lower(), ambig.stderr

    # 2. Setting verified default branch refs/remotes/origin/develop=M0 (with origin/HEAD) resolves M0
    # unambiguously, so C1 is refused as delta and origin/develop is accepted as full.
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultOid", fx.m0)
    delta_dev = run_write("out-dev-delta", fx.c1)
    assert delta_dev.returncode == 1, delta_dev.stdout
    assert "refuses scope=full on a delta" in delta_dev.stderr
    good_dev = run_write("out-dev-full", "origin/develop")
    assert good_dev.returncode == 0, good_dev.stderr
    _git(fx.repo, fx.env, "config", "--local", "--unset-all", "counterModel.verifiedDefaultRef")
    _git(fx.repo, fx.env, "config", "--local", "--unset-all", "counterModel.verifiedDefaultOid")

    # 3. With a local bare origin advertising develop=M0, a stale origin/HEAD -> origin/main=C1 is refused.
    bare_origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-q", "--initial-branch=develop", str(bare_origin)],
        env=fx.env,
        check=True,
    )
    _git(fx.repo, fx.env, "remote", "add", "origin", str(bare_origin))
    _git(fx.repo, fx.env, "push", "-q", "origin", f"{fx.m0}:refs/heads/develop", f"{fx.c1}:refs/heads/main")
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    stale_sym = run_write("out-stale-sym", fx.c1)
    assert stale_sym.returncode == 1, stale_sym.stdout
    assert "origin/head" in stale_sym.stderr.lower() or "default-branch" in stale_sym.stderr.lower()

    # 4. Removing all default-branch candidates and remote fails closed, and restoring origin/main=M0 resolves.
    _git(fx.repo, fx.env, "remote", "remove", "origin")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/HEAD")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/main")
    missing = run_write("out-no-default", fx.c1)
    assert missing.returncode == 1, missing.stdout
    assert "default-branch" in missing.stderr.lower(), missing.stderr

    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/main", fx.m0)
    restored = run_write("out-restored", "origin/main")
    assert restored.returncode == 0, restored.stderr

    # 5. Pass-2 MEDIUM 1: A lone non-conventional feature tracking ref (origin/issue-2137-delta=C1)
    # without origin/HEAD must fail closed rather than treating the feature branch as default.
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/main")
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/issue-2137-delta", fx.c1)
    lone_feature = run_write("out-lone-feature", fx.c1)
    assert lone_feature.returncode == 1, lone_feature.stdout
    assert "default-branch" in lone_feature.stderr.lower() or "ambiguous" in lone_feature.stderr.lower()

    # 6. Pass-2 MEDIUM 2 & Pass-3 MEDIUM 6: Transport sentinel proves URL rewrite is blocked without
    # invoking the rewritten remote helper, and SCP-like host:repo is never treated as local even when
    # a matching ./host:repo directory exists.
    sentinel_bin = tmp_path / "sentinel-bin"
    sentinel_bin.mkdir()
    sentinel_witness = tmp_path / "sentinel-transport-called"
    helper = sentinel_bin / "git-remote-sentinel"
    helper.write_text(
        f"#!/bin/sh\necho invoked > {str(sentinel_witness)!r}\nexit 1\n",
        encoding="utf-8",
    )
    helper.chmod(0o755)
    sentinel_env = {**fx.env, "PATH": f"{sentinel_bin}{os.pathsep}{fx.env['PATH']}"}
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/issue-2137-delta")
    _git(fx.repo, fx.env, "remote", "add", "origin", bare_origin.resolve().as_uri())
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/develop", fx.m0)
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "config", "--local", "url.sentinel://blocked/.insteadOf", "file://")
    rewritten = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(tmp_path / "out-url-rewrite"),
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
            str(fx.full_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_full),
            "--scope",
            "full",
            "--review-base",
            "origin/develop",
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
        env=sentinel_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rewritten.returncode == 1, rewritten.stdout
    assert not sentinel_witness.exists(), "URL rewrite invoked git-remote-sentinel instead of blocking protocol"
    assert "non-file transport" in rewritten.stderr.lower() or "probe failed" in rewritten.stderr.lower()
    _git(fx.repo, fx.env, "config", "--local", "--unset", "url.sentinel://blocked/.insteadOf")

    # SCP-like host:repo URL with a matching local directory `./host:repo` AND stale previously verified
    # main=M0 after remote switched default to release=M0 and main advanced to C1 (Pass-4 LOW 3 & Pass-5 MEDIUM 2):
    mod_local = _load_receipt_module()
    scp_holder = tmp_path / "scp-holder"
    scp_holder.mkdir()
    scp_dir = scp_holder / "host:repo"
    subprocess.run(["cp", "-a", str(bare_origin), str(scp_dir)], check=True)
    assert scp_dir.is_dir()
    assert mod_local._resolve_local_origin_path("host:repo", scp_holder) is None
    _git(fx.repo, fx.env, "remote", "set-url", "origin", "host:repo")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/release", fx.m0)
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/main", fx.c1)
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/main")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultOid", fx.m0)
    stale_network = run_write("out-stale-network", fx.c1)
    assert stale_network.returncode == 1, stale_network.stdout
    assert "moved from verified tip" in stale_network.stderr.lower(), stale_network.stderr
    shutil.rmtree(scp_holder)

    # Trusted preparation establishing verified default branch refs/remotes/origin/release=M0 in local Git
    # metadata (with matching origin/HEAD) succeeds even when an unrelated divergent origin/develop exists!
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/develop", fx.c1)
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/release")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultOid", fx.m0)
    obs_verified_dev = tmp_path / "tree-verified-dev.json"
    before_dev = tmp_path / "tree-before-dev.json"
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--default-ref",
            "refs/remotes/origin/release",
            "--output",
            str(before_dev),
        ],
        cwd=fx.repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(before_dev),
            "--default-ref",
            "refs/remotes/origin/release",
            "--output",
            str(obs_verified_dev),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(fx.full_exec_log),
        ],
        cwd=fx.repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    bad_ver_dev = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(tmp_path / "out-ver-dev-bad"),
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
            str(fx.full_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(obs_verified_dev),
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
    assert bad_ver_dev.returncode == 1, bad_ver_dev.stdout
    assert "refuses scope=full on a delta" in bad_ver_dev.stderr
    good_ver_dev = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(tmp_path / "out-ver-dev-good"),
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
            str(fx.full_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(obs_verified_dev),
            "--scope",
            "full",
            "--review-base",
            "origin/release",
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
    assert good_ver_dev.returncode == 0, good_ver_dev.stderr


def test_shallow_and_detached_refless_clones_fail_closed_on_unverifiable_delta_history(
    tmp_path: Path,
) -> None:
    """Pass-2 HIGH 2 & MEDIUM 4: Shallow (depth-1, depth-1+tree:0) and detached ref-less checkouts
    cannot verify missing delta history and must fail closed on forged full-scope delta receipts."""
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    out_dir = tmp_path / "written"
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
            str(fx.delta_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_delta_unverified),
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
    [src_receipt] = list(out_dir.glob("*.json"))
    forged = json.loads(src_receipt.read_text(encoding="utf-8"))
    forged["scope"] = "full"
    forged["reviewed_artifact"]["method"] = "runtime-head"
    forged["reviewed_artifact"]["review_delta"] = False
    forged["reviewed_artifact"]["tree_observation"]["measurements"]["scope"] = "full"
    forged.pop("required_review_skip_reason", None)

    _git(fx.repo, fx.env, "config", "uploadpack.allowFilter", "true")
    m0_tree = _git(fx.repo, fx.env, "rev-parse", f"{fx.m0}^{{tree}}")
    c2_tree = _git(fx.repo, fx.env, "rev-parse", f"{fx.c2}^{{tree}}")
    clone_variants = (
        (["--depth=1"], [], True, False),
        ([], ["--filter=tree:0"], False, True),
        (["--depth=1"], ["--filter=tree:0"], True, True),
    )
    for idx, (depth_args, extra_clone_args, expect_shallow, expect_promisor) in enumerate(clone_variants):
        shallow = tmp_path / f"shallow-{idx}"
        subprocess.run(
            [
                "git",
                "-c",
                "protocol.file.allow=always",
                "clone",
                "--quiet",
                *(["--no-checkout"] if (expect_shallow and expect_promisor) else []),
                *depth_args,
                "--branch",
                "issue-2137-delta",
                *extra_clone_args,
                fx.repo.resolve().as_uri(),
                str(shallow),
            ],
            env=fx.env,
            check=True,
        )
        if expect_shallow:
            assert _git(shallow, fx.env, "rev-parse", "--is-shallow-repository") == "true"
        promisor_witness = tmp_path / f"promisor-called-{idx}"
        if expect_promisor:
            if not expect_shallow:
                _git(shallow, fx.env, "update-ref", "refs/remotes/origin/main", fx.m0)
            assert _git(shallow, fx.env, "config", "--get", "remote.origin.promisor") == "true"
            fake_up = tmp_path / f"fake-upload-pack-{idx}.sh"
            fake_up.write_text(
                f"#!/bin/sh\necho fetched > {str(promisor_witness)!r}\nexit 1\n",
                encoding="utf-8",
            )
            fake_up.chmod(0o755)
            _git(shallow, fx.env, "config", "remote.origin.uploadpack", str(fake_up))
            no_lazy_env = {**fx.env, "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"}
            probe_tree = c2_tree if expect_shallow else m0_tree
            missing_tree_check = subprocess.run(
                ["git", "-c", "protocol.allow=never", "-C", str(shallow), "cat-file", "-e", probe_tree],
                env=no_lazy_env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert missing_tree_check.returncode != 0, "expected tree object to be omitted by --filter=tree:0"
            assert not promisor_witness.exists()

        # Pass a default-base receipt whose M0 tree is missing in the filtered clone (or M0 commit missing in depth-1):
        # validation must refuse with an unavailable-evidence diagnostic WITHOUT contacting the promisor remote!
        full_out = tmp_path / f"full-out-{idx}"
        full_proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "write",
                "--dir",
                str(full_out),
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
                str(fx.full_exec_log),
                "--codex-sessions-dir",
                str(fx.codex_sessions),
                "--review-tree",
                str(fx.obs_full),
                "--scope",
                "full",
                "--review-base",
                "origin/main",
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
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
        assert full_proc.returncode == 0, full_proc.stderr
        [full_src] = list(full_out.glob("*.json"))

        rdir = shallow / "docs" / "measurements" / "counter-model"
        rdir.mkdir(parents=True)
        rpath = rdir / full_src.name
        rpath.write_bytes(
            full_src.read_bytes()
            if (expect_promisor and not expect_shallow)
            else (json.dumps(forged, indent=2) + "\n").encode()
        )

        val_sh = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(rpath)],
            cwd=shallow,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert val_sh.returncode == 1, val_sh.stdout
        assert not promisor_witness.exists(), "validate --required contacted promisor remote in partial clone"
        assert (
            "cannot compute canonical diff" in val_sh.stdout
            or "is unavailable in git history" in val_sh.stdout
        ), val_sh.stdout

        enrol_sh = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "enrolment",
                "--root",
                str(shallow),
                "--branch",
                "issue-2137-delta",
                "--mode",
                "enrolment",
            ],
            cwd=shallow,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert enrol_sh.returncode == 16, enrol_sh.stdout
        assert not promisor_witness.exists(), "enrolment contacted promisor remote in partial clone"

    # Detached ref-less checkout (all refs/heads and refs/remotes deleted) also fails closed.
    detached = tmp_path / "detached-refless"
    subprocess.run(["cp", "-a", str(fx.repo), str(detached)], check=True)
    _git(detached, fx.env, "checkout", "-q", "--detach", fx.c2)
    _git(detached, fx.env, "branch", "-D", "issue-2137-delta", "main")
    _git(detached, fx.env, "update-ref", "-d", "refs/remotes/origin/main")
    det_rdir = detached / "docs" / "measurements" / "counter-model"
    det_rdir.mkdir(parents=True)
    det_rpath = det_rdir / src_receipt.name
    det_rpath.write_text(json.dumps(forged, indent=2) + "\n", encoding="utf-8")

    val_det = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(det_rpath)],
        cwd=detached,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_det.returncode == 1, val_det.stdout
    enrol_det = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(detached),
            "--branch",
            "issue-2137-delta",
            "--mode",
            "enrolment",
        ],
        cwd=detached,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_det.returncode == 16, enrol_det.stdout


def test_negative_control_rejects_writer_that_emits_forbidden_receipt_even_if_validator_refuses(
    tmp_path: Path,
) -> None:
    """HIGH 4 / Pass-3 LOW 1: If write emits the forbidden receipt and only validate/enrolment refuses,
    bad-delta-base-full-scope must return UNKNOWN (exit 2), never BAD (exit 1), with witness proof."""
    witness = tmp_path / "hybrid-writer-emitted.witness"
    hybrid_gate = tmp_path / "hybrid-gate.py"
    hybrid_gate.write_text(
        "import glob, json, os, pathlib, subprocess, sys\n"
        f"anchor = {str(CONTROL_ANCHOR)!r}\n"
        f"live = {str(SCRIPT)!r}\n"
        f"witness = pathlib.Path({str(witness)!r})\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'write':\n"
        "    rc = subprocess.call([sys.executable, anchor, *sys.argv[1:]])\n"
        "    if rc == 0 and '--dir' in sys.argv:\n"
        "        d = sys.argv[sys.argv.index('--dir') + 1]\n"
        "        for p in glob.glob(os.path.join(d, '*.json')):\n"
        "            obj = json.load(open(p, encoding='utf-8'))\n"
        "            obj.setdefault('reviewed_artifact', {})['review_delta'] = True\n"
        "            open(p, 'w', encoding='utf-8').write(json.dumps(obj, indent=2) + '\\n')\n"
        "            witness.write_text(p, encoding='utf-8')\n"
        "    raise SystemExit(rc)\n"
        "os.execv(sys.executable, [sys.executable, live, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    bad_case = CONTROL_DIR / "cases" / "bad-delta-base-full-scope"
    res = subprocess.run(
        [sys.executable, str(CONTROL_RUNNER), str(bad_case), str(hybrid_gate)],
        cwd=ROOT,
        env=_base_env(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert witness.is_file(), "hybrid writer did not emit the forbidden receipt"
    assert res.returncode == 2, f"expected UNKNOWN exit 2, got {res.returncode}: {res.stdout}"
    assert res.stdout.strip() == "CM_DELTA_BASE: UNKNOWN"


def test_pre_2137_receipts_cross_diff_config_staged_install_and_ci_preparation(
    tmp_path: Path,
) -> None:
    """Pass-3 HIGH 3, MEDIUM 1, MEDIUM 3, and LOW 2:
    - Committed pre-#2137 2026-12-17 receipts without review_delta pass validate --required.
    - Changing diff.context=5 / diff.algorithm=patience / diff.noprefix=true in validator git config
      preserves canonical patch_sha256 verification.
    - Staged ~/.claude/scripts installation (flow-helpers-install.sh) under umask 0022 and 0002 enforces
      the delta guard identically.
    - Woodpecker CI detached checkout with retained origin/pr + fetched origin/main + symbolic-ref
      origin/HEAD enrols genuine main-based receipts (exit 10), and 3 failed main fetches stop early.
    """
    # Build a multi-line diff fixture so diff.context=3 vs diff.context=5 produces different unified hunks
    # unless _canonical_git_diff pins --unified=3 and diff presentation config.
    # (Archival single-file validation of committed #2136 and #2117 records runs unconditionally inside
    # the owned archival corpus_repo in test_pass4_... so shallow/promisor host checkouts never false-red.)
    repo = tmp_path / "ctx-repo"
    env = init_disposable_repository(repo, initial_branch="main", environment=_base_env(tmp_path))
    lines_m0 = [f"line_{i} = {i}\n" for i in range(20)]
    (repo / "mod.py").write_text("".join(lines_m0), encoding="utf-8")
    _git(repo, env, "add", "mod.py")
    _git(repo, env, "commit", "-qm", "M0")
    m0 = _git(repo, env, "rev-parse", "HEAD")
    _git(repo, env, "update-ref", "refs/remotes/origin/main", m0)

    _git(repo, env, "checkout", "-qb", "issue-2137-ctx")
    lines_c1 = list(lines_m0)
    lines_c1[10] = "line_10 = 999\n"
    (repo / "mod.py").write_text("".join(lines_c1), encoding="utf-8")
    _git(repo, env, "add", "mod.py")
    _git(repo, env, "commit", "-qm", "C1")
    c1 = _git(repo, env, "rev-parse", "HEAD")

    brain = tmp_path / "brain"
    conv_id = "2137cccc-dddd-4eee-8fff-000000002137"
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
    sessions = tmp_path / "sessions" / "2026" / "12" / "17"
    sessions.mkdir(parents=True)
    patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", c1],
        cwd=repo,
        env=env,
        text=True,
    )
    exec_log = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=sessions,
        thread_id="rev-ctx",
        patch=patch,
        head_sha=c1,
        label="ctx",
    )
    before = tmp_path / "ctx-before.json"
    obs = tmp_path / "ctx-obs.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(before)],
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
            str(before),
            "--output",
            str(obs),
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

    # Install staged helper copy into private HOME via flow-helpers-install.sh and test under umask 0022 & 0002.
    staged_helper = Path(env["HOME"]) / ".claude" / "scripts" / "counter-model-receipt.py"
    if shutil.which("bash") is not None:
        subprocess.run(
            ["bash", str(ROOT / "scripts" / "flow-helpers-install.sh")],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
        )
    else:
        staged_helper.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SCRIPT, staged_helper)

    out_dir = repo / "docs" / "measurements" / "counter-model"
    old_umask = os.umask(0o002)
    try:
        w_res = subprocess.run(
            [
                sys.executable,
                str(staged_helper),
                "write",
                "--dir",
                str(out_dir),
                "--issue",
                "2137",
                "--branch",
                "issue-2137-ctx",
                "--status",
                "ran",
                "--implementer-agy-conversation-id",
                conv_id,
                "--agy-brain-dir",
                str(brain),
                "--reviewer-exec-log",
                str(exec_log),
                "--codex-sessions-dir",
                str(sessions),
                "--review-tree",
                str(obs),
                "--scope",
                "full",
                "--review-base",
                "origin/main",
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
                "--passes",
                "1",
                "--accepted",
                "0",
                "--rejected",
                "0",
                "--deferred",
                "0",
            ],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        os.umask(old_umask)
    assert w_res.returncode == 0, w_res.stderr
    [rpath] = list(out_dir.glob("*.json"))

    # Also verify pre-#2137 receipt without review_delta dated 2026-12-17T15:00:00Z passes under diff.context=5!
    _git(repo, env, "config", "--local", "diff.context", "5")
    _git(repo, env, "config", "--local", "diff.algorithm", "patience")
    _git(repo, env, "config", "--local", "diff.noprefix", "true")
    _git(repo, env, "config", "--local", "diff.mnemonicPrefix", "true")

    val_ctx = subprocess.run(
        [sys.executable, str(staged_helper), "validate", "--required", "--file", str(rpath)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_ctx.returncode == 0, val_ctx.stdout + val_ctx.stderr

    pre_2137_obj = json.loads(rpath.read_text(encoding="utf-8"))
    pre_2137_obj["recorded_at"] = "2026-12-17T15:00:00Z"
    pre_2137_obj["reviewed_artifact"].pop("review_delta")
    rpath.write_text(json.dumps(pre_2137_obj, indent=2) + "\n", encoding="utf-8")
    val_pre = subprocess.run(
        [sys.executable, str(staged_helper), "validate", "--required", "--file", str(rpath)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_pre.returncode == 0, val_pre.stdout + val_pre.stderr

    # Detached CI checkout simulation with retained origin/pr AND origin/main (Pass-3 MEDIUM 1 / Red case 8):
    _git(repo, env, "add", str(rpath.relative_to(repo)))
    _git(repo, env, "commit", "-qm", "record receipt")
    pr_tip = _git(repo, env, "rev-parse", "HEAD")
    _git(repo, env, "checkout", "-q", "main")
    ci_clone = tmp_path / "ci-detached"
    ci_env = init_disposable_repository(ci_clone, initial_branch="temp-init", environment=_base_env(tmp_path))
    _git(ci_clone, ci_env, "remote", "add", "origin", repo.resolve().as_uri())
    subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "-C",
            str(ci_clone),
            "fetch",
            "--quiet",
            "origin",
            f"{pr_tip}:refs/remotes/origin/pr",
        ],
        env=ci_env,
        check=True,
    )
    _git(ci_clone, ci_env, "checkout", "-q", "--detach", "refs/remotes/origin/pr")

    # Execute the exact Woodpecker counter-model-enrolment preparation snippet + real flow-finish-gate.sh!
    wp = (ROOT / ".woodpecker.yml").read_text(encoding="utf-8")
    cm_step = wp.split("\n  counter-model-enrolment:\n", 1)[1].split("\n  negative-controls:\n", 1)[0]
    assert "python3 scripts/counter-model-receipt.py prepare-default-ref --fetch" in cm_step
    assert "${" not in cm_step
    wp_block = cm_step.split("      - |\n", 1)[1].split("      - bash scripts/flow-finish-gate.sh", 1)[0]
    wp_script = "\n".join(line[8:] if line.startswith("        ") else line for line in wp_block.splitlines())
    _git(ci_clone, ci_env, "config", "--replace-all", "remote.origin.fetch", "+refs/heads/pr:refs/remotes/origin/pr")
    (ci_clone / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SCRIPT, ci_clone / "scripts" / "counter-model-receipt.py")
    shutil.copy2(
        SCRIPT.with_name("counter-model-codex-projection.json"),
        ci_clone / "scripts" / "counter-model-codex-projection.json",
    )
    shutil.copytree(ROOT / "lib" / "counter_model", ci_clone / "lib" / "counter_model", dirs_exist_ok=True)
    if shutil.which("bash") is not None:
        ci_prep_env = {
            **ci_env,
            "PATH": f"{Path(sys.executable).parent}:{ci_env['PATH']}",
            "CI_COMMIT_SOURCE_BRANCH": "issue-2137-ctx",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "protocol.file.allow",
            "GIT_CONFIG_VALUE_0": "always",
        }
        subprocess.run(
            ["bash", "-e", "-c", "sleep() { :; }\n" + wp_script],
            cwd=ci_clone,
            env=ci_prep_env,
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        subprocess.run(
            [
                "git",
                "-c",
                "protocol.file.allow=always",
                "-C",
                str(ci_clone),
                "fetch",
                "--quiet",
                "origin",
                "refs/heads/main:refs/remotes/origin/main",
            ],
            env=ci_env,
            check=True,
        )
        _git(ci_clone, ci_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        _git(ci_clone, ci_env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/main")
        _git(ci_clone, ci_env, "config", "--local", "counterModel.verifiedDefaultOid", m0)
    _git(ci_clone, ci_env, "remote", "set-url", "origin", "https://github.example.invalid/owner/repo.git")
    ci_enrol = subprocess.run(
        [
            sys.executable,
            str(staged_helper),
            "enrolment",
            "--root",
            str(ci_clone),
            "--branch",
            "issue-2137-ctx",
            "--mode",
            "enrolment",
        ],
        cwd=ci_clone,
        env=ci_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ci_enrol.returncode == 10, ci_enrol.stdout + ci_enrol.stderr

    # Red case 8b: Three failed main fetches in Woodpecker's counter-model-enrolment snippet stop before the gate.
    if shutil.which("bash") is not None:
        fail_clone = tmp_path / "ci-fail-fetch"
        fail_env = init_disposable_repository(
            fail_clone, initial_branch="main", environment=_base_env(tmp_path)
        )
        (fail_clone / "x.txt").write_text("1\n", encoding="utf-8")
        _git(fail_clone, fail_env, "add", "x.txt")
        _git(fail_clone, fail_env, "commit", "-qm", "init")
        _git(fail_clone, fail_env, "remote", "add", "origin", str(tmp_path / "nonexistent-origin.git"))
        (fail_clone / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(SCRIPT, fail_clone / "scripts" / "counter-model-receipt.py")
        shutil.copy2(
            SCRIPT.with_name("counter-model-codex-projection.json"),
            fail_clone / "scripts" / "counter-model-codex-projection.json",
        )
        shutil.copytree(ROOT / "lib" / "counter_model", fail_clone / "lib" / "counter_model", dirs_exist_ok=True)
        gate_sentinel = tmp_path / "gate-ran-despite-failed-fetch"
        wp_block = cm_step.split("      - |\n", 1)[1].split("      - bash scripts/flow-finish-gate.sh", 1)[0]
        wp_script = "\n".join(line[8:] if line.startswith("        ") else line for line in wp_block.splitlines())
        runner_script = (
            "set -e\nsleep() { :; }\n"
            + wp_script
            + f"\necho gate > {str(gate_sentinel)!r}\n"
        )
        fail_res = subprocess.run(
            ["bash", "-c", runner_script],
            cwd=fail_clone,
            env={**fail_env, "PATH": f"{Path(sys.executable).parent}:{fail_env['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )
        assert fail_res.returncode == 1, fail_res.stdout + fail_res.stderr
        assert "could not fetch main reference after 3 attempts" in fail_res.stdout
        assert not gate_sentinel.exists(), "gate ran after 3 failed main fetches"


def test_fixture_and_control_ignore_inherited_git_dir_and_index_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MEDIUM 2 & Pass-2 MEDIUM 3: Inherited GIT_DIR / GIT_INDEX_FILE must never route fixture commits
    or branch renames (including Copilot's review_run fixture) into a caller-owned repo."""
    canary = tmp_path / "canary-repo"
    canary_env = init_disposable_repository(
        canary, initial_branch="canary-branch", environment=_base_env(tmp_path)
    )
    (canary / "canary.txt").write_text("untouched\n", encoding="utf-8")
    _git(canary, canary_env, "add", "canary.txt")
    _git(canary, canary_env, "commit", "-qm", "canary initial")
    before_head = _git(canary, canary_env, "rev-parse", "HEAD")
    before_branch = _git(canary, canary_env, "branch", "--show-current")
    before_refs = _git(canary, canary_env, "show-ref")
    before_status = _git(canary, canary_env, "status", "--porcelain")

    monkeypatch.setenv("GIT_DIR", str(canary / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(canary / ".git" / "index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(canary))

    fx = _setup_two_commit_branch_and_evidence(tmp_path / "sub")
    assert fx.c2 != before_head

    good_case = CONTROL_DIR / "cases" / "good-default-base-full-scope"
    ctrl = subprocess.run(
        [sys.executable, str(CONTROL_RUNNER), str(good_case), str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ctrl.returncode == 0, ctrl.stdout + ctrl.stderr

    copilot_sub = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tests/test_copilot.py::test_actual_launcher_output_feeds_receipt_writer_and_validator",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert copilot_sub.returncode == 0, copilot_sub.stdout + copilot_sub.stderr

    # Pass-4 MEDIUM 6: controls/counter-model-required-review/run-case.py must also isolate its
    # disposable repository from inherited GIT_DIR / GIT_INDEX_FILE / GIT_WORK_TREE!
    req_ctrl_dir = ROOT / "controls" / "counter-model-required-review"
    req_ctrl_runner = req_ctrl_dir / "run-case.py"
    req_good_case = req_ctrl_dir / "cases" / "good-full-posture"
    req_ctrl = subprocess.run(
        [sys.executable, str(req_ctrl_runner), str(req_good_case), str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert req_ctrl.returncode == 0, req_ctrl.stdout + req_ctrl.stderr

    # Pass-5 MEDIUM 5: Every changed test fixture that creates/updates disposable Git refs must also
    # isolate GIT_DIR, GIT_WORK_TREE, and GIT_INDEX_FILE so caller repositories are never modified!
    for node_id in (
        "tests/test_claude_run.py::test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer[repo]",
        "tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[ordinary-gate]",
        "tests/test_counter_model_schema_versions.py::test_legacy_shape_and_current_enrolment_have_independent_contracts[True]",
        "tests/test_flow_finish_gate.py::test_a_receipt_at_an_ancestor_commit_still_satisfies",
        "tests/test_counter_model_facts.py::test_offline_shape_validation_and_renderer_do_not_repeat_the_writer_fetch",
        "tests/test_counter_model_facts_fetch.py::test_enrolment_policy_checks_facts_shape_and_digest_without_fetch",
    ):
        sub_res = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", node_id],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert sub_res.returncode == 0, f"{node_id} failed:\n{sub_res.stdout}\n{sub_res.stderr}"

    if shutil.which("bash") is not None:
        enrol_ctrl_json = json.loads(
            (ROOT / "controls" / "counter-model-enrolment" / "control.json").read_text(encoding="utf-8")
        )
        unicode_case = ROOT / "controls" / "counter-model-enrolment" / "cases" / "good-decoded-unicode-branch"
        inv = [
            arg.replace("{case}", str(unicode_case)).replace("{gate}", str(FINISH_GATE))
            for arg in enrol_ctrl_json["invocation"]
        ]
        uni_res = subprocess.run(
            inv,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert uni_res.returncode == enrol_ctrl_json["good_exit"], uni_res.stdout + uni_res.stderr

    assert _git(canary, canary_env, "branch", "--show-current") == before_branch
    assert _git(canary, canary_env, "rev-parse", "HEAD") == before_head
    assert _git(canary, canary_env, "show-ref") == before_refs
    assert _git(canary, canary_env, "status", "--porcelain") == before_status


def test_pass4_default_ref_authority_unavailable_target_and_archival_corpus(
    tmp_path: Path,
) -> None:
    """Pass-4 HIGH 1, HIGH 3, HIGH 5:
    - Neither review-tree --default-ref nor receipt reviewed_artifact.default_ref can select a
      delta commit or revision expression (~1) as trusted default-branch authority.
    - Omitting review_delta with an unavailable target/base fails closed at required gates and render --required.
    - Committed pre-#2137 receipts on the authoritative default branch pass archival validate --required
      and render --required regardless of local object retention, without granting current merge approval.
    """
    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    mod = _load_receipt_module()

    # 1. HIGH 1: review-tree --default-ref rejects revision expressions and disagrees-with-authority claims.
    rev_expr_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--default-ref",
            "refs/heads/issue-2137-delta~1",
            "--output",
            str(tmp_path / "bad-revexpr-tree.json"),
        ],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rev_expr_res.returncode != 0, "review-tree accepted a Git revision expression for --default-ref"

    _git(fx.repo, fx.env, "update-ref", "refs/heads/other-delta", fx.c1)
    wrong_auth_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--default-ref",
            "refs/heads/other-delta",
            "--output",
            str(tmp_path / "bad-auth-tree.json"),
        ],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert wrong_auth_res.returncode != 0, "review-tree allowed --default-ref to override authoritative origin/main"

    # Build a delta receipt forged to scope=full and inject default_ref claims into the receipt JSON.
    out_dir = tmp_path / "delta-written"
    w_delta = subprocess.run(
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
            str(fx.delta_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_delta_unverified),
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
            "delta pass",
            "--passes",
            "2",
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
    assert w_delta.returncode == 0, w_delta.stderr
    [delta_file] = list(out_dir.glob("*.json"))
    base_forged = json.loads(delta_file.read_text(encoding="utf-8"))
    base_forged["scope"] = "full"
    base_forged.pop("required_review_skip_reason", None)
    base_forged["reviewed_artifact"]["method"] = "runtime-head"
    base_forged["reviewed_artifact"]["review_delta"] = False
    base_forged["reviewed_artifact"]["tree_observation"]["measurements"]["scope"] = "full"

    rdir = fx.repo / "docs" / "measurements" / "counter-model"
    rdir.mkdir(parents=True, exist_ok=True)
    rpath = rdir / delta_file.name

    for claimed_ref in ("refs/heads/issue-2137-delta~1", "refs/heads/other-delta"):
        forged_ref = json.loads(json.dumps(base_forged))
        forged_ref["reviewed_artifact"]["default_ref"] = claimed_ref
        rpath.write_text(json.dumps(forged_ref, indent=2) + "\n", encoding="utf-8")
        v_res = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(rpath)],
            cwd=fx.repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert v_res.returncode == 1, f"{claimed_ref}: {v_res.stdout}"
        for mode in ("gate", "enrolment"):
            e_res = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "enrolment",
                    "--root",
                    str(fx.repo),
                    "--branch",
                    "issue-2137-delta",
                    "--mode",
                    mode,
                ],
                cwd=fx.repo,
                env=fx.env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert e_res.returncode == 16, f"{claimed_ref} ({mode}): {e_res.stdout}"

    # 2. HIGH 3: Omitting review_delta and setting head / target_head / base_sha / merge_base to
    # unavailable 40-hex commits MUST fail required_review_problems, validate --required, and render --required!
    unavail_target = json.loads(json.dumps(base_forged))
    unavail_target["reviewed_artifact"].pop("review_delta", None)
    fake_head = "d" * 40
    fake_base = "e" * 40
    unavail_target["head"] = fake_head
    unavail_target["reviewed_artifact"]["target_head"] = fake_head
    unavail_target["reviewed_artifact"]["base_sha"] = fake_base
    unavail_target["reviewed_artifact"]["merge_base"] = fake_base
    for side in ("before", "after"):
        unavail_target["reviewed_artifact"]["tree_observation"][side]["head"] = fake_head
    rpath.write_text(json.dumps(unavail_target, indent=2) + "\n", encoding="utf-8")

    probs_unavail = mod.required_review_problems(unavail_target, repo_root=fx.repo)
    assert any("unavailable in git history" in p for p in probs_unavail), probs_unavail
    val_unavail = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(rpath)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_unavail.returncode == 1, val_unavail.stdout
    assert "unavailable in git history" in val_unavail.stdout
    ren_unavail = subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(rpath)],
        cwd=fx.repo,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ren_unavail.returncode == 1, ren_unavail.stdout

    # 3. HIGH 5: Archival default-branch corpus compatibility across ALL previously accepted committed receipts,
    # independent of whether historical squashed branch commits remain locally reachable!
    corpus_repo = tmp_path / "corpus-repo"
    c_env = init_disposable_repository(corpus_repo, initial_branch="main", environment=_base_env(tmp_path))
    corpus_dir = corpus_repo / "docs" / "measurements" / "counter-model"
    corpus_dir.mkdir(parents=True)

    # Create a reachable historical squashed delta commit chain in corpus_repo/.git/objects so object
    # retention is explicitly tested alongside unreachable historical corpus receipts!
    (corpus_repo / "app.py").write_text("v0\n", encoding="utf-8")
    _git(corpus_repo, c_env, "add", "app.py")
    _git(corpus_repo, c_env, "commit", "-qm", "M0")
    hist_m0 = _git(corpus_repo, c_env, "rev-parse", "HEAD")
    _git(corpus_repo, c_env, "checkout", "-qb", "hist-delta-branch")
    (corpus_repo / "app.py").write_text("v1\n", encoding="utf-8")
    _git(corpus_repo, c_env, "commit", "-qam", "H1")
    hist_c1 = _git(corpus_repo, c_env, "rev-parse", "HEAD")
    (corpus_repo / "app.py").write_text("v2\n", encoding="utf-8")
    _git(corpus_repo, c_env, "commit", "-qam", "H2")
    hist_c2 = _git(corpus_repo, c_env, "rev-parse", "HEAD")
    _git(corpus_repo, c_env, "checkout", "-q", "main")

    # Copy the exact historical pre-#2137 corpus up to the pre-#2137 anchor timestamp cutoff
    # (2026-12-17T204002Z-issue-2117.json), so future post-#2137 ran OR skipped receipts never
    # alter the pinned 91-record historical population (Pass-6 HIGH 7).
    src_corpus = ROOT / "docs" / "measurements" / "counter-model"
    historical_cutoff = "2026-12-17T204002Z-issue-2117.json"

    def _select_historical_pre2137(directory: Path) -> tuple[list[Path], int]:
        selected: list[Path] = []
        full_count = 0
        for candidate in sorted(directory.glob("*.json")):
            if candidate.name > historical_cutoff:
                continue
            obj = json.loads(candidate.read_text(encoding="utf-8"))
            art = obj.get("reviewed_artifact")
            if isinstance(art, dict) and "review_delta" in art:
                continue
            if obj.get("status") == "skipped" or (
                isinstance(art, dict)
                and "tree_observation" in art
                and (
                    obj.get("scope") == "full"
                    and (
                        obj.get("network") in ("blocked", "open")
                        or obj.get("review_limitations") == ["network-unprobed"]
                        or bool(obj.get("required_review_skip_reason"))
                    )
                    or bool(obj.get("required_review_skip_reason"))
                )
            ):
                selected.append(candidate)
                if obj.get("status") == "ran" and obj.get("scope") == "full":
                    full_count += 1
        return selected, full_count

    selected_files, full_pre_count = _select_historical_pre2137(src_corpus)
    for src_file in selected_files:
        shutil.copy2(src_file, corpus_dir / src_file.name)
    copied_names = [p.name for p in selected_files]
    import hashlib as _hashlib

    assert len(copied_names) == 91, f"expected all 91 pre-#2137 required receipts, found {len(copied_names)}"
    assert full_pre_count == 80, f"expected all 80 pre-#2137 full-scope receipts, found {full_pre_count}"
    assert (
        _hashlib.sha256("\n".join(copied_names).encode("utf-8")).hexdigest()
        == "50718f34c8c0bd57433ca0f2ab044ef1a8dab5033453fc16ae0eb652e68b6ebe"
    )
    # Prove a newly committed future skipped receipt does not grow the historical population.
    skip_probe_dir = tmp_path / "skip-probe-corpus"
    shutil.copytree(corpus_dir, skip_probe_dir)
    (skip_probe_dir / "2026-12-25T000000Z-issue-9999.json").write_text(
        json.dumps({
            "schema": 1,
            "recorded_at": "2026-12-25T00:00:00Z",
            "issue": "9999",
            "branch": "issue-9999-future-skip",
            "head": "a" * 40,
            "status": "skipped",
            "skip_reason": "tier-1-docs-only",
            "implementer": "claude/claude-opus-5",
            "reviewer": None,
        }),
        encoding="utf-8",
    )
    probe_selected, probe_full = _select_historical_pre2137(skip_probe_dir)
    assert [p.name for p in probe_selected] == copied_names and probe_full == 80

    # Also add the reachable historical delta receipt on main (simulating issue-2028 / issue-2039 / issue-2111).
    reachable_hist = json.loads(json.dumps(base_forged))
    reachable_hist["reviewed_artifact"].pop("review_delta", None)
    reachable_hist["branch"] = "hist-delta-branch"
    reachable_hist["head"] = hist_c2
    reachable_hist["reviewed_artifact"]["target_head"] = hist_c2
    reachable_hist["reviewed_artifact"]["base_sha"] = hist_c1
    reachable_hist["reviewed_artifact"]["merge_base"] = hist_c1

    reachable_hist["reviewed_artifact"]["patch_sha256"] = _hashlib.sha256(
        mod._canonical_git_diff(hist_c1, hist_c2, cwd=corpus_repo)
    ).hexdigest()
    hist_c2_tree = _git(corpus_repo, c_env, "rev-parse", f"{hist_c2}^{{tree}}")
    for side in ("before", "after"):
        reachable_hist["reviewed_artifact"]["tree_observation"][side]["head"] = hist_c2
        reachable_hist["reviewed_artifact"]["tree_observation"][side]["tree"] = hist_c2_tree
    hist_file = corpus_dir / "2026-12-08T000000Z-issue-2028-hist.json"
    hist_file.write_text(json.dumps(reachable_hist, indent=2) + "\n", encoding="utf-8")

    _git(corpus_repo, c_env, "add", "docs/measurements/counter-model")
    _git(corpus_repo, c_env, "commit", "-qm", "merge historical receipts to main")
    main_tip = _git(corpus_repo, c_env, "rev-parse", "HEAD")
    _git(corpus_repo, c_env, "update-ref", "refs/remotes/origin/main", main_tip)
    _git(corpus_repo, c_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    assert hist_m0 != main_tip

    val_corpus = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--dir", str(corpus_dir)],
        cwd=corpus_repo,
        env=c_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_corpus.returncode == 0, val_corpus.stdout + val_corpus.stderr
    assert "COUNTER_MODEL_ARCHIVAL_EXAMINED: 92" in val_corpus.stdout
    assert "COUNTER_MODEL_RECEIPTS: archival-ok" in val_corpus.stdout
    # HIGH 6: Also exercise single-file required validation of #2136 and #2117 inside the owned archival repo!
    for owned_name in (
        "2026-12-17T114602Z-issue-2136.json",
        "2026-12-17T204002Z-issue-2117.json",
    ):
        owned_single = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(corpus_dir / owned_name)],
            cwd=corpus_repo,
            env=c_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert owned_single.returncode == 0, f"{owned_name}: {owned_single.stdout + owned_single.stderr}"
        assert "COUNTER_MODEL_RECEIPTS: archival-ok" in owned_single.stdout

    ren_archival = subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(hist_file)],
        cwd=corpus_repo,
        env=c_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ren_archival.returncode == 0, ren_archival.stdout + ren_archival.stderr
    assert "archival record on default branch (not current merge approval)" in ren_archival.stdout

    # Archival status NEVER grants current branch merge approval in enrolment!
    _git(corpus_repo, c_env, "checkout", "-q", "hist-delta-branch")
    (corpus_repo / "docs" / "measurements" / "counter-model").mkdir(parents=True, exist_ok=True)
    shutil.copy2(tmp_path / "delta-written" / delta_file.name, hist_file)
    hist_file.write_text(json.dumps(reachable_hist, indent=2) + "\n", encoding="utf-8")
    enrol_hist = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(corpus_repo),
            "--branch",
            "hist-delta-branch",
            "--mode",
            "enrolment",
        ],
        cwd=corpus_repo,
        env=c_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_hist.returncode == 16, enrol_hist.stdout
    assert "refuses scope=full on a delta" in enrol_hist.stdout


def test_pass4_promisor_missing_target_inter_hunk_claude_parity_and_plan_rebinding(
    tmp_path: Path,
) -> None:
    """Pass-4 MEDIUM 2, MEDIUM 3, MEDIUM 4, MEDIUM 5, MEDIUM 8, LOW 2, LOW 4:
    - Missing target head in a promisor clone refuses enrolment (exit 18 unresolvable) without invoking upload-pack.
    - Separated hunks + multiple files keep identical canonical diff across counter-model-receipt.py and
      lib/claude_run.py under diff.context=5, diff.interHunkContext=100, and diff.orderFile.
    - Plan-record rebinding (both runtime-head and captured-patch) retains verified default-branch authority.
    - Required-review negative control classifies unavailable-base history errors as UNKNOWN (exit 2), never BAD.
    - Staged and generated Codex helpers enforce both delta refusal and default acceptance under 0022 and 0002,
      and extracted Woodpecker CI preparation + flow-finish-gate.sh --enrolment-only passes on restricted refspec.
    """
    from lib import claude_run

    fx = _setup_two_commit_branch_and_evidence(tmp_path)
    mod = _load_receipt_module()

    # 1. MEDIUM 2: Promisor clone with missing target head must NOT invoke upload-pack during enrolment!
    _git(fx.repo, fx.env, "config", "uploadpack.allowFilter", "true")
    promisor = tmp_path / "promisor-missing-target"
    subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "clone",
            "--quiet",
            "--branch",
            "issue-2137-delta",
            "--filter=tree:0",
            fx.repo.resolve().as_uri(),
            str(promisor),
        ],
        env=fx.env,
        check=True,
    )
    up_witness = tmp_path / "enrolment-promisor-uploadpack-called"
    fake_up = tmp_path / "enrol-upload-pack.sh"
    fake_up.write_text(f"#!/bin/sh\necho called > {str(up_witness)!r}\nexit 1\n", encoding="utf-8")
    fake_up.chmod(0o755)
    _git(promisor, fx.env, "config", "remote.origin.uploadpack", str(fake_up))
    p_rdir = promisor / "docs" / "measurements" / "counter-model"
    p_rdir.mkdir(parents=True)
    (p_rdir / "missing-target.json").write_text(
        json.dumps({
            "schema": 5,
            "recorded_at": "2026-12-18T00:00:00Z",
            "issue": "2137",
            "branch": "issue-2137-delta",
            "head": "f" * 40,
            "status": "ran",
            "passes": 1,
            "implementer": "agy/gemini-4-carbon-high",
            "reviewer": "codex/gpt-6.3-astra",
            "scope": "full",
        })
        + "\n",
        encoding="utf-8",
    )
    enrol_prom = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(promisor),
            "--branch",
            "issue-2137-delta",
            "--mode",
            "enrolment",
        ],
        cwd=promisor,
        env=fx.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not up_witness.exists(), "enrolment selection invoked promisor upload-pack on missing head!"
    assert enrol_prom.returncode == 18, enrol_prom.stdout
    assert "unresolvable:" in enrol_prom.stdout

    # 2. MEDIUM 3 & MEDIUM 4: Separated hunks + multiple files under diff.context=5, diff.interHunkContext=100,
    # and diff.orderFile agree byte-for-byte between _canonical_git_diff and claude_run.build_prompt!
    ih_repo = tmp_path / "interhunk-repo"
    ih_env = init_disposable_repository(ih_repo, initial_branch="main", environment=_base_env(tmp_path))
    base_lines = [f"row_{i:02d} = {i}\n" for i in range(30)]
    (ih_repo / "alpha.py").write_text("".join(base_lines), encoding="utf-8")
    (ih_repo / "zeta.py").write_text("z = 1\n", encoding="utf-8")
    _git(ih_repo, ih_env, "add", "alpha.py", "zeta.py")
    _git(ih_repo, ih_env, "commit", "-qm", "base")
    ih_base = _git(ih_repo, ih_env, "rev-parse", "HEAD")
    _git(ih_repo, ih_env, "update-ref", "refs/remotes/origin/main", ih_base)
    _git(ih_repo, ih_env, "checkout", "-qb", "issue-2137-ih")
    changed_lines = list(base_lines)
    changed_lines[2] = "row_02 = 200\n"
    changed_lines[25] = "row_25 = 2500\n"
    (ih_repo / "alpha.py").write_text("".join(changed_lines), encoding="utf-8")
    (ih_repo / "zeta.py").write_text("z = 2\n", encoding="utf-8")
    _git(ih_repo, ih_env, "commit", "-qam", "two separated hunks and two files")
    ih_head = _git(ih_repo, ih_env, "rev-parse", "HEAD")

    baseline_patch = mod._canonical_git_diff(ih_base, ih_head, cwd=ih_repo)
    order_file = tmp_path / "reverse.order"
    order_file.write_text("zeta.py\nalpha.py\n", encoding="utf-8")
    _git(ih_repo, ih_env, "config", "--local", "diff.context", "5")
    _git(ih_repo, ih_env, "config", "--local", "diff.interHunkContext", "100")
    _git(ih_repo, ih_env, "config", "--local", "diff.orderFile", str(order_file))

    configured_patch = mod._canonical_git_diff(ih_base, ih_head, cwd=ih_repo)
    assert configured_patch == baseline_patch, "canonical diff changed under interHunkContext / orderFile!"

    c_plan = claude_run.Plan(
        command="code-review",
        root=ih_repo,
        prompt_text="Check separated hunks.",
        base="origin/main",
        claude="/bin/true",
        network=False,
        timeout=30,
        layers=claude_run.ALL_LAYERS,
    )
    prompt_str, _ = claude_run.build_prompt(c_plan, ih_head)
    claude_patch = prompt_str.split("<cpp-review-patch>\n", 1)[1].split("</cpp-review-patch>", 1)[0].encode()
    assert claude_patch == baseline_patch, "claude_run.build_prompt patch diverged from _canonical_git_diff!"

    # 3. MEDIUM 5: Plan-record move rebinding (both runtime-head and captured-patch) retains verified default!
    pr_repo = tmp_path / "plan-rebind-repo"
    subprocess.run(["cp", "-a", str(fx.repo), str(pr_repo)], check=True)
    _git(pr_repo, fx.env, "branch", "-D", "main")
    _git(pr_repo, fx.env, "update-ref", "-d", "refs/remotes/origin/main")
    _git(pr_repo, fx.env, "remote", "add", "origin", "https://github.example.invalid/owner/repo.git")
    _git(pr_repo, fx.env, "update-ref", "refs/remotes/origin/release", fx.m0)
    _git(pr_repo, fx.env, "update-ref", "refs/remotes/origin/develop", fx.c1)
    _git(pr_repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release")
    _git(pr_repo, fx.env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/release")
    _git(pr_repo, fx.env, "config", "--local", "counterModel.verifiedDefaultOid", fx.m0)

    # Review happens at C2, then a plan-record-only commit C3 is added on top!
    full_c2_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/release", "--head", fx.c2],
        cwd=pr_repo,
        env=fx.env,
        text=True,
    )
    pr_sessions = tmp_path / "pr-sessions" / "2026" / "12" / "18"
    pr_sessions.mkdir(parents=True)
    pr_exec_full = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=pr_sessions,
        thread_id="rev-pr-full",
        patch=full_c2_patch,
        head_sha=fx.c2,
        label="pr-full",
    )
    pr_before = tmp_path / "pr-before.json"
    pr_obs_full = tmp_path / "pr-obs-full.json"
    pr_obs_diff = tmp_path / "pr-obs-diff.json"
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--default-ref",
            "refs/remotes/origin/release",
            "--output",
            str(pr_before),
        ],
        cwd=pr_repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(pr_before),
            "--default-ref",
            "refs/remotes/origin/release",
            "--output",
            str(pr_obs_full),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(pr_exec_full),
        ],
        cwd=pr_repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(pr_before),
            "--default-ref",
            "refs/remotes/origin/release",
            "--output",
            str(pr_obs_diff),
            "--scope",
            "diff-only",
            "--network",
            "blocked",
            "--exec-log",
            str(pr_exec_full),
        ],
        cwd=pr_repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    plan_doc = pr_repo / "docs" / "flow-runs" / "issue-2137.lanes-demonstrated.md"
    plan_doc.parent.mkdir(parents=True, exist_ok=True)
    plan_doc.write_text("# lanes\n", encoding="utf-8")
    _git(pr_repo, fx.env, "add", "docs/flow-runs/issue-2137.lanes-demonstrated.md")
    _git(pr_repo, fx.env, "commit", "-qm", "docs(flow): update plan record")

    for method_scope, obs_path, skip_args in (
        ("full", pr_obs_full, []),
        ("diff-only", pr_obs_diff, ["--required-review-skip-reason", "diff-only rebind check"]),
    ):
        rebind_out = tmp_path / f"pr-rebind-{method_scope}"
        rb_res = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "write",
                "--dir",
                str(rebind_out),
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
                str(pr_exec_full),
                "--codex-sessions-dir",
                str(pr_sessions),
                "--review-tree",
                str(obs_path),
                "--scope",
                method_scope,
                "--review-base",
                "origin/release",
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
                *skip_args,
                "--passes",
                "1",
                "--accepted",
                "0",
                "--rejected",
                "0",
                "--deferred",
                "0",
            ],
            cwd=pr_repo,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert rb_res.returncode == 0, f"{method_scope}: {rb_res.stderr}"
        [rb_file] = list(rebind_out.glob("*.json"))
        rb_obj = json.loads(rb_file.read_text(encoding="utf-8"))
        assert rb_obj["reviewed_artifact"]["review_delta"] is False
        assert rb_obj["reviewed_artifact"]["plan_record_move"]["paths"] == [
            "docs/flow-runs/issue-2137.lanes-demonstrated.md"
        ]

    # 4. MEDIUM 8: Required-review negative control returns UNKNOWN (exit 2), never BAD (exit 1),
    # when a receipt fails for an unrelated unavailable-base Git history error!
    req_ctrl_dir = ROOT / "controls" / "counter-model-required-review"
    req_runner = req_ctrl_dir / "run-case.py"
    unavail_case_dir = tmp_path / "case-unavailable-base"
    shutil.copytree(req_ctrl_dir / "cases" / "bad-network-unverified", unavail_case_dir)
    cjson = json.loads((unavail_case_dir / "case.json").read_text(encoding="utf-8"))
    cjson["unavailable_base"] = True
    (unavail_case_dir / "case.json").write_text(json.dumps(cjson), encoding="utf-8")
    ctrl_unavail = subprocess.run(
        [sys.executable, str(req_runner), str(unavail_case_dir), str(SCRIPT)],
        cwd=ROOT,
        env=_base_env(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ctrl_unavail.returncode == 2, f"expected UNKNOWN (2), got {ctrl_unavail.returncode}: {ctrl_unavail.stdout}"
    assert "CM_GUARD: UNKNOWN" in ctrl_unavail.stdout

    # 5. LOW 2 & LOW 4: Staged helper AND generated Codex helper enforce both delta refusal and default
    # acceptance under explicit 0022 and 0002 umasks, and Woodpecker preparation + real flow-finish-gate.sh
    # --enrolment-only succeeds against a restricted-refspec origin!
    codex_build = tmp_path / "codex-skills-out"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "codex-skill-sync.py"),
            "--write",
            "--output-root",
            str(codex_build),
            "flow",
        ],
        cwd=ROOT,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    codex_helper = codex_build / "flow-auto" / "scripts" / "counter-model-receipt.py"
    assert codex_helper.is_file()
    staged_helper = Path(fx.env["HOME"]) / ".claude" / "scripts" / "counter-model-receipt.py"
    if shutil.which("bash") is not None:
        subprocess.run(
            ["bash", str(ROOT / "scripts" / "flow-helpers-install.sh")],
            cwd=ROOT,
            env=fx.env,
            check=True,
            capture_output=True,
        )
    else:
        staged_helper.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SCRIPT, staged_helper)

    for helper_label, helper_path in (("staged", staged_helper), ("codex-skill", codex_helper)):
        for mask_val in (0o022, 0o002):
            prev_mask = os.umask(mask_val)
            try:
                neg_w = subprocess.run(
                    [
                        sys.executable,
                        str(helper_path),
                        "write",
                        "--dir",
                        str(tmp_path / f"mask-neg-{helper_label}-{mask_val:04o}"),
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
                        str(fx.full_exec_log),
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
                assert neg_w.returncode == 1, f"{helper_label} mask {mask_val:04o}: {neg_w.stdout}"
                assert "refuses scope=full on a delta" in neg_w.stderr

                pos_dir = tmp_path / f"mask-pos-{helper_label}-{mask_val:04o}"
                pos_w = subprocess.run(
                    [
                        sys.executable,
                        str(helper_path),
                        "write",
                        "--dir",
                        str(pos_dir),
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
                        str(fx.full_exec_log),
                        "--codex-sessions-dir",
                        str(fx.codex_sessions),
                        "--review-tree",
                        str(fx.obs_full),
                        "--scope",
                        "full",
                        "--review-base",
                        "origin/main",
                        "--network",
                        "blocked",
                        "--local-credentials",
                        "absent",
                        "--required",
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
                assert pos_w.returncode == 0, f"{helper_label} mask {mask_val:04o}: {pos_w.stderr}"
                [pos_file] = list(pos_dir.glob("*.json"))
                val_m = subprocess.run(
                    [sys.executable, str(helper_path), "validate", "--required", "--file", str(pos_file)],
                    cwd=fx.repo,
                    env=fx.env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert val_m.returncode == 0, val_m.stdout + val_m.stderr
            finally:
                os.umask(prev_mask)

    if shutil.which("bash") is not None:
        # Commit a valid receipt on fx.repo, push to a bare origin, create a restricted-refspec detached
        # CI checkout with ONLY origin/pr, execute the extracted Woodpecker preparation block, and run
        # real `flow-finish-gate.sh --enrolment-only --branch issue-2137-delta`!
        pos_src = next((tmp_path / "mask-pos-staged-0022").glob("*.json"))
        fx_rdir = fx.repo / "docs" / "measurements" / "counter-model"
        fx_rdir.mkdir(parents=True, exist_ok=True)
        for old_f in fx_rdir.glob("*.json"):
            old_f.unlink()
        shutil.copy2(pos_src, fx_rdir / pos_src.name)
        _git(fx.repo, fx.env, "add", "docs/measurements/counter-model")
        _git(fx.repo, fx.env, "commit", "-qm", "commit valid receipt")
        pr_head = _git(fx.repo, fx.env, "rev-parse", "HEAD")

        wp_origin = tmp_path / "wp-origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "--initial-branch=main", str(wp_origin)], env=fx.env, check=True)
        _git(fx.repo, fx.env, "push", "-q", str(wp_origin), f"{fx.m0}:refs/heads/main", f"{pr_head}:refs/heads/pr")

        wp_ci = tmp_path / "wp-ci-restricted"
        wp_env = init_disposable_repository(wp_ci, initial_branch="init-tmp", environment=_base_env(tmp_path))
        _git(wp_ci, wp_env, "remote", "add", "origin", wp_origin.resolve().as_uri())
        _git(wp_ci, wp_env, "config", "--replace-all", "remote.origin.fetch", "+refs/heads/pr:refs/remotes/origin/pr")
        subprocess.run(
            ["git", "-c", "protocol.file.allow=always", "-C", str(wp_ci), "fetch", "--quiet", "--depth=1", "origin"],
            env=wp_env,
            check=True,
        )
        _git(wp_ci, wp_env, "checkout", "-q", "--detach", "refs/remotes/origin/pr")
        (wp_ci / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(SCRIPT, wp_ci / "scripts" / "counter-model-receipt.py")
        shutil.copy2(
            SCRIPT.with_name("counter-model-codex-projection.json"),
            wp_ci / "scripts" / "counter-model-codex-projection.json",
        )
        shutil.copytree(ROOT / "lib" / "counter_model", wp_ci / "lib" / "counter_model", dirs_exist_ok=True)

        wp_yml = (ROOT / ".woodpecker.yml").read_text(encoding="utf-8")
        cm_step = wp_yml.split("\n  counter-model-enrolment:\n", 1)[1].split("\n  negative-controls:\n", 1)[0]
        wp_block = cm_step.split("      - |\n", 1)[1].split("      - bash scripts/flow-finish-gate.sh", 1)[0]
        wp_prep_script = "\n".join(line[8:] if line.startswith("        ") else line for line in wp_block.splitlines())

        prep_env = {
            **wp_env,
            "PATH": f"{Path(sys.executable).parent}:{wp_env['PATH']}",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "protocol.file.allow",
            "GIT_CONFIG_VALUE_0": "always",
        }
        prep_res = subprocess.run(
            ["bash", "-e", "-c", "sleep() { :; }\n" + wp_prep_script],
            cwd=wp_ci,
            env=prep_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert prep_res.returncode == 0, prep_res.stdout + prep_res.stderr
        assert _git(wp_ci, wp_env, "symbolic-ref", "refs/remotes/origin/HEAD") == "refs/remotes/origin/main"
        assert _git(wp_ci, wp_env, "rev-parse", "refs/remotes/origin/main") == fx.m0

        gate_env = {
            **wp_env,
            "CM_RECEIPT_HELPER": str(SCRIPT),
            "FLOW_GATE_CPP_DIR": "",
            "CPP_COORDINATION_ADMISSION_FILE": str(tmp_path / "no-adm"),
        }
        gate_res = subprocess.run(
            ["bash", str(FINISH_GATE), "--enrolment-only", "--branch", "issue-2137-delta"],
            cwd=wp_ci,
            env=gate_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert gate_res.returncode == 0, gate_res.stdout + gate_res.stderr
        assert "FLOW_FINISH_GATE_COUNTER_MODEL: receipt:" in gate_res.stdout


@pytest.fixture
def _pass5_two_commit_fx(tmp_path: Path):
    """Shared two-commit fixture for #2228-split Pass-5 regressions."""
    return _setup_two_commit_branch_and_evidence(tmp_path), _load_receipt_module()


def _write_pass5_good_full_receipt(tmp_path: Path, fx) -> dict:
    good_full_dir = tmp_path / "full-right-base"
    good_full = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(good_full_dir),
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
            str(fx.full_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(fx.obs_full),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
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
    assert good_full.returncode == 0, good_full.stderr
    [good_receipt_path] = list(good_full_dir.glob("*.json"))
    return json.loads(good_receipt_path.read_text(encoding="utf-8"))


def test_pass5_delta_rebind_and_observation_identity(
    tmp_path: Path, _pass5_two_commit_fx,
) -> None:
    """Pass-5 HIGH 1 & HIGH 2 (split 1/5 for #2228): delta rebind refusal and observation identity."""
    fx, mod = _pass5_two_commit_fx

    # 1. HIGH 1: Actual delta rollout (fx.delta_exec_log, containing C1..C2 patch + C2 HEAD probe)
    # paired with a full-measured observation bound to fx.delta_exec_log and supplied with
    # --review-base origin/main --scope full MUST refuse!
    obs_delta_before = tmp_path / "obs-delta-full-before.json"
    obs_delta_full = tmp_path / "obs-delta-full-after.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(obs_delta_before)],
        cwd=fx.repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(obs_delta_before),
            "--output",
            str(obs_delta_full),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(fx.delta_exec_log),
        ],
        cwd=fx.repo,
        env=fx.env,
        check=True,
        capture_output=True,
    )
    rebound_dir = tmp_path / "rebound-delta-as-full"
    rebound = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(rebound_dir),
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
            str(fx.delta_exec_log),
            "--codex-sessions-dir",
            str(fx.codex_sessions),
            "--review-tree",
            str(obs_delta_full),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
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
    assert rebound.returncode == 1, rebound.stdout + rebound.stderr
    assert "delta" in rebound.stderr.lower() or "differs" in rebound.stderr.lower(), rebound.stderr
    assert not rebound_dir.exists() or not list(rebound_dir.glob("*.json"))

    # Also verify codex-review-run.sh review_tree_after caps measurements.scope to unverified when REVIEW_DELTA is set!
    if shutil.which("bash") is not None:
        obs_after_delta = subprocess.check_output(
            [
                "bash",
                "-c",
                f'source {str(ROOT / "scripts/codex-review-run.sh")!r}\n'
                f'CM_RECEIPT={str(SCRIPT)!r}\n'
                f'CM_PYTHON={sys.executable!r}\n'
                f'DIFF_FILE={str(tmp_path / "d.patch")!r}; : > "$DIFF_FILE"\n'
                f'FINDINGS={str(tmp_path / "f.md")!r}; : > "$FINDINGS"\n'
                f'STREAM={str(fx.delta_exec_log)!r}\n'
                'REVIEW_SCOPE="full"\n'
                'REVIEW_NETWORK="blocked"\n'
                f'REVIEW_DELTA={fx.c1!r}\n'
                "review_tree_before\n"
                "review_tree_after\n"
                'printf "%s\\n" "$REVIEW_TREE_JSON"\n',
            ],
            cwd=fx.repo,
            env=fx.env,
            text=True,
        ).strip()
        parsed_obs = json.loads(obs_after_delta)
        assert parsed_obs["measurements"]["scope"] == "unverified", parsed_obs

    # Approved positive case: genuinely full review (fx.full_exec_log) initially refused on --review-base C1,
    # then accepted on --review-base origin/main!
    wrong_base_dir = tmp_path / "full-wrong-base"
    wrong_base = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(wrong_base_dir),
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
            str(fx.full_exec_log),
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
    assert wrong_base.returncode == 1
    assert "refuses scope=full on a delta" in wrong_base.stderr

    good_receipt = _write_pass5_good_full_receipt(tmp_path, fx)

    # 2. HIGH 2: Observation identity — before/after observations from C1 or with C1's tree on a C2 receipt MUST fail!
    c1_tree = _git(fx.repo, fx.env, "rev-parse", f"{fx.c1}^{{tree}}")
    c2_tree = _git(fx.repo, fx.env, "rev-parse", f"{fx.c2}^{{tree}}")
    assert c1_tree != c2_tree

    wrong_obs_head = json.loads(json.dumps(good_receipt))
    for side in ("before", "after"):
        wrong_obs_head["reviewed_artifact"]["tree_observation"][side]["head"] = fx.c1
        wrong_obs_head["reviewed_artifact"]["tree_observation"][side]["tree"] = c1_tree
    assert mod.validate(wrong_obs_head, required=True, repo_root=fx.repo), "accepted observation from C1 on C2 receipt"
    assert mod.required_review_problems(wrong_obs_head, repo_root=fx.repo)

    wrong_obs_tree = json.loads(json.dumps(good_receipt))
    for side in ("before", "after"):
        wrong_obs_tree["reviewed_artifact"]["tree_observation"][side]["tree"] = c1_tree
    assert mod.validate(wrong_obs_tree, required=True, repo_root=fx.repo), "accepted mismatched tree on C2 receipt"
    assert mod.required_review_problems(wrong_obs_tree, repo_root=fx.repo)


def test_pass5_prepare_default_ref_and_woodpecker_expansion(
    tmp_path: Path, _pass5_two_commit_fx,
) -> None:
    """Pass-5 HIGH 3 & LOW 1 (split 2/5 for #2228): prepare-default-ref CLI handoff and Woodpecker expansion."""
    import re

    fx, _mod = _pass5_two_commit_fx

    # 3. HIGH 3 & LOW 1: Real prepare-default-ref CLI handoff + Woodpecker `${var}` pre-expansion on non-main `release`!
    rel_origin = tmp_path / "rel-origin.git"
    subprocess.run(["git", "init", "--bare", "-q", "--initial-branch=release", str(rel_origin)], env=fx.env, check=True)
    _git(fx.repo, fx.env, "remote", "add", "origin", rel_origin.resolve().as_uri())
    _git(fx.repo, fx.env, "push", "-q", "origin", f"{fx.m0}:refs/heads/release", f"{fx.c1}:refs/heads/main")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/main")
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/release")
    # Pre-seed stale cached authority; failed prepare-default-ref without --fetch (missing tracking ref) must clear it!
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/main")
    _git(fx.repo, fx.env, "config", "--local", "counterModel.verifiedDefaultOid", fx.c1)
    file_allow_env = {
        **fx.env,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.file.allow",
        "GIT_CONFIG_VALUE_0": "always",
    }
    prep_no_fetch = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "prepare-default-ref",
        ],
        cwd=fx.repo,
        env=file_allow_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prep_no_fetch.returncode == 1
    assert (
        subprocess.run(
            ["git", "-C", str(fx.repo), "config", "--local", "--get", "counterModel.verifiedDefaultRef"],
            env=fx.env,
            capture_output=True,
            check=False,
        ).returncode
        != 0
    ), "failed prepare-default-ref retained stale counterModel.verifiedDefaultRef"
    assert (
        subprocess.run(
            ["git", "-C", str(fx.repo), "config", "--local", "--get", "counterModel.verifiedDefaultOid"],
            env=fx.env,
            capture_output=True,
            check=False,
        ).returncode
        != 0
    ), "failed prepare-default-ref retained stale counterModel.verifiedDefaultOid"

    # Now run real `prepare-default-ref --fetch`, parse its marker, and feed it into `review-tree`!
    prep_fetch = subprocess.run(
        [sys.executable, str(SCRIPT), "prepare-default-ref", "--fetch"],
        cwd=fx.repo,
        env=file_allow_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prep_fetch.returncode == 0, prep_fetch.stderr
    assert prep_fetch.stdout.strip() == f"COUNTER_MODEL_DEFAULT_REF: refs/remotes/origin/release {fx.m0}"
    assert (
        _git(fx.repo, fx.env, "config", "--local", "--get", "counterModel.verifiedDefaultRef")
        == "refs/remotes/origin/release"
    )
    assert _git(fx.repo, fx.env, "config", "--local", "--get", "counterModel.verifiedDefaultOid") == fx.m0
    if shutil.which("bash") is not None:
        # Pass-6 MEDIUM 7: Source the real codex-review-run.sh helper in the non-main `release` origin fixture,
        # execute review_collect_diff -> review_tree_before -> review_tree_after (both full and --since delta),
        # and verify REVIEW_VERIFIED_DEFAULT_REF + REVIEW_TREE_JSON default_ref & effective scope!
        handoff_after = tmp_path / "handoff-after.json"
        shell_handoff = subprocess.run(
            [
                "bash",
                "-e",
                "-c",
                f"""
                source {str(ROOT / "scripts" / "codex-review-run.sh")!r}
                CM_PYTHON={sys.executable!r}
                CM_RECEIPT={str(SCRIPT)!r}
                STREAM={str(fx.full_exec_log)!r}
                REVIEW_SCOPE=full
                REVIEW_NETWORK=blocked
                REVIEW_DELTA=""
                REVIEW_SINCE=""
                review_collect_diff
                [ "$REVIEW_VERIFIED_DEFAULT_REF" = "refs/remotes/origin/release" ] || exit 41
                review_tree_before
                review_tree_after
                printf '%s\\n' "$REVIEW_TREE_JSON" > {str(handoff_after)!r}
                rm -f "${{DIFF_FILE:-}}"

                # Exercise --since delta pass through review_collect_diff -> review_tree_before -> review_tree_after
                REVIEW_SINCE={fx.c1!r}
                REVIEW_SCOPE=full
                REVIEW_NETWORK=blocked
                STREAM={str(fx.delta_exec_log)!r}
                review_collect_diff
                [ "$REVIEW_DELTA" = {fx.c1!r} ] || exit 42
                review_tree_before
                review_tree_after
                printf '%s\\n' "$REVIEW_TREE_JSON" > {str(tmp_path / "handoff-delta-after.json")!r}
                rm -f "${{DIFF_FILE:-}}"
                """,
            ],
            cwd=fx.repo,
            env=file_allow_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert shell_handoff.returncode == 0, shell_handoff.stdout + shell_handoff.stderr
        parsed_full_obs = json.loads(handoff_after.read_text(encoding="utf-8"))
        assert parsed_full_obs["default_ref"] == "refs/remotes/origin/release"
        assert parsed_full_obs["measurements"]["scope"] == "full"
        assert "review_delta" not in parsed_full_obs
        parsed_delta_obs = json.loads((tmp_path / "handoff-delta-after.json").read_text(encoding="utf-8"))
        assert parsed_delta_obs["default_ref"] == "refs/remotes/origin/release"
        assert parsed_delta_obs["measurements"]["scope"] == "unverified"
        assert parsed_delta_obs["review_delta"] is True
        assert parsed_delta_obs["measurements"]["review_delta"] is True
    else:
        marker_ref = prep_fetch.stdout.strip().removeprefix("COUNTER_MODEL_DEFAULT_REF: ").split()[0]
        handoff_before = tmp_path / "handoff-before.json"
        handoff_after = tmp_path / "handoff-after.json"
        subprocess.run(
            [sys.executable, str(SCRIPT), "review-tree", "--default-ref", marker_ref, "--output", str(handoff_before)],
            cwd=fx.repo,
            env=fx.env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "review-tree",
                "--before",
                str(handoff_before),
                "--default-ref",
                marker_ref,
                "--scope",
                "full",
                "--network",
                "blocked",
                "--exec-log",
                str(fx.full_exec_log),
                "--output",
                str(handoff_after),
            ],
            cwd=fx.repo,
            env=fx.env,
            check=True,
            capture_output=True,
        )
        assert json.loads(handoff_after.read_text(encoding="utf-8"))["default_ref"] == "refs/remotes/origin/release"

    if shutil.which("bash") is not None:
        # Commit valid receipt on fx.repo (configured against release), push to rel_origin, and simulate Woodpecker
        # provider `${var}` pre-expansion before executing the extracted `.woodpecker.yml` snippet!
        rdir = fx.repo / "docs" / "measurements" / "counter-model"
        rdir.mkdir(parents=True, exist_ok=True)
        rel_out = tmp_path / "rel-receipt-dir"
        subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "write",
                "--dir",
                str(rel_out),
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
                str(fx.full_exec_log),
                "--codex-sessions-dir",
                str(fx.codex_sessions),
                "--review-tree",
                str(handoff_after),
                "--scope",
                "full",
                "--review-base",
                "origin/release",
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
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
            check=True,
            capture_output=True,
        )
        [rel_rec] = list(rel_out.glob("*.json"))
        shutil.copy2(rel_rec, rdir / rel_rec.name)
        _git(fx.repo, fx.env, "add", "docs/measurements/counter-model")
        _git(fx.repo, fx.env, "commit", "-qm", "commit release receipt")
        pr_tip = _git(fx.repo, fx.env, "rev-parse", "HEAD")
        _git(fx.repo, fx.env, "push", "-q", "origin", f"{pr_tip}:refs/heads/pr")

        wp_det = tmp_path / "wp-provider-expanded"
        wp_det_env = init_disposable_repository(wp_det, initial_branch="init-tmp", environment=_base_env(tmp_path))
        _git(wp_det, wp_det_env, "remote", "add", "origin", rel_origin.resolve().as_uri())
        _git(
            wp_det,
            wp_det_env,
            "config",
            "--replace-all",
            "remote.origin.fetch",
            "+refs/heads/pr:refs/remotes/origin/pr",
        )
        subprocess.run(
            ["git", "-c", "protocol.file.allow=always", "-C", str(wp_det), "fetch", "--quiet", "--depth=1", "origin"],
            env=wp_det_env,
            check=True,
        )
        _git(wp_det, wp_det_env, "checkout", "-q", "--detach", "refs/remotes/origin/pr")
        # Copy the worktree's counter-model-receipt.py into wp_det so `python3 scripts/...` executes it.
        (wp_det / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(SCRIPT, wp_det / "scripts" / "counter-model-receipt.py")
        shutil.copy2(
            SCRIPT.with_name("counter-model-codex-projection.json"),
            wp_det / "scripts" / "counter-model-codex-projection.json",
        )
        shutil.copytree(ROOT / "lib" / "counter_model", wp_det / "lib" / "counter_model", dirs_exist_ok=True)

        wp_yml = (ROOT / ".woodpecker.yml").read_text(encoding="utf-8")
        cm_step = wp_yml.split("\n  counter-model-enrolment:\n", 1)[1].split("\n  negative-controls:\n", 1)[0]
        wp_block = cm_step.split("      - |\n", 1)[1].split("      - bash scripts/flow-finish-gate.sh", 1)[0]
        raw_wp_script = "\n".join(line[8:] if line.startswith("        ") else line for line in wp_block.splitlines())
        # Simulate Woodpecker YAML substitution: `$${...}` -> `${...}`, while unescaped `${...}` -> ""!
        provider_expanded = re.sub(r"(?<!\$)\$\{[^}]+\}", "", raw_wp_script).replace("$${", "${")
        wp_run = subprocess.run(
            ["bash", "-e", "-c", "sleep() { :; }\n" + provider_expanded],
            cwd=wp_det,
            env={
                **wp_det_env,
                "PATH": f"{Path(sys.executable).parent}:{wp_det_env['PATH']}",
                "CI_COMMIT_SOURCE_BRANCH": "issue-2137-delta",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "protocol.file.allow",
                "GIT_CONFIG_VALUE_0": "always",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert wp_run.returncode == 0, wp_run.stdout + wp_run.stderr
        assert _git(wp_det, wp_det_env, "symbolic-ref", "refs/remotes/origin/HEAD") == "refs/remotes/origin/release"
        assert (
            _git(wp_det, wp_det_env, "config", "--local", "--get", "counterModel.verifiedDefaultRef")
            == "refs/remotes/origin/release"
        )
        assert _git(wp_det, wp_det_env, "config", "--local", "--get", "counterModel.verifiedDefaultOid") == fx.m0


def test_pass5_controls_staged_git_path_and_missing_git(tmp_path: Path) -> None:
    """Pass-5 HIGH 4 & Pass-6 MEDIUM 4 (split 3/5 for #2228): staged-only Git PATH witness and missing-git exit 3."""
    # 4. HIGH 4 & Pass-6 MEDIUM 4: Logging Git wrapper in staged-only PATH proves child Git execution
    # actually routed through the staged directory (not a dropped-PATH fallback to /usr/bin/git);
    # removing the wrapper exits 3!
    real_git = shutil.which("git")
    assert real_git is not None
    staged_only_bin = tmp_path / "staged-ci-bin"
    staged_only_bin.mkdir()
    staged_git = staged_only_bin / "git"
    git_witness_log = tmp_path / "staged-git-invocations.log"
    staged_git.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        f"with open({str(git_witness_log)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"os.execv({str(real_git)!r}, [{str(real_git)!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    staged_git.chmod(0o755)
    req_ctrl_runner = ROOT / "controls" / "counter-model-required-review" / "run-case.py"
    req_good_case = ROOT / "controls" / "counter-model-required-review" / "cases" / "good-full-posture"
    delta_good_case = CONTROL_DIR / "cases" / "good-default-base-full-scope"
    only_staged_env = isolated_git_environment({
        "PATH": str(staged_only_bin),
        "HOME": str(tmp_path / "staged-home"),
        "TMPDIR": str(tmp_path / "tmp"),
    })
    assert shutil.which("git", path=only_staged_env["PATH"]) == str(staged_git), "fixture must resolve staged git"
    (tmp_path / "staged-home").mkdir(exist_ok=True)
    for runner, gcase in ((req_ctrl_runner, req_good_case), (CONTROL_RUNNER, delta_good_case)):
        git_witness_log.unlink(missing_ok=True)
        ok_staged = subprocess.run(
            [sys.executable, str(runner), str(gcase), str(SCRIPT)],
            cwd=ROOT,
            env=only_staged_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ok_staged.returncode == 0, f"{runner} failed on staged-only git:\n{ok_staged.stdout}\n{ok_staged.stderr}"
        logged = git_witness_log.read_text(encoding="utf-8").splitlines() if git_witness_log.is_file() else []
        assert any("init" in line for line in logged), f"staged git never saw setup init for {runner}: {logged}"
        # `protocol.allow=never` is passed exclusively by SCRIPT's offline validation/enrolment path, never by setup!
        assert any("protocol.allow=never" in line for line in logged), (
            f"staged git never saw receipt-helper offline ops for {runner}: {logged}"
        )

    # Negative helper-PATH check: a gate wrapper that drops PATH before invoking SCRIPT cannot reach staged_git's
    # `protocol.allow=never` offline verification calls!
    drop_path_gate = tmp_path / "drop-path-gate.py"
    drop_path_gate.write_text(
        "import os, subprocess, sys\n"
        "env = dict(os.environ)\n"
        "env['PATH'] = '/nonexistent-helper-bin'\n"
        f"raise SystemExit(subprocess.call([sys.executable, {str(SCRIPT)!r}, *sys.argv[1:]], env=env))\n",
        encoding="utf-8",
    )
    git_witness_log.unlink(missing_ok=True)
    dropped_res = subprocess.run(
        [sys.executable, str(req_ctrl_runner), str(req_good_case), str(drop_path_gate)],
        cwd=ROOT,
        env=only_staged_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dropped_res.returncode != 0
    dropped_logged = git_witness_log.read_text(encoding="utf-8").splitlines() if git_witness_log.is_file() else []
    assert not any("protocol.allow=never" in line for line in dropped_logged)

    staged_git.unlink()
    assert shutil.which("git", path=only_staged_env["PATH"]) is None, "fixture must lack git"
    for runner, gcase in ((req_ctrl_runner, req_good_case), (CONTROL_RUNNER, delta_good_case)):
        no_git_res = subprocess.run(
            [sys.executable, str(runner), str(gcase), str(SCRIPT)],
            cwd=ROOT,
            env=only_staged_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert no_git_res.returncode == 3, (
            f"{runner} did not return 3 without git:\n{no_git_res.stdout}\n{no_git_res.stderr}"
        )


def test_pass5_default_authority_and_canonical_diff_parity(
    tmp_path: Path, _pass5_two_commit_fx,
) -> None:
    """Pass-5 MEDIUM 1..4 (split 4/5 for #2228): archival/live default authority and canonical diff parity."""
    import hashlib

    from lib import claude_run
    from tests.counter_model_fixtures import _canonical_patch_sha256

    fx, mod = _pass5_two_commit_fx
    good_receipt = _write_pass5_good_full_receipt(tmp_path, fx)

    # 5. MEDIUM 1 & MEDIUM 3:
    # - MEDIUM 3: Ordinary full clone (network URL, NO counterModel.verifiedDefault*, origin/HEAD -> origin/main=M1,
    #   AND an older unrelated tracking branch origin/archive-old=M0) MUST succeed!
    full_clone = tmp_path / "ordinary-full-clone"
    fc_env = init_disposable_repository(full_clone, initial_branch="main", environment=_base_env(tmp_path))
    (full_clone / "alpha.py").write_text("\n".join(f"line_{i} = {i}" for i in range(20)) + "\n", encoding="utf-8")
    (full_clone / "zeta.py").write_text("Z = 0\n", encoding="utf-8")
    _git(full_clone, fc_env, "add", "alpha.py", "zeta.py")
    _git(full_clone, fc_env, "commit", "-qm", "M0")
    fc_m0 = _git(full_clone, fc_env, "rev-parse", "HEAD")
    (full_clone / "zeta.py").write_text("Z = 1\n", encoding="utf-8")
    _git(full_clone, fc_env, "commit", "-qam", "M1 on main")
    fc_m1 = _git(full_clone, fc_env, "rev-parse", "HEAD")
    _git(full_clone, fc_env, "remote", "add", "origin", "https://github.example.invalid/owner/repo.git")
    _git(full_clone, fc_env, "update-ref", "refs/remotes/origin/main", fc_m1)
    _git(full_clone, fc_env, "update-ref", "refs/remotes/origin/archive-AA-1560", fc_m0)
    _git(full_clone, fc_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    _git(full_clone, fc_env, "checkout", "-qb", "feat-full-clone")
    lines = [f"line_{i} = {i}" for i in range(20)]
    lines[1] = "line_1 = 101"
    lines[18] = "line_18 = 118"
    (full_clone / "alpha.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (full_clone / "zeta.py").write_text("Z = 2\n", encoding="utf-8")
    _git(full_clone, fc_env, "commit", "-qam", "feature edits")
    fc_head = _git(full_clone, fc_env, "rev-parse", "HEAD")

    def_ref, def_mb = mod._resolve_authoritative_default_merge_base(fc_head, cwd=full_clone, offline=True)
    assert def_ref == "refs/remotes/origin/main" and def_mb == fc_m1

    # - MEDIUM 1: Stale origin/HEAD pointing at a non-default feature branch alongside origin/main MUST refuse
    #   both live verification AND archival validation!
    _git(full_clone, fc_env, "update-ref", "refs/remotes/origin/feature-stale", fc_head)
    _git(full_clone, fc_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature-stale")
    with pytest.raises(mod.EvidenceUnknown):
        mod._resolve_authoritative_default_merge_base(fc_head, cwd=full_clone, offline=True)
    stale_arch_dir = full_clone / "docs" / "measurements" / "counter-model"
    stale_arch_dir.mkdir(parents=True)
    stale_arch_rec = json.loads(json.dumps(good_receipt))
    stale_arch_rec["reviewed_artifact"].pop("review_delta", None)
    stale_arch_file = stale_arch_dir / "2026-12-01T000000Z-stale-feature.json"
    stale_arch_file.write_text(json.dumps(stale_arch_rec, indent=2) + "\n", encoding="utf-8")
    _git(full_clone, fc_env, "add", "docs/measurements/counter-model")
    _git(full_clone, fc_env, "commit", "-qm", "plant feature-branch receipt")
    _git(
        full_clone,
        fc_env,
        "update-ref",
        "refs/remotes/origin/feature-stale",
        _git(full_clone, fc_env, "rev-parse", "HEAD"),
    )
    stale_arch_val = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(stale_arch_file)],
        cwd=full_clone,
        env=fc_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert stale_arch_val.returncode == 1, stale_arch_val.stdout
    _git(full_clone, fc_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    # 6. MEDIUM 4: Canonical diff `--full-index` byte parity across core.abbrev=12 vs core.abbrev=40!
    order_file = tmp_path / "reverse-order.txt"
    order_file.write_text("zeta.py\nalpha.py\n", encoding="utf-8")
    _git(full_clone, fc_env, "config", "--local", "core.abbrev", "12")
    _git(full_clone, fc_env, "config", "--local", "diff.orderFile", str(order_file))
    _git(full_clone, fc_env, "config", "--local", "diff.interHunkContext", "100")
    _git(full_clone, fc_env, "config", "--local", "diff.context", "5")
    patch_12 = mod._canonical_git_diff(fc_m1, fc_head, cwd=full_clone)
    _, extra_12 = claude_run.build_prompt(
        claude_run.Plan(
            command="code-review",
            root=full_clone,
            prompt_text="check canonical diff",
            base=fc_m1,
            model=None,
            network=False,
            layers=claude_run.ALL_LAYERS,
            timeout=60,
        ),
        fc_head,
    )
    sha_fixture_12 = _canonical_patch_sha256(full_clone, fc_m1, fc_head)
    _git(full_clone, fc_env, "config", "--local", "core.abbrev", "40")
    patch_40 = mod._canonical_git_diff(fc_m1, fc_head, cwd=full_clone)
    assert patch_12 == patch_40, "core.abbrev=12 changed _canonical_git_diff bytes"
    assert extra_12[".claude-run-input/patch.diff"] == patch_40, "claude_run.build_prompt diverged under core.abbrev=12"
    assert sha_fixture_12 == hashlib.sha256(patch_40).hexdigest()


def test_pass5_registered_control_strict_verify_provenance(tmp_path: Path) -> None:
    """Pass-5 LOW 2 & Pass-6 HIGH 8 (split 5/5 for #2228): strict --verify-provenance positive & negative control."""
    # 7. Pass-6 HIGH 8: Exercise registered control through `check-negative-controls.py --strict --verify-provenance`
    # against an owned complete Git history (independent of whether CI's `validate` step checkout is shallow),
    # asserting exact provenance verdict and `compared=1 uncompared=0`, PLUS a negative unavailable-anchor case
    # proving zero historical comparisons (`compared=0 uncompared=1`) is rejected!
    prov_repo = tmp_path / "owned-prov-repo"
    prov_env = init_disposable_repository(prov_repo, initial_branch="main", environment=_base_env(tmp_path))
    for rel_dir in ("scripts", "lib", "controls"):
        (prov_repo / rel_dir).mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "controls" / "census.md", prov_repo / "controls" / "census.md")
    shutil.copy2(ROOT / "Makefile", prov_repo / "Makefile")
    shutil.copy2(ROOT / "scripts" / "check-negative-controls.py", prov_repo / "scripts" / "check-negative-controls.py")
    shutil.copy2(ROOT / "scripts" / "instrument-census-check.py", prov_repo / "scripts" / "instrument-census-check.py")
    shutil.copy2(
        SCRIPT.with_name("counter-model-codex-projection.json"),
        prov_repo / "scripts" / "counter-model-codex-projection.json",
    )
    shutil.copytree(ROOT / "lib", prov_repo / "lib", dirs_exist_ok=True)
    # Commit 1 on main: historical pre-#2137 script bytes so the historical anchor SHA is authentically on main!
    shutil.copy2(CONTROL_ANCHOR, prov_repo / "scripts" / "counter-model-receipt.py")
    _git(prov_repo, prov_env, "add", ".")
    _git(prov_repo, prov_env, "commit", "-qm", "historical pre-2137 baseline on main")
    owned_anchor_sha = _git(prov_repo, prov_env, "rev-parse", "HEAD")
    _git(prov_repo, prov_env, "update-ref", "refs/remotes/origin/main", owned_anchor_sha)

    # Branch off main with the current #2137 gate and control pointing at owned_anchor_sha.
    _git(prov_repo, prov_env, "checkout", "-qb", "issue-2137-prov")
    shutil.copy2(SCRIPT, prov_repo / "scripts" / "counter-model-receipt.py")
    owned_ctrl_dir = prov_repo / "controls" / "counter-model-delta-base"
    shutil.copytree(CONTROL_DIR, owned_ctrl_dir)
    ctrl_meta = json.loads((owned_ctrl_dir / "control.json").read_text(encoding="utf-8"))
    ctrl_meta["anchors"][0]["sha"] = owned_anchor_sha
    (owned_ctrl_dir / "control.json").write_text(json.dumps(ctrl_meta, indent=2) + "\n", encoding="utf-8")
    # Leave non-target markers unregistered in the minimal census test repo by testing `--control` directly;
    # keep scripts/counter-model-receipt.py's other NEGATIVE-CONTROL markers satisfied or strip unrelated markers
    # only if check-negative-controls requires single-control scope. (`--control` checks only the selected control!)
    _git(prov_repo, prov_env, "add", ".")
    _git(prov_repo, prov_env, "commit", "-qm", "register delta-base control")

    prov_check = subprocess.run(
        [
            sys.executable,
            str(prov_repo / "scripts" / "check-negative-controls.py"),
            "--strict",
            "--verify-provenance",
            "--control",
            "controls/counter-model-delta-base",
        ],
        cwd=prov_repo,
        env=prov_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prov_check.returncode == 0, prov_check.stdout + prov_check.stderr
    assert "NEGATIVE_CONTROL_VERDICT: PASS" in prov_check.stdout
    assert "NEGATIVE_CONTROL_PROVENANCE: ok" in prov_check.stdout
    assert "NEGATIVE_CONTROL_PROVENANCE_HISTORICAL: compared=1 uncompared=0" in prov_check.stdout

    # Negative provenance control: unavailable historical anchor commit (`compared=0 uncompared=1`) fails `--strict`!
    ctrl_meta["anchors"][0]["sha"] = "f" * 40
    (owned_ctrl_dir / "control.json").write_text(json.dumps(ctrl_meta, indent=2) + "\n", encoding="utf-8")
    _git(prov_repo, prov_env, "add", "controls/counter-model-delta-base/control.json")
    _git(prov_repo, prov_env, "commit", "-qm", "mutate anchor to unavailable sha")
    prov_bad = subprocess.run(
        [
            sys.executable,
            str(prov_repo / "scripts" / "check-negative-controls.py"),
            "--strict",
            "--verify-provenance",
            "--control",
            "controls/counter-model-delta-base",
        ],
        cwd=prov_repo,
        env=prov_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prov_bad.returncode != 0, f"strict provenance accepted uncompared anchor:\n{prov_bad.stdout}"
    assert "compared=0 uncompared=1" in prov_bad.stdout
    assert "NEGATIVE_CONTROL_PROVENANCE: ok" not in prov_bad.stdout


def test_pass6_delta_phrase_in_source_filtered_ci_legacy_diff_failed_prep_and_qualify_noop(
    tmp_path: Path,
) -> None:
    """Pass-6 HIGH 1, HIGH 2, HIGH 3, HIGH 5, MEDIUM 1, MEDIUM 2, MEDIUM 3, MEDIUM 6:
    1. Full-scope review whose reviewed patch contains the literal delta instruction phrase succeeds,
       while a delta-flagged review-tree observation is refused for scope=full.
    2. Gateway, rollout-facts, and enrolment-selection controls pass with PYTHONPATH unset, and gateway
       returns UNKNOWN (exit 2), never BAD, on unrelated git-history unavailability.
    3. Woodpecker preparation (`git fetch --unshallow` + `prepare-default-ref --fetch`) materializes
       required diff trees/blobs in a `--depth=1 --filter=tree:0` restricted-refspec PR checkout so
       offline `flow-finish-gate.sh --enrolment-only` passes without lazy network access.
    4. Failed `prepare-default-ref` records `counterModel.defaultAuthorityFailed=true`, preventing
       writer fallback to a stale conventional `origin/HEAD -> origin/main` while preserving `--since`'s
       stale-tip diagnostic.
    5. Genuine pre-#2137 live receipt emitted by the committed historical writer (`CONTROL_ANCHOR`,
       with abbreviated diff index headers and no `review_delta`) passes required validation & enrolment
       when based on `origin/main`, and fails when based on a delta commit `C1`.
    6. `codex-review-run.sh --qualify-only` performs zero origin queries and leaves refs & `.git/config`
       untouched in non-CPP consumer repositories.
    """
    # 1. HIGH 1: Patch containing literal delta prompt phrase succeeds on full review!
    phrase_repo = tmp_path / "phrase-repo"
    p_env = init_disposable_repository(phrase_repo, initial_branch="main", environment=_base_env(tmp_path))
    (phrase_repo / "notes.py").write_text("HEADER = 'initial'\n", encoding="utf-8")
    _git(phrase_repo, p_env, "add", "notes.py")
    _git(phrase_repo, p_env, "commit", "-qm", "M0")
    p_m0 = _git(phrase_repo, p_env, "rev-parse", "HEAD")
    _git(phrase_repo, p_env, "update-ref", "refs/remotes/origin/main", p_m0)
    _git(phrase_repo, p_env, "checkout", "-qb", "issue-2137-phrase")
    (phrase_repo / "notes.py").write_text(
        'PROMPT_NOTE = "The diff on stdin holds only the fix commits since abcdef0."\n',
        encoding="utf-8",
    )
    _git(phrase_repo, p_env, "commit", "-qam", "add literal delta phrase to source")
    p_c1 = _git(phrase_repo, p_env, "rev-parse", "HEAD")

    p_brain = tmp_path / "phrase-brain"
    p_conv = "21376666-7777-4888-8999-aaaaaaaa2137"
    p_logs = p_brain / p_conv / ".system_generated" / "logs"
    p_logs.mkdir(parents=True)
    (p_logs / "transcript_full.jsonl").write_text(
        json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "model": "gemini-4-carbon-high"})
        + "\n",
        encoding="utf-8",
    )
    p_sessions = tmp_path / "phrase-sessions" / "2026" / "12" / "19"
    p_sessions.mkdir(parents=True)
    p_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", p_c1],
        cwd=phrase_repo,
        env=p_env,
        text=True,
    )
    assert "The diff on stdin holds only the fix commits since " in p_patch
    p_exec = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=p_sessions,
        thread_id="rev-phrase-full",
        patch=p_patch,
        head_sha=p_c1,
        label="phrase-full",
    )
    p_before = tmp_path / "phrase-before.json"
    p_obs = tmp_path / "phrase-obs.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(p_before)],
        cwd=phrase_repo,
        env=p_env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(p_before),
            "--output",
            str(p_obs),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(p_exec),
        ],
        cwd=phrase_repo,
        env=p_env,
        check=True,
        capture_output=True,
    )
    p_out = tmp_path / "phrase-out"
    p_write = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(p_out),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-phrase",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            p_conv,
            "--agy-brain-dir",
            str(p_brain),
            "--reviewer-exec-log",
            str(p_exec),
            "--codex-sessions-dir",
            str(p_sessions),
            "--review-tree",
            str(p_obs),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--passes",
            "1",
        ],
        cwd=phrase_repo,
        env=p_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_write.returncode == 0, p_write.stdout + p_write.stderr
    [p_rec_file] = list(p_out.glob("*.json"))

    # Conversely, a delta-flagged review-tree observation (`--review-delta`) refuses `--scope full`!
    p_delta_before = tmp_path / "phrase-delta-before.json"
    p_delta_obs = tmp_path / "phrase-delta-obs.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--review-delta", "--output", str(p_delta_before)],
        cwd=phrase_repo,
        env=p_env,
        check=True,
        capture_output=True,
    )
    bad_tree_full = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(p_delta_before),
            "--output",
            str(p_delta_obs),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(p_exec),
        ],
        cwd=phrase_repo,
        env=p_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_tree_full.returncode == 1 and "delta (--since) review observation" in bad_tree_full.stderr
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(p_delta_before),
            "--output",
            str(p_delta_obs),
            "--scope",
            "unverified",
            "--network",
            "blocked",
            "--exec-log",
            str(p_exec),
        ],
        cwd=phrase_repo,
        env=p_env,
        check=True,
        capture_output=True,
    )
    bad_write_delta_obs = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(tmp_path / "phrase-delta-out"),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-phrase",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            p_conv,
            "--agy-brain-dir",
            str(p_brain),
            "--reviewer-exec-log",
            str(p_exec),
            "--codex-sessions-dir",
            str(p_sessions),
            "--review-tree",
            str(p_delta_obs),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--passes",
            "1",
        ],
        cwd=phrase_repo,
        env=p_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_write_delta_obs.returncode == 1
    assert "delta (--since) review observation" in bad_write_delta_obs.stderr

    # 2. HIGH 2 & HIGH 3: Gateway, facts, and enrolment-selection controls pass with PYTHONPATH unset!
    no_py_env = {k: v for k, v in _base_env(tmp_path).items() if k != "PYTHONPATH"}
    gw_runner = ROOT / "controls" / "counter-model-gateway" / "run-case.py"
    gw_good = subprocess.run(
        [
            sys.executable,
            str(gw_runner),
            str(ROOT / "controls" / "counter-model-gateway" / "cases" / "good"),
            str(SCRIPT),
        ],
        cwd=tmp_path,
        env=no_py_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert gw_good.returncode == 0 and "COPILOT_RECEIPT_CONTROL: GOOD" in gw_good.stdout, (
        gw_good.stdout + gw_good.stderr
    )
    gw_bad = subprocess.run(
        [
            sys.executable,
            str(gw_runner),
            str(ROOT / "controls" / "counter-model-gateway" / "cases" / "snapshot-mismatch"),
            str(SCRIPT),
        ],
        cwd=tmp_path,
        env=no_py_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert gw_bad.returncode == 1 and "COPILOT_RECEIPT_CONTROL: BAD" in gw_bad.stdout, gw_bad.stdout + gw_bad.stderr
    # Also verify gateway control returns UNKNOWN (exit 2), NEVER BAD, if a mutation causes an unrelated history error!
    gw_hist_root = tmp_path / "gw-hist-check"
    shutil.copytree(ROOT / "controls" / "counter-model-gateway", gw_hist_root / "controls" / "counter-model-gateway")
    (gw_hist_root / "tests" / "fixtures" / "copilot").mkdir(parents=True)
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "copilot" / "receipt.fixture",
        gw_hist_root / "tests" / "fixtures" / "copilot" / "receipt.fixture",
    )
    (gw_hist_root / "tests" / "fixtures" / "copilot" / "receipt-bad-cases.fixture").write_text(
        json.dumps({"history-missing": {"path": ["reviewed_artifact", "base_sha"], "value": "9" * 40}}),
        encoding="utf-8",
    )
    gw_hist_case = gw_hist_root / "controls" / "counter-model-gateway" / "cases" / "history-missing"
    gw_hist_case.mkdir(parents=True)
    (gw_hist_case / "case.fixture").write_text(json.dumps({"case": "history-missing"}), encoding="utf-8")
    shutil.copytree(ROOT / "lib", gw_hist_root / "lib", dirs_exist_ok=True)
    shutil.copy2(ROOT / "tests" / "counter_model_fixtures.py", gw_hist_root / "tests" / "counter_model_fixtures.py")
    gw_unk = subprocess.run(
        [
            sys.executable,
            str(gw_hist_root / "controls" / "counter-model-gateway" / "run-case.py"),
            str(gw_hist_case),
            str(SCRIPT),
        ],
        cwd=tmp_path,
        env=no_py_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert gw_unk.returncode == 2 and "COPILOT_RECEIPT_CONTROL: UNKNOWN" in gw_unk.stdout, gw_unk.stdout + gw_unk.stderr

    facts_runner = ROOT / "controls" / "counter-model-facts" / "run-case.py"
    facts_good = subprocess.run(
        [
            sys.executable,
            str(facts_runner),
            str(ROOT / "controls" / "counter-model-facts" / "cases" / "good-existing-rollout"),
            str(SCRIPT),
        ],
        cwd=tmp_path,
        env=no_py_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert facts_good.returncode == 0 and "CM_FACTS: GOOD" in facts_good.stdout, facts_good.stdout + facts_good.stderr

    if shutil.which("bash") is not None:
        sel_runner = ROOT / "controls" / "counter-model-enrolment-selection" / "run-case.sh"
        sel_case = (
            ROOT
            / "controls"
            / "counter-model-enrolment-selection"
            / "cases"
            / "good-late-file-for-an-older-head"
        )
        sel_good = subprocess.run(
            [
                "sh",
                str(sel_runner),
                str(sel_case),
                str(FINISH_GATE),
            ],
            cwd=tmp_path,
            env=no_py_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert sel_good.returncode == 4, sel_good.stdout + sel_good.stderr

    # 3. HIGH 5: `--depth=1 --filter=tree:0` restricted-refspec detached PR clone with Woodpecker preparation
    # materializes required diff objects online so offline `flow-finish-gate.sh --enrolment-only` passes!
    if shutil.which("bash") is not None:
        rdir_phrase = phrase_repo / "docs" / "measurements" / "counter-model"
        rdir_phrase.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p_rec_file, rdir_phrase / p_rec_file.name)
        _git(phrase_repo, p_env, "add", f"docs/measurements/counter-model/{p_rec_file.name}")
        _git(phrase_repo, p_env, "commit", "-qm", "commit full receipt for filtered CI test")
        pr_commit = _git(phrase_repo, p_env, "rev-parse", "HEAD")

        bare_origin = tmp_path / "filtered-origin.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare_origin)], env=p_env, check=True)
        _git(bare_origin, p_env, "config", "uploadpack.allowFilter", "true")
        _git(bare_origin, p_env, "config", "uploadpack.allowAnySHA1InWant", "true")
        _git(phrase_repo, p_env, "remote", "add", "origin", bare_origin.resolve().as_uri())
        _git(phrase_repo, p_env, "push", "-q", "origin", "main:refs/heads/main", f"{pr_commit}:refs/heads/pr")
        _git(bare_origin, p_env, "symbolic-ref", "HEAD", "refs/heads/main")

        filt_ci = tmp_path / "wp-filtered-ci"
        filt_env = init_disposable_repository(filt_ci, initial_branch="init-tmp", environment=_base_env(tmp_path))
        _git(filt_ci, filt_env, "remote", "add", "origin", bare_origin.resolve().as_uri())
        _git(
            filt_ci,
            filt_env,
            "config",
            "--replace-all",
            "remote.origin.fetch",
            "+refs/heads/pr:refs/remotes/origin/pr",
        )
        _git(filt_ci, filt_env, "config", "remote.origin.promisor", "true")
        _git(filt_ci, filt_env, "config", "remote.origin.partialclonefilter", "tree:0")
        subprocess.run(
            [
                "git",
                "-c",
                "protocol.file.allow=always",
                "-C",
                str(filt_ci),
                "fetch",
                "--quiet",
                "--depth=1",
                "--filter=tree:0",
                "origin",
            ],
            env=filt_env,
            check=True,
        )
        _git(filt_ci, filt_env, "checkout", "-q", "--detach", "refs/remotes/origin/pr")
        # Also pre-populate refs/remotes/origin/main at p_m0 WITHOUT fetching its tree so we test the exact
        # `cur_oid == adv_oid` skip-fetch path Codex highlighted in HIGH 5!
        _git(filt_ci, filt_env, "update-ref", "refs/remotes/origin/main", p_m0)
        (filt_ci / "scripts").mkdir(parents=True, exist_ok=True)
        for sname in (
            "counter-model-receipt.py",
            "counter-model-codex-projection.json",
            "flow-finish-gate.sh",
            "gate-lib.sh",
            "gate-tmp.sh",
            "coordination-admission.sh",
        ):
            src_s = ROOT / "scripts" / sname
            if src_s.is_file():
                shutil.copy2(src_s, filt_ci / "scripts" / sname)
        shutil.copytree(ROOT / "lib" / "counter_model", filt_ci / "lib" / "counter_model", dirs_exist_ok=True)

        wp_yml = (ROOT / ".woodpecker.yml").read_text(encoding="utf-8")
        cm_step = wp_yml.split("\n  counter-model-enrolment:\n", 1)[1].split("\n  negative-controls:\n", 1)[0]
        wp_block = cm_step.split("      - |\n", 1)[1].split("      - bash scripts/flow-finish-gate.sh", 1)[0]
        raw_wp_script = "\n".join(line[8:] if line.startswith("        ") else line for line in wp_block.splitlines())
        import re as _re

        provider_expanded = _re.sub(r"(?<!\$)\$\{[^}]+\}", "", raw_wp_script).replace("$${", "${")
        filt_prep = subprocess.run(
            ["bash", "-e", "-c", "sleep() { :; }\n" + provider_expanded],
            cwd=filt_ci,
            env={
                **filt_env,
                "PATH": f"{Path(sys.executable).parent}:{filt_env['PATH']}",
                "CI_COMMIT_SOURCE_BRANCH": "issue-2137-phrase",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "protocol.file.allow",
                "GIT_CONFIG_VALUE_0": "always",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert filt_prep.returncode == 0, filt_prep.stdout + filt_prep.stderr
        # Cut off origin network completely before running the real enrolment gate!
        _git(filt_ci, filt_env, "remote", "set-url", "origin", "https://offline.example.invalid/repo.git")
        filt_gate = subprocess.run(
            ["bash", "scripts/flow-finish-gate.sh", "--enrolment-only", "--branch", "issue-2137-phrase"],
            cwd=filt_ci,
            env={
                **filt_env,
                "PATH": f"{Path(sys.executable).parent}:{filt_env['PATH']}",
                "FLOW_GATE_CPP_DIR": "",
                "CM_RECEIPT_HELPER": str(filt_ci / "scripts" / "counter-model-receipt.py"),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert filt_gate.returncode == 0, filt_gate.stdout + filt_gate.stderr
        assert "FLOW_FINISH_GATE: ok" in filt_gate.stdout

    # 4. MEDIUM 1: Failed online preparation records `counterModel.defaultAuthorityFailed=true`, preventing
    # fallback to a stale conventional `origin/HEAD -> refs/remotes/origin/main=C1`!
    fx_stale = _setup_two_commit_branch_and_evidence(tmp_path / "stale-prep")
    switched_origin = tmp_path / "switched-origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(switched_origin)], env=fx_stale.env, check=True)
    _git(fx_stale.repo, fx_stale.env, "remote", "add", "origin", switched_origin.resolve().as_uri())
    _git(
        fx_stale.repo,
        fx_stale.env,
        "push",
        "-q",
        "origin",
        f"{fx_stale.m0}:refs/heads/release",
        f"{fx_stale.c1}:refs/heads/main",
    )
    _git(switched_origin, fx_stale.env, "symbolic-ref", "HEAD", "refs/heads/release")
    _git(fx_stale.repo, fx_stale.env, "update-ref", "-d", "refs/remotes/origin/release")
    # Leave stale conventional origin/HEAD -> origin/main = C1 locally while origin now advertises release = M0!
    _git(fx_stale.repo, fx_stale.env, "update-ref", "refs/remotes/origin/main", fx_stale.c1)
    _git(fx_stale.repo, fx_stale.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    # Run prepare-default-ref WITHOUT --fetch against switched_origin (advertised release=M0 missing locally -> fails),
    # then switch origin URL to SCP network syntax so offline/writer resolver cannot probe local_origin!
    file_env = {
        **fx_stale.env,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.file.allow",
        "GIT_CONFIG_VALUE_0": "always",
    }
    failed_prep = subprocess.run(
        [sys.executable, str(SCRIPT), "prepare-default-ref"],
        cwd=fx_stale.repo,
        env=file_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert failed_prep.returncode != 0
    assert (
        _git(fx_stale.repo, fx_stale.env, "config", "--local", "--get", "counterModel.defaultAuthorityFailed")
        == "true"
    )
    _git(fx_stale.repo, fx_stale.env, "remote", "set-url", "origin", "git@github.example.invalid:owner/repo.git")
    c1_c2_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", fx_stale.c1, "--head", fx_stale.c2],
        cwd=fx_stale.repo,
        env=fx_stale.env,
        text=True,
    )
    stale_exec = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=fx_stale.codex_sessions,
        thread_id="rev-stale-c1-c2",
        patch=c1_c2_patch,
        head_sha=fx_stale.c2,
        label="stale-c1-c2",
    )
    stale_before = tmp_path / "stale-before.json"
    stale_obs = tmp_path / "stale-obs.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(stale_before)],
        cwd=fx_stale.repo,
        env=fx_stale.env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(stale_before),
            "--output",
            str(stale_obs),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(stale_exec),
        ],
        cwd=fx_stale.repo,
        env=fx_stale.env,
        check=True,
        capture_output=True,
    )
    stale_write = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(tmp_path / "stale-write-out"),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-delta",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            fx_stale.conv_id,
            "--agy-brain-dir",
            str(fx_stale.brain),
            "--reviewer-exec-log",
            str(stale_exec),
            "--codex-sessions-dir",
            str(fx_stale.codex_sessions),
            "--review-tree",
            str(stale_obs),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--passes",
            "1",
        ],
        cwd=fx_stale.repo,
        env=fx_stale.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert stale_write.returncode != 0
    assert "online default-branch authority preparation failed" in stale_write.stderr

    # 5. MEDIUM 2: Historical writer (`CONTROL_ANCHOR`) produces abbreviated-index receipt on active branch;
    # upgraded validator & enrolment accept genuine default-base record and refuse delta-base record!
    fx_leg = _setup_two_commit_branch_and_evidence(tmp_path / "legacy-writer")
    leg_anchor_dir = tmp_path / "legacy-anchor-bin"
    leg_anchor_dir.mkdir()
    leg_anchor_script = leg_anchor_dir / "counter-model-receipt.py"
    shutil.copy2(CONTROL_ANCHOR, leg_anchor_script)
    shutil.copy2(
        SCRIPT.with_name("counter-model-codex-projection.json"),
        leg_anchor_dir / "counter-model-codex-projection.json",
    )
    leg_full_patch = subprocess.check_output(
        [sys.executable, str(leg_anchor_script), "review-patch", "--base", "origin/main", "--head", fx_leg.c2],
        cwd=fx_leg.repo,
        env=fx_leg.env,
        text=True,
    )
    leg_delta_patch = subprocess.check_output(
        [sys.executable, str(leg_anchor_script), "review-patch", "--base", fx_leg.c1, "--head", fx_leg.c2],
        cwd=fx_leg.repo,
        env=fx_leg.env,
        text=True,
    )
    leg_full_exec = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=fx_leg.codex_sessions,
        thread_id="rev-leg-full",
        patch=leg_full_patch,
        head_sha=fx_leg.c2,
        label="leg-full",
    )
    leg_delta_exec = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=fx_leg.codex_sessions,
        thread_id="rev-leg-delta",
        patch=leg_delta_patch,
        head_sha=fx_leg.c2,
        label="leg-delta",
    )
    for tag, base_arg, exec_p, expect_val, expect_enrol in (
        ("good-default", "origin/main", leg_full_exec, 0, 10),
        ("bad-delta", fx_leg.c1, leg_delta_exec, 1, 16),
    ):
        shutil.rmtree(fx_leg.repo / "docs", ignore_errors=True)
        lb = tmp_path / f"leg-{tag}-before.json"
        la = tmp_path / f"leg-{tag}-after.json"
        subprocess.run(
            [sys.executable, str(leg_anchor_script), "review-tree", "--output", str(lb)],
            cwd=fx_leg.repo,
            env=fx_leg.env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(leg_anchor_script),
                "review-tree",
                "--before",
                str(lb),
                "--output",
                str(la),
                "--scope",
                "full",
                "--network",
                "blocked",
                "--exec-log",
                str(exec_p),
            ],
            cwd=fx_leg.repo,
            env=fx_leg.env,
            check=True,
            capture_output=True,
        )
        lout = tmp_path / f"leg-{tag}-out"
        lw = subprocess.run(
            [
                sys.executable,
                str(leg_anchor_script),
                "write",
                "--dir",
                str(lout),
                "--issue",
                "2137",
                "--branch",
                "issue-2137-delta",
                "--status",
                "ran",
                "--implementer-agy-conversation-id",
                fx_leg.conv_id,
                "--agy-brain-dir",
                str(fx_leg.brain),
                "--reviewer-exec-log",
                str(exec_p),
                "--codex-sessions-dir",
                str(fx_leg.codex_sessions),
                "--review-tree",
                str(la),
                "--scope",
                "full",
                "--review-base",
                base_arg,
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
                "--passes",
                "1",
            ],
            cwd=fx_leg.repo,
            env=fx_leg.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert lw.returncode == 0, lw.stderr
        [lrec] = list(lout.glob("*.json"))
        lobj = json.loads(lrec.read_text(encoding="utf-8"))
        assert "review_delta" not in lobj["reviewed_artifact"]
        rdir_leg = fx_leg.repo / "docs" / "measurements" / "counter-model"
        shutil.rmtree(rdir_leg, ignore_errors=True)
        rdir_leg.mkdir(parents=True)
        target_rec = rdir_leg / lrec.name
        shutil.copy2(lrec, target_rec)
        lv = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(target_rec)],
            cwd=fx_leg.repo,
            env=fx_leg.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert lv.returncode == expect_val, f"{tag} validate: {lv.stdout + lv.stderr}"
        le = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "enrolment",
                "--root",
                str(fx_leg.repo),
                "--branch",
                "issue-2137-delta",
                "--mode",
                "enrolment",
            ],
            cwd=fx_leg.repo,
            env=fx_leg.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert le.returncode == expect_enrol, f"{tag} enrolment: {le.stdout + le.stderr}"

    # 6. MEDIUM 3: `--qualify-only` performs zero origin queries and no ref/config mutations on non-CPP targets!
    if shutil.which("bash") is not None:
        cons_repo = tmp_path / "consumer-qualify"
        cons_env = init_disposable_repository(cons_repo, initial_branch="main", environment=_base_env(tmp_path))
        (cons_repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        _git(cons_repo, cons_env, "add", "app.py")
        _git(cons_repo, cons_env, "commit", "-qm", "init consumer")
        c_tip = _git(cons_repo, cons_env, "rev-parse", "HEAD")
        _git(cons_repo, cons_env, "update-ref", "refs/remotes/origin/main", c_tip)
        _git(cons_repo, cons_env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        sentinel_bin = tmp_path / "sentinel-bin"
        sentinel_bin.mkdir()
        sentinel_log = tmp_path / "qualify-origin-queries.log"
        helper_bin = sentinel_bin / "git-remote-sentinel"
        helper_bin.write_text(
            f"#!/bin/sh\necho queried >> {str(sentinel_log)!r}\nexit 1\n",
            encoding="utf-8",
        )
        helper_bin.chmod(0o755)
        _git(cons_repo, cons_env, "remote", "add", "origin", "sentinel::origin-probe")
        _git(cons_repo, cons_env, "config", "--local", "counterModel.verifiedDefaultRef", "refs/remotes/origin/main")
        refs_before = _git(cons_repo, cons_env, "show-ref")
        cfg_before = (cons_repo / ".git" / "config").read_bytes()
        qual_res = subprocess.run(
            ["bash", str(ROOT / "scripts" / "codex-review-run.sh"), "--qualify-only"],
            cwd=cons_repo,
            env={**cons_env, "PATH": f"{sentinel_bin}:{cons_env['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )
        assert qual_res.returncode == 0, qual_res.stdout + qual_res.stderr
        assert not sentinel_log.exists(), "non-CPP --qualify-only queried origin!"
        assert _git(cons_repo, cons_env, "show-ref") == refs_before
        assert (cons_repo / ".git" / "config").read_bytes() == cfg_before

    # 7. Pass-7 HIGH 1: `--since` at the branch merge-base M0 produces identical patch bytes as M0..C2,
    # yet MUST still be refused when paired with a separately captured full `review-tree` observation,
    # whereas a genuine full review whose `--context`, `--prior-findings`, AND reviewed patch all contain
    # the literal delta instruction phrase MUST still succeed!
    fx_p7 = _setup_two_commit_branch_and_evidence(tmp_path / "pass7-since-m0")
    m0_c2_patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", fx_p7.c2],
        cwd=fx_p7.repo,
        env=fx_p7.env,
        text=True,
    )
    delta_ctrl_prompt = (
        f"You are reviewing a code change as an independent reviewer. The unified diff is provided on stdin. "
        f"Review intent/context: check phrase The diff on stdin holds only the fix commits since 000.\n\n"
        f"Before inspecting the change, if repository execution is available, execute exactly 'git rev-parse HEAD' "
        f"as a separate shell tool call and retain its result. Never copy a head from this prompt or from session "
        f"startup metadata. If execution is unavailable, review only the exact stdin patch; its runtime-captured "
        f"bytes bind the reviewed artifact.\n\n"
        f"Review for: correctness bugs, security issues, missed edge cases, broken or missing tests, and meaningful "
        f"simplifications. Do NOT restyle working code or comment on formatting.\n\n"
        f"Pass 2 delta review (#2136): The diff on stdin holds only the fix commits since {fx_p7.m0}.\n\n"
        f"Judge the change against its approved scope: test.\n"
        f"<cpp-review-patch>\n{m0_c2_patch}</cpp-review-patch>"
    )
    full_ctrl_prompt_with_phrase_in_context = (
        f"You are reviewing a code change as an independent reviewer. The unified diff is provided on stdin. "
        f"Review intent/context: Prior finding mentioned 'The diff on stdin holds only the fix commits since abc'.\n\n"
        f"Before inspecting the change, if repository execution is available, execute exactly 'git rev-parse HEAD' "
        f"as a separate shell tool call and retain its result. Never copy a head from this prompt or from session "
        f"startup metadata. If execution is unavailable, review only the exact stdin patch; its runtime-captured "
        f"bytes bind the reviewed artifact.\n\n"
        f"Review for: correctness bugs, security issues, missed edge cases, broken or missing tests, and meaningful "
        f"simplifications. Do NOT restyle working code or comment on formatting.\n\n"
        f"Judge the change against its approved scope: test.\n"
        f"<cpp-review-patch>\n{m0_c2_patch}</cpp-review-patch>"
    )
    clean_rep = "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
    for tid, prompt_body, should_pass in (
        ("rev-since-m0-rebound", delta_ctrl_prompt, False),
        ("rev-full-phrase-ctx", full_ctrl_prompt_with_phrase_in_context, True),
    ):
        elog = tmp_path / f"{tid}.jsonl"
        elog.write_text(
            "\n".join([
                json.dumps({"type": "thread.started", "thread_id": tid}),
                json.dumps({
                    "type": "item.completed",
                    "item": {"id": "cmd_1", "type": "command_execution", "exit_code": 0, "status": "completed"},
                }),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": clean_rep}}),
                json.dumps({"type": "turn.completed"}),
            ])
            + "\n",
            encoding="utf-8",
        )
        (fx_p7.codex_sessions / f"rollout-2026-12-19T12-00-00-{tid}.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "session_meta", "payload": {"id": tid}}),
                json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
                json.dumps({"type": "response_item", "payload": {"role": "user", "content": prompt_body}}),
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
                        "output": json.dumps({"exit_code": 0, "output": f"{fx_p7.c2}\n"}),
                    },
                }),
                json.dumps({
                    "type": "response_item",
                    "payload": {"role": "assistant", "content": [{"type": "output_text", "text": clean_rep}]},
                }),
            ])
            + "\n",
            encoding="utf-8",
        )
        ob_b = tmp_path / f"{tid}-b.json"
        ob_a = tmp_path / f"{tid}-a.json"
        subprocess.run(
            [sys.executable, str(SCRIPT), "review-tree", "--output", str(ob_b)],
            cwd=fx_p7.repo,
            env=fx_p7.env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "review-tree",
                "--before",
                str(ob_b),
                "--output",
                str(ob_a),
                "--scope",
                "full",
                "--network",
                "blocked",
                "--exec-log",
                str(elog),
            ],
            cwd=fx_p7.repo,
            env=fx_p7.env,
            check=True,
            capture_output=True,
        )
        res_w = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "write",
                "--dir",
                str(tmp_path / f"{tid}-out"),
                "--issue",
                "2137",
                "--branch",
                "issue-2137-delta",
                "--status",
                "ran",
                "--implementer-agy-conversation-id",
                fx_p7.conv_id,
                "--agy-brain-dir",
                str(fx_p7.brain),
                "--reviewer-exec-log",
                str(elog),
                "--codex-sessions-dir",
                str(fx_p7.codex_sessions),
                "--review-tree",
                str(ob_a),
                "--scope",
                "full",
                "--review-base",
                "origin/main",
                "--network",
                "blocked",
                "--local-credentials",
                "absent",
                "--required",
                "--passes",
                "1",
            ],
            cwd=fx_p7.repo,
            env=fx_p7.env,
            capture_output=True,
            text=True,
            check=False,
        )
        if should_pass:
            assert res_w.returncode == 0, res_w.stderr
        else:
            assert res_w.returncode == 1 and "delta (--since) review rollout" in res_w.stderr

    # 8. Pass-7 HIGH 3: Receipt written at M0 remains valid after an unrelated main advancement to M1 when
    # online sync refreshes `prepare-default-ref` before re-running enrolment (while offline unrefreshed move fails)!
    adv_origin = tmp_path / "adv-origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(adv_origin)], env=fx_p7.env, check=True)
    _git(fx_p7.repo, fx_p7.env, "remote", "add", "origin", adv_origin.resolve().as_uri())
    _git(fx_p7.repo, fx_p7.env, "push", "-q", "origin", f"{fx_p7.m0}:refs/heads/main")
    _git(adv_origin, fx_p7.env, "symbolic-ref", "HEAD", "refs/heads/main")
    p7_file_env = {
        **fx_p7.env,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.file.allow",
        "GIT_CONFIG_VALUE_0": "always",
    }
    subprocess.run(
        [sys.executable, str(SCRIPT), "prepare-default-ref"],
        cwd=fx_p7.repo,
        env=p7_file_env,
        check=True,
        capture_output=True,
    )
    [valid_p7_rec] = list((tmp_path / "rev-full-phrase-ctx-out").glob("*.json"))
    p7_rdir = fx_p7.repo / "docs" / "measurements" / "counter-model"
    p7_rdir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(valid_p7_rec, p7_rdir / valid_p7_rec.name)
    _git(fx_p7.repo, fx_p7.env, "add", f"docs/measurements/counter-model/{valid_p7_rec.name}")
    _git(fx_p7.repo, fx_p7.env, "commit", "-qm", "record M0-based receipt")

    # Advance origin/main to M1 via an unrelated commit on a side clone.
    side_main = tmp_path / "side-main"
    side_env = init_disposable_repository(side_main, initial_branch="main", environment=_base_env(tmp_path))
    _git(side_main, side_env, "remote", "add", "origin", adv_origin.resolve().as_uri())
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "-C", str(side_main), "pull", "-q", "origin", "main"],
        env=side_env,
        check=True,
    )
    (side_main / "unrelated.txt").write_text("M1\n", encoding="utf-8")
    _git(side_main, side_env, "add", "unrelated.txt")
    _git(side_main, side_env, "commit", "-qm", "advance main to M1")
    _git(side_main, side_env, "push", "-q", "origin", "main")

    # Synchronize fx_p7.repo as Step 6 does (`git fetch origin main` + `prepare-default-ref` + `git merge origin/main`):
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "-C", str(fx_p7.repo), "fetch", "-q", "origin", "main"],
        env=fx_p7.env,
        check=True,
    )
    subprocess.run(
        [sys.executable, str(SCRIPT), "prepare-default-ref"],
        cwd=fx_p7.repo,
        env=p7_file_env,
        check=True,
        capture_output=True,
    )
    _git(fx_p7.repo, fx_p7.env, "merge", "--no-edit", "-q", "origin/main")
    enrol_after_sync = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(fx_p7.repo),
            "--branch",
            "issue-2137-delta",
            "--mode",
            "gate",
        ],
        cwd=fx_p7.repo,
        env=fx_p7.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_after_sync.returncode == 10, enrol_after_sync.stdout + enrol_after_sync.stderr

    # 9. Pass-7 HIGH 4: Unrelated branch receipt with an unavailable merge-base alongside a valid receipt
    # for the declared PR branch MUST NOT abort `prepare-default-ref --fetch --branch` or enrolment!
    foreign_rec = json.loads(valid_p7_rec.read_text(encoding="utf-8"))
    foreign_rec["branch"] = "issue-9998-unrelated"
    foreign_rec["reviewed_artifact"]["base_sha"] = "8" * 40
    foreign_rec["reviewed_artifact"]["merge_base"] = "8" * 40
    (p7_rdir / "2026-12-01T000000Z-issue-9998.json").write_text(
        json.dumps(foreign_rec, indent=2) + "\n",
        encoding="utf-8",
    )
    _git(fx_p7.repo, fx_p7.env, "add", "docs/measurements/counter-model/2026-12-01T000000Z-issue-9998.json")
    _git(fx_p7.repo, fx_p7.env, "commit", "-qm", "add unrelated branch receipt with unavailable base")
    prep_scoped = subprocess.run(
        [sys.executable, str(SCRIPT), "prepare-default-ref", "--fetch", "--branch", "issue-2137-delta"],
        cwd=fx_p7.repo,
        env=p7_file_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prep_scoped.returncode == 0, prep_scoped.stdout + prep_scoped.stderr
    enrol_scoped = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "enrolment",
            "--root",
            str(fx_p7.repo),
            "--branch",
            "issue-2137-delta",
            "--mode",
            "enrolment",
        ],
        cwd=fx_p7.repo,
        env=fx_p7.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert enrol_scoped.returncode == 10, enrol_scoped.stdout + enrol_scoped.stderr

    # 10. Pass-7 MEDIUM 1: `GIT_DIFF_OPTS=--unified=9` on separated hunks does not alter canonical patch digests
    # across writer, validator, Claude patch builder, or test fixture helper!
    opts_repo = tmp_path / "diff-opts-repo"
    opts_env = init_disposable_repository(opts_repo, initial_branch="main", environment=_base_env(tmp_path))
    base_lines = [f"row_{idx} = {idx}\n" for idx in range(30)]
    (opts_repo / "sep.py").write_text("".join(base_lines), encoding="utf-8")
    _git(opts_repo, opts_env, "add", "sep.py")
    _git(opts_repo, opts_env, "commit", "-qm", "base")
    o_m0 = _git(opts_repo, opts_env, "rev-parse", "HEAD")
    _git(opts_repo, opts_env, "update-ref", "refs/remotes/origin/main", o_m0)
    _git(opts_repo, opts_env, "checkout", "-qb", "issue-2137-opts")
    edit_lines = list(base_lines)
    edit_lines[2] = "row_2 = 200\n"
    edit_lines[25] = "row_25 = 2500\n"
    (opts_repo / "sep.py").write_text("".join(edit_lines), encoding="utf-8")
    _git(opts_repo, opts_env, "commit", "-qam", "separated hunks")
    o_c1 = _git(opts_repo, opts_env, "rev-parse", "HEAD")

    noisy_opts_env = {**opts_env, "GIT_DIFF_OPTS": "--unified=9"}
    patch_noisy = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", o_c1],
        cwd=opts_repo,
        env=noisy_opts_env,
        text=True,
    )
    patch_clean = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch", "--base", "origin/main", "--head", o_c1],
        cwd=opts_repo,
        env=opts_env,
        text=True,
    )
    assert patch_noisy == patch_clean
    o_exec = _write_codex_review_artifacts(
        tmp_path=tmp_path,
        codex_sessions=p_sessions,
        thread_id="rev-diff-opts",
        patch=patch_noisy,
        head_sha=o_c1,
        label="diff-opts",
    )
    o_b = tmp_path / "opts-b.json"
    o_a = tmp_path / "opts-a.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "review-tree", "--output", str(o_b)],
        cwd=opts_repo,
        env=noisy_opts_env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "review-tree",
            "--before",
            str(o_b),
            "--output",
            str(o_a),
            "--scope",
            "full",
            "--network",
            "blocked",
            "--exec-log",
            str(o_exec),
        ],
        cwd=opts_repo,
        env=noisy_opts_env,
        check=True,
        capture_output=True,
    )
    o_out = tmp_path / "opts-out"
    o_w = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(o_out),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-opts",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            p_conv,
            "--agy-brain-dir",
            str(p_brain),
            "--reviewer-exec-log",
            str(o_exec),
            "--codex-sessions-dir",
            str(p_sessions),
            "--review-tree",
            str(o_a),
            "--scope",
            "full",
            "--review-base",
            "origin/main",
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--passes",
            "1",
        ],
        cwd=opts_repo,
        env=noisy_opts_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert o_w.returncode == 0, o_w.stderr
    [o_rec] = list(o_out.glob("*.json"))
    o_v = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(o_rec)],
        cwd=opts_repo,
        env=opts_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert o_v.returncode == 0, o_v.stdout + o_v.stderr


