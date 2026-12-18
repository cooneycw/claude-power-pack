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

    # 3. Deleting review_delta on a C1-based receipt: standalone historical shape check
    # (validate without --required) remains compatible, while current merge-evidence
    # enforcement (validate --required and enrolment --mode gate in fx.repo) still refuses C1 != M0.
    deleted_flag = json.loads(json.dumps(forged_false))
    deleted_flag["reviewed_artifact"].pop("review_delta")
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

    # 2. Setting origin/HEAD -> refs/remotes/origin/develop resolves M0 unambiguously, so C1 is refused as delta
    # and origin/develop is accepted as full.
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    delta_dev = run_write("out-dev-delta", fx.c1)
    assert delta_dev.returncode == 1, delta_dev.stdout
    assert "refuses scope=full on a delta" in delta_dev.stderr
    good_dev = run_write("out-dev-full", "origin/develop")
    assert good_dev.returncode == 0, good_dev.stderr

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

    # 6. Pass-2 MEDIUM 2: Local-origin probe rejects URL rewrite to non-file transport and SCP-like paths.
    _git(fx.repo, fx.env, "update-ref", "-d", "refs/remotes/origin/issue-2137-delta")
    _git(fx.repo, fx.env, "remote", "add", "origin", bare_origin.resolve().as_uri())
    _git(fx.repo, fx.env, "update-ref", "refs/remotes/origin/develop", fx.m0)
    _git(fx.repo, fx.env, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    _git(fx.repo, fx.env, "config", "--local", "url.https://127.0.0.1:9/.insteadOf", "file://")
    rewritten = run_write("out-url-rewrite", "origin/develop")
    assert rewritten.returncode == 1, rewritten.stdout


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

    for idx, extra_clone_args in enumerate(([], ["--filter=tree:0"])):
        shallow = tmp_path / f"shallow-{idx}"
        subprocess.run(
            [
                "git",
                "-c",
                "protocol.file.allow=always",
                "clone",
                "--quiet",
                "--depth=1",
                "--branch",
                "issue-2137-delta",
                *extra_clone_args,
                fx.repo.resolve().as_uri(),
                str(shallow),
            ],
            env=fx.env,
            check=True,
        )
        rdir = shallow / "docs" / "measurements" / "counter-model"
        rdir.mkdir(parents=True)
        rpath = rdir / src_receipt.name
        rpath.write_text(json.dumps(forged, indent=2) + "\n", encoding="utf-8")

        val_sh = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--file", str(rpath)],
            cwd=shallow,
            env=fx.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert val_sh.returncode == 1, val_sh.stdout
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
    """HIGH 4 / Red case 6: If write emits the forbidden receipt and only validate/enrolment refuses,
    bad-delta-base-full-scope must NOT score BAD (exit 1)."""
    hybrid_gate = tmp_path / "hybrid-gate.py"
    hybrid_gate.write_text(
        "import glob, json, os, subprocess, sys\n"
        f"anchor = {str(CONTROL_ANCHOR)!r}\n"
        f"live = {str(SCRIPT)!r}\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'write':\n"
        "    rc = subprocess.call([sys.executable, anchor, *sys.argv[1:]])\n"
        "    if rc == 0 and '--dir' in sys.argv:\n"
        "        d = sys.argv[sys.argv.index('--dir') + 1]\n"
        "        for p in glob.glob(os.path.join(d, '*.json')):\n"
        "            obj = json.load(open(p, encoding='utf-8'))\n"
        "            obj.setdefault('reviewed_artifact', {})['review_delta'] = True\n"
        "            open(p, 'w', encoding='utf-8').write(json.dumps(obj, indent=2) + '\\n')\n"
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
    assert res.returncode != 1, f"control credited post-write validator failure as BAD: {res.stdout}"
    assert "CM_DELTA_BASE: BAD" not in res.stdout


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
    assert _git(canary, canary_env, "branch", "--show-current") == before_branch
    assert _git(canary, canary_env, "rev-parse", "HEAD") == before_head
    assert _git(canary, canary_env, "show-ref") == before_refs
    assert _git(canary, canary_env, "status", "--porcelain") == before_status
