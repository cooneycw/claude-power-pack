"""Step 5 counter-model receipt tests for /codex:auto, /qwen:auto, and /gemma:auto (issue #2138).

Exercises the actual rendered Step 5 bash blocks from `.claude/commands/{codex,qwen,gemma}/auto.md`
against the real `scripts/counter-model-receipt.py` writer without synthesizing missing CLI flags.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment

ROOT = Path(__file__).resolve().parent.parent
CM_RECEIPT = ROOT / "scripts" / "counter-model-receipt.py"
STREAMS = ROOT / "tests" / "fixtures" / "delegated-streams"
QWEN_STREAM = STREAMS / "qwen-code-0.15.10.stream.jsonl"
QWEN_TRANSCRIPT = STREAMS / "qwen-code-0.15.10.transcript.jsonl"
OPENCODE_STREAM = STREAMS / "opencode-1.18.32.stream.jsonl"
OPENCODE_ROWS = STREAMS / "opencode-1.18.32.db-rows.jsonl"

LANES = (
    ("codex", "CODEX_OUTPUT", "codex/gpt-5.4"),
    ("qwen", "QWEN_OUTPUT", "qwen-code/qwen3-coder:30b"),
    ("gemma", "GEMMA_OUTPUT", "opencode/gemma-ollama/gemma4-code"),
)

requires_git_and_bash = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None,
    reason="requires git and bash",
)


@pytest.fixture(autouse=True)
def _isolate_ambient_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep host GIT_* and harness env vars from leaking into disposable repos."""
    for key in list(os.environ):
        if key.startswith("GIT_") or key in (
            "CODEX_HOME",
            "CLAUDE_CODE_SESSION_ID",
            "CLAUDE_PLUGIN_ROOT",
            "XDG_DATA_HOME",
            "PASSES",
            "REVIEW_ENROLLED",
            "REVIEW_STATE_DIR",
        ):
            monkeypatch.delenv(key, raising=False)
    for key, val in isolated_git_environment().items():
        if key.startswith("GIT_"):
            monkeypatch.setenv(key, val)


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _extract_bash_block_containing(doc_text: str, needle: str) -> str:
    pos = doc_text.index(needle)
    fence_start = doc_text.rindex("```bash\n", 0, pos) + len("```bash\n")
    fence_end = doc_text.index("```", pos)
    lines = doc_text[fence_start:fence_end].splitlines()
    non_empty = [ln for ln in lines if ln.strip()]
    indent = min((len(ln) - len(ln.lstrip(" ")) for ln in non_empty), default=0)
    return "\n".join(ln[indent:] if len(ln) >= indent else ln for ln in lines) + "\n"


def _write_claude_reviewer_transcript(home: Path, sid: str, reviewed_head: str) -> None:
    proj = home / ".claude" / "projects" / "repo"
    proj.mkdir(parents=True, exist_ok=True)
    records = [
        {"type": "user", "message": {"role": "user", "content": "Review the committed branch."}},
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "model": "claude-opus-4-6",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "p1",
                        "name": "Bash",
                        "input": {"command": "git rev-parse HEAD"},
                    }
                ],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "p1", "content": reviewed_head + "\n"}],
            },
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "model": "claude-opus-4-6",
                "content": [{"type": "text", "text": "## Findings\n\nNone - no defects found.\n"}],
            },
        },
    ]
    (proj / f"{sid}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )


def _setup_implementer_fixture(lane: str, home: Path, tmp_dir: Path) -> Path:
    if lane == "codex":
        thread_id = "019d0000-1111-7222-8333-444444444444"
        stream = tmp_dir / "codex-output-2138.jsonl"
        stream.write_text(
            json.dumps({"type": "thread.started", "thread_id": thread_id}) + "\n"
            + json.dumps({"type": "turn.completed"}) + "\n",
            encoding="utf-8",
        )
        sessions = home / ".codex" / "sessions" / "2026" / "12" / "20"
        sessions.mkdir(parents=True, exist_ok=True)
        rollout = sessions / f"rollout-2026-12-20T00-00-00-{thread_id}.jsonl"
        rollout.write_text(
            json.dumps({"type": "session_meta", "payload": {"id": thread_id}}) + "\n"
            + json.dumps({"type": "turn_context", "payload": {"model": "gpt-5.4"}}) + "\n",
            encoding="utf-8",
        )
        return stream
    if lane == "qwen":
        stream = tmp_dir / "qwen-output-2138.jsonl"
        stream.write_text(QWEN_STREAM.read_text(encoding="utf-8"), encoding="utf-8")
        sid = json.loads(QWEN_STREAM.read_text(encoding="utf-8").splitlines()[0])["session_id"]
        chats = home / ".qwen" / "projects" / "-workspace-slug" / "chats"
        chats.mkdir(parents=True, exist_ok=True)
        (chats / f"{sid}.jsonl").write_text(QWEN_TRANSCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        return stream
    if lane == "gemma":
        stream = tmp_dir / "gemma-output-2138.jsonl"
        stream.write_text(OPENCODE_STREAM.read_text(encoding="utf-8"), encoding="utf-8")
        db_dir = home / ".local" / "share" / "opencode"
        db_dir.mkdir(parents=True, exist_ok=True)
        db_path = db_dir / "opencode.db"
        rows = [json.loads(line) for line in OPENCODE_ROWS.read_text(encoding="utf-8").splitlines()]
        db = sqlite3.connect(db_path)
        db.execute("create table session (id text, version text, model text)")
        db.execute("create table message (id text, session_id text, data text, time_created integer default 0)")
        for row in rows:
            if row["table"] == "session":
                db.execute("insert into session values (?, ?, ?)", (row["id"], row["version"], row["model"]))
            else:
                db.execute(
                    "insert into message (id, session_id, data) values (?, ?, ?)",
                    (row["id"], row["session_id"], row["data"]),
                )
        db.commit()
        db.close()
        return stream
    raise ValueError(f"unknown lane: {lane}")


def _setup_enrolled_repo(
    base_dir: Path,
    lane: str,
    output_var: str,
    *,
    historical_receipt: dict[str, object] | None = None,
) -> tuple[Path, Path, dict[str, str], str, Path]:
    """Create a disposable enrolled repo with a pre-existing historical receipt and real lane fixtures."""
    base_dir.mkdir(parents=True, exist_ok=True)
    home = base_dir / "home"
    home.mkdir(mode=0o700)
    tmp_dir = base_dir / "tmp"
    tmp_dir.mkdir(mode=0o700)
    scripts_dir = home / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "counter-model-receipt.py").symlink_to(CM_RECEIPT)

    base_env = {
        k: v
        for k, v in isolated_git_environment().items()
        if k not in (
            "CODEX_HOME",
            "CLAUDE_CODE_SESSION_ID",
            "CLAUDE_PLUGIN_ROOT",
            "XDG_DATA_HOME",
            "PASSES",
            "REVIEW_ENROLLED",
            "REVIEW_STATE_DIR",
        )
    }
    env = {
        **base_env,
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "TMPDIR": str(tmp_dir),
    }

    repo = base_dir / "repo"
    repo.mkdir()
    init_disposable_repository(repo, environment=env)
    receipt_dir = repo / "docs" / "measurements" / "counter-model"
    receipt_dir.mkdir(parents=True)
    historical = historical_receipt if historical_receipt is not None else {
        "schema": 1,
        "recorded_at": "2026-01-01T00:00:00Z",
        "issue": 1,
        "branch": "issue-1-historical",
        "status": "ran",
        "implementer": "claude/claude-opus-4-6",
        "reviewer": "codex/gpt-5.4",
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    (receipt_dir / "2026-01-01T000000Z-issue-1.json").write_text(
        json.dumps(historical, indent=2) + "\n", encoding="utf-8"
    )
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, env, "add", "-A")
    _git(repo, env, "commit", "-qm", "initial enrolled repo")
    _git(repo, env, "update-ref", "refs/remotes/origin/main", "HEAD")

    branch = f"issue-2138-{lane}"
    _git(repo, env, "checkout", "-qb", branch)
    (repo / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, env, "add", "app.py")
    _git(repo, env, "commit", "-qm", f"{lane} implementation checkpoint")
    head = _git(repo, env, "rev-parse", "HEAD")

    stream = _setup_implementer_fixture(lane, home, tmp_dir)
    rev_sid = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    _write_claude_reviewer_transcript(home, rev_sid, head)

    shell_env = {
        **env,
        "ISSUE_NUM": "2138",
        output_var: str(stream),
        "CLAUDE_CODE_SESSION_ID": rev_sid,
    }
    return repo, tmp_dir, shell_env, branch, receipt_dir


def _run_step5_pre(
    doc_text: str, lane: str, repo: Path, env: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], str]:
    pre_needle = f"{lane}-review-XXXXXX"
    pre_script = _extract_bash_block_containing(doc_text, pre_needle)
    proc = subprocess.run(
        ["bash", "-c", pre_script],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"^REVIEW_STATE_DIR=(.+)$", proc.stdout, re.M)
    return proc, (match.group(1).strip() if match else "")


def _prepare_step5_post_script(doc_text: str) -> str:
    post_script = _extract_bash_block_containing(
        doc_text, '"$CM_RECEIPT" write --dir docs/measurements/counter-model'
    )
    return post_script.replace("<findings fixed>", "0").replace("<n>", "0")


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "expected_impl"), LANES)
def test_rendered_step5_commands_order_and_write_valid_required_receipt(
    tmp_path: Path, lane: str, output_var: str, expected_impl: str
) -> None:
    """Rendered Step 5 blocks for codex/qwen/gemma write, validate, stage, commit, and clean up."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")

    # Step 5 order: pre-review capture -> standalone HEAD probe -> findings -> post-review write/validate.
    step5 = doc_text[doc_text.index("### Step 5:"):doc_text.index("### Step 6")]
    pre_marker = f"{lane}-review-XXXXXX"
    head_probe_marker = "```bash\n   git rev-parse HEAD\n   ```"
    findings_marker = "3. **Report review findings:**"
    post_marker = '"$CM_RECEIPT" review-tree --before "$REVIEW_TREE_BEFORE"'
    validate_marker = 'validate --file "$NEW_RECEIPT" --required'
    assert (
        step5.index(pre_marker)
        < step5.index(head_probe_marker)
        < step5.index(findings_marker)
        < step5.index(post_marker)
        < step5.index(validate_marker)
    )
    assert 'git add -- "$NEW_RECEIPT"' in doc_text
    assert "git add docs/measurements/counter-model/*.json" not in doc_text

    repo, _tmp_dir, shell_env, branch, receipt_dir = _setup_enrolled_repo(tmp_path / "green", lane, output_var)
    head = _git(repo, shell_env, "rev-parse", "HEAD")
    head_tree = _git(repo, shell_env, "rev-parse", "HEAD^{tree}")

    # Fresh Shell 1: pre-review observation outside the checkout.
    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr
    assert state_dir_str, r_pre.stdout
    state_dir = Path(state_dir_str)
    assert state_dir.is_dir()
    assert not state_dir.resolve().is_relative_to(repo.resolve())
    assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700
    assert (state_dir / "review-before.json").is_file()

    # Fresh Shell 2: post-review observation, write --required, validate, stage ONLY new receipt, clean up.
    post_script = _prepare_step5_post_script(doc_text)
    post_env = {**shell_env, "REVIEW_STATE_DIR": state_dir_str, "PASSES": "1"}
    r_post = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env=post_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post.returncode == 0, r_post.stdout + r_post.stderr

    # Confirm owned review state files and directory were cleaned up after staging.
    assert not state_dir.exists(), f"stale review state left behind: {state_dir}"

    new_receipts = [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name]
    assert len(new_receipts) == 1
    rec = json.loads(new_receipts[0].read_text(encoding="utf-8"))
    assert rec["implementer"] == expected_impl
    assert rec["reviewer"] == "claude/claude-opus-4-6"
    assert rec["scope"] == "full"
    assert rec["network"] == "unverified"
    assert rec["review_limitations"] == ["network-unprobed"]
    assert rec["passes"] == 1
    obs = rec["reviewed_artifact"]["tree_observation"]
    assert obs["before"]["head"] == head and obs["after"]["head"] == head
    assert obs["before"]["tree"] == head_tree and obs["after"]["tree"] == head_tree

    # Confirm ONLY the newly validated receipt was staged, then commit before evaluating enrolment.
    staged = _git(repo, shell_env, "diff", "--cached", "--name-only").splitlines()
    assert staged == [f"docs/measurements/counter-model/{new_receipts[0].name}"]
    _git(repo, shell_env, "commit", "-qm", "commit validated Step 5 receipt")

    r_enrol = subprocess.run(
        [sys.executable, "-I", str(CM_RECEIPT), "enrolment", "--root", str(repo), "--branch", branch],
        cwd=repo,
        env=shell_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_enrol.returncode == 10, r_enrol.stdout + r_enrol.stderr
    assert "FLOW_FINISH_GATE_COUNTER_MODEL: receipt:" in r_enrol.stdout


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_directory_validation_rejects_invalid_historical_receipt(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Ordinary `validate --dir` inside the rendered block fails before staging on a broken historical receipt."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, _tmp_dir, shell_env, _branch, _receipt_dir = _setup_enrolled_repo(
        tmp_path / "bad-hist",
        lane,
        output_var,
        historical_receipt={"schema": 1, "broken": True},
    )
    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr

    post_script = _prepare_step5_post_script(doc_text)
    r_post = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_str, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post.returncode != 0, r_post.stdout + r_post.stderr
    assert "COUNTER_MODEL_RECEIPTS: invalid" in (r_post.stdout + r_post.stderr)
    assert _git(repo, shell_env, "diff", "--cached", "--name-only") == ""
    # Newly written receipt must be cleaned up on validation failure so a retry sees a clean tree.
    rdir = repo / "docs" / "measurements" / "counter-model"
    assert [p for p in rdir.glob("*.json") if "issue-2138" in p.name] == []
    assert _git(repo, shell_env, "status", "--porcelain") == ""


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_when_review_tree_observation_is_removed(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """ADR 0008 negative control: removing only --review-tree from the rendered command is refused."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, _tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(
        tmp_path / "no-obs", lane, output_var
    )

    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr

    post_script = _prepare_step5_post_script(doc_text)
    obs_flag = '--review-tree "$REVIEW_TREE_OBS" \\\n'
    assert obs_flag in post_script, f"{lane}: missing expected --review-tree flag line"
    mutated = post_script.replace(obs_flag, "", 1)

    r_bad = subprocess.run(
        ["bash", "-c", mutated],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_str, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_bad.returncode != 0, r_bad.stdout + r_bad.stderr
    assert "missing before/after review tree observation" in (r_bad.stdout + r_bad.stderr)
    assert [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name] == []
    assert _git(repo, shell_env, "diff", "--cached", "--name-only") == ""


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_post_fix_repeat_and_explicit_passes(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """After a fix commit, stale state fails, unset PASSES cannot default to 1, and fresh PASSES=2 succeeds."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, _tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(
        tmp_path / "repeat", lane, output_var
    )

    r_pre1, state_dir_1 = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre1.returncode == 0, r_pre1.stdout + r_pre1.stderr

    # Simulate a fix commit changing HEAD after Pass 1.
    (repo / "app.py").write_text("VALUE = 3\n", encoding="utf-8")
    _git(repo, shell_env, "add", "app.py")
    _git(repo, shell_env, "commit", "-qm", "apply pass-1 fix")
    new_head = _git(repo, shell_env, "rev-parse", "HEAD")
    _write_claude_reviewer_transcript(Path(shell_env["HOME"]), shell_env["CLAUDE_CODE_SESSION_ID"], new_head)

    post_script = _prepare_step5_post_script(doc_text)
    r_stale = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_1, "PASSES": "2"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_stale.returncode != 0
    assert [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name] == []

    # Repeat pre-review capture on the fixed checkpoint -> fresh directory.
    r_pre2, state_dir_2 = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre2.returncode == 0, r_pre2.stdout + r_pre2.stderr
    assert state_dir_2 and state_dir_2 != state_dir_1

    # Missing PASSES must fail rather than silently defaulting to 1!
    r_no_passes = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_2},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_no_passes.returncode != 0, r_no_passes.stdout + r_no_passes.stderr
    assert "PASSES" in (r_no_passes.stdout + r_no_passes.stderr)
    assert [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name] == []

    # Explicit PASSES=2 succeeds and cleans up state_dir_2.
    r_ok = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_2, "PASSES": "2"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert not Path(state_dir_2).exists()
    new_receipts = [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name]
    assert len(new_receipts) == 1
    assert json.loads(new_receipts[0].read_text(encoding="utf-8"))["passes"] == 2


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_disappearing_enrolment(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Removing docs/measurements/counter-model fails closed both same-pass and across fix-commit repeats."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    post_script = _prepare_step5_post_script(doc_text)

    # Same-pass disappearance between pre-review and post-review commands.
    repo1, _tmp1, env1, _br1, rdir1 = _setup_enrolled_repo(tmp_path / "disappear-same", lane, output_var)
    r_pre1, state1 = _run_step5_pre(doc_text, lane, repo1, env1)
    assert r_pre1.returncode == 0, r_pre1.stdout + r_pre1.stderr
    assert "REVIEW_ENROLLED=1" in r_pre1.stdout

    shutil.rmtree(rdir1)
    r_post1 = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo1,
        env={**env1, "REVIEW_ENROLLED": "1", "REVIEW_STATE_DIR": state1, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post1.returncode != 0, r_post1.stdout + r_post1.stderr
    assert "disappeared after pre-review capture" in r_post1.stderr

    # Cross-pass disappearance: fix commit deletes receipt dir, superseded state is discarded,
    # and fresh pre-review runs with preserved REVIEW_ENROLLED=1 (and no REVIEW_STATE_DIR).
    repo2, _tmp2, env2, _br2, rdir2 = _setup_enrolled_repo(tmp_path / "disappear-fix", lane, output_var)
    r_pre2, state2 = _run_step5_pre(doc_text, lane, repo2, env2)
    assert r_pre2.returncode == 0, r_pre2.stdout + r_pre2.stderr
    assert "REVIEW_ENROLLED=1" in r_pre2.stdout
    shutil.rmtree(Path(state2))

    shutil.rmtree(rdir2)
    _git(repo2, env2, "add", "-A")
    _git(repo2, env2, "commit", "-qm", "fix commit deleting receipt dir")

    r_pre_repeat, state_repeat = _run_step5_pre(doc_text, lane, repo2, {**env2, "REVIEW_ENROLLED": "1"})
    assert r_pre_repeat.returncode != 0, r_pre_repeat.stdout + r_pre_repeat.stderr
    assert "disappeared after earlier enrolment" in r_pre_repeat.stderr
    assert state_repeat == ""

    r_post_repeat = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo2,
        env={**env2, "REVIEW_ENROLLED": "1", "PASSES": "2"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post_repeat.returncode != 0, r_post_repeat.stdout + r_post_repeat.stderr
    assert "disappeared after pre-review capture" in r_post_repeat.stderr

    # Initial-checkpoint disappearance: delegated implementation deletes receipt dir BEFORE first capture.
    repo3, _tmp3, env3, _br3, rdir3 = _setup_enrolled_repo(tmp_path / "disappear-initial", lane, output_var)
    pre_exec_head = _git(repo3, env3, "rev-parse", "origin/main")
    git_dir3 = Path(_git(repo3, env3, "rev-parse", "--absolute-git-dir"))
    (git_dir3 / "delegated-pre-exec-head").write_text(pre_exec_head + "\n", encoding="utf-8")
    shutil.rmtree(rdir3)
    _git(repo3, env3, "add", "-A")
    _git(repo3, env3, "commit", "-qm", "initial implementation deleting receipt dir")

    r_pre_init, state_init = _run_step5_pre(doc_text, lane, repo3, env3)
    assert r_pre_init.returncode != 0, r_pre_init.stdout + r_pre_init.stderr
    assert "disappeared after earlier enrolment" in r_pre_init.stderr
    assert state_init == ""

    r_post_init = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo3,
        env={**env3, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post_init.returncode != 0, r_post_init.stdout + r_post_init.stderr
    assert "disappeared after earlier enrolment" in r_post_init.stderr


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_allows_unenrolled_repo_with_regular_file_at_receipt_path(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Unenrolled consumer repos (including a regular file at docs/measurements/counter-model) succeed."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir(mode=0o700)
    env = {
        **isolated_git_environment(),
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "TMPDIR": str(tmp_dir),
    }
    repo = tmp_path / "unenrolled"
    repo.mkdir()
    init_disposable_repository(repo, environment=env)
    cm_file = repo / "docs" / "measurements" / "counter-model"
    cm_file.parent.mkdir(parents=True)
    cm_file.write_text("ordinary consumer doc\n", encoding="utf-8")
    _git(repo, env, "add", "-A")
    _git(repo, env, "commit", "-qm", "unenrolled consumer repo")

    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr
    assert state_dir_str == ""

    post_script = _prepare_step5_post_script(doc_text)
    r_post = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post.returncode == 0, r_post.stdout + r_post.stderr
    assert list(tmp_dir.iterdir()) == []


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_checkout_local_tmpdir_and_post_review_state(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Pre-review refuses checkout-local TMPDIR; post-review refuses ignored checkout-local REVIEW_STATE_DIR."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(
        tmp_path / "local-tmp", lane, output_var
    )

    in_repo_tmp = repo / ".local-tmp"
    in_repo_tmp.mkdir()
    r_direct, _ = _run_step5_pre(doc_text, lane, repo, {**shell_env, "TMPDIR": str(in_repo_tmp)})
    assert r_direct.returncode != 0
    assert "TMPDIR resolves inside the checkout" in r_direct.stderr
    assert list(in_repo_tmp.iterdir()) == []

    sym_tmp = tmp_dir / "sym-to-repo-tmp"
    sym_tmp.symlink_to(in_repo_tmp)
    r_sym, _ = _run_step5_pre(doc_text, lane, repo, {**shell_env, "TMPDIR": str(sym_tmp)})
    assert r_sym.returncode != 0
    assert "TMPDIR resolves inside the checkout" in r_sym.stderr
    assert list(in_repo_tmp.iterdir()) == []

    # Post-review containment guard: copy a genuine before observation into an owned, gitignored
    # checkout-local directory so Git stays clean, and confirm post-review refuses containment.
    shutil.rmtree(in_repo_tmp)
    (repo / ".gitignore").write_text(".ignored-review-state/\n", encoding="utf-8")
    _git(repo, shell_env, "add", ".gitignore")
    _git(repo, shell_env, "commit", "-qm", "ignore local review state dir")
    head = _git(repo, shell_env, "rev-parse", "HEAD")
    _write_claude_reviewer_transcript(Path(shell_env["HOME"]), shell_env["CLAUDE_CODE_SESSION_ID"], head)

    r_pre_ok, real_state = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre_ok.returncode == 0, r_pre_ok.stdout + r_pre_ok.stderr
    ignored_state = repo / ".ignored-review-state"
    ignored_state.mkdir(mode=0o700)
    shutil.copy2(Path(real_state) / "review-before.json", ignored_state / "review-before.json")

    post_script = _prepare_step5_post_script(doc_text)
    r_post_in = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_ENROLLED": "1", "REVIEW_STATE_DIR": str(ignored_state), "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post_in.returncode != 0, r_post_in.stdout + r_post_in.stderr
    assert "REVIEW_STATE_DIR resolves inside the checkout" in r_post_in.stderr
    assert not (ignored_state / "review-tree.json").exists()
    assert not (ignored_state / "write-receipt.out").exists()
    assert [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name] == []
    assert _git(repo, shell_env, "diff", "--cached", "--name-only") == ""


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_cross_principal_symlinks_isolated(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Isolated cross-principal symlink checks: existing receipt entry, state output, and receipt dir."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    post_script = _prepare_step5_post_script(doc_text)

    # Scenario 1: existing committed receipt symlink (both ordinary and literal `.json` basename)
    # pointing to an external fixture file must be refused before invoking the writer.
    for idx, sym_name in enumerate(("2026-01-02T000000Z-issue-2.json", ".json")):
        repo1, tmp1, env1, _br1, rdir1 = _setup_enrolled_repo(
            tmp_path / f"s1-entry-{idx}", lane, output_var
        )
        external_secret = tmp1 / "external-target.json"
        external_secret.write_text('{"schema": 1}\n', encoding="utf-8")
        (rdir1 / sym_name).symlink_to(external_secret)
        _git(repo1, env1, "add", f"docs/measurements/counter-model/{sym_name}")
        _git(repo1, env1, "commit", "-qm", f"commit symlinked receipt entry {sym_name}")
        head1 = _git(repo1, env1, "rev-parse", "HEAD")
        _write_claude_reviewer_transcript(Path(env1["HOME"]), env1["CLAUDE_CODE_SESSION_ID"], head1)

        r_pre1, state1 = _run_step5_pre(doc_text, lane, repo1, env1)
        assert r_pre1.returncode == 0, r_pre1.stdout + r_pre1.stderr
        # Exercise BOTH ordinary shell and inherited `noglob` (`bash -f`) to prove glob settings cannot bypass guard.
        for bash_flags in ([], ["-f"]):
            r_post1 = subprocess.run(
                ["bash", *bash_flags, "-c", post_script],
                cwd=repo1,
                env={**env1, "REVIEW_ENROLLED": "1", "REVIEW_STATE_DIR": state1, "PASSES": "1"},
                capture_output=True,
                text=True,
                check=False,
            )
            assert r_post1.returncode != 0, f"{sym_name} {bash_flags}: {r_post1.stdout}{r_post1.stderr}"
            assert "unsafe receipt entry" in r_post1.stderr, f"{sym_name} {bash_flags}: {r_post1.stderr}"
            assert [p for p in rdir1.glob("*.json") if "issue-2138" in p.name] == []

    # Verify inherited `failglob` (`bash -O failglob`) does NOT break an ordinary enrolled run with no hidden receipts.
    repo_fg, _tmp_fg, env_fg, _br_fg, rdir_fg = _setup_enrolled_repo(tmp_path / "s1-failglob", lane, output_var)
    r_pre_fg, state_fg = _run_step5_pre(doc_text, lane, repo_fg, env_fg)
    assert r_pre_fg.returncode == 0, r_pre_fg.stdout + r_pre_fg.stderr
    r_post_fg = subprocess.run(
        ["bash", "-O", "failglob", "-c", post_script],
        cwd=repo_fg,
        env={**env_fg, "REVIEW_ENROLLED": "1", "REVIEW_STATE_DIR": state_fg, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post_fg.returncode == 0, r_post_fg.stdout + r_post_fg.stderr
    assert len([p for p in rdir_fg.glob("*.json") if "issue-2138" in p.name]) == 1

    # Scenario 2: symlinked write-receipt.out inside REVIEW_STATE_DIR.
    repo2, tmp2, env2, _br2, _rdir2 = _setup_enrolled_repo(tmp_path / "s2-out", lane, output_var)
    r_pre2, state2 = _run_step5_pre(doc_text, lane, repo2, env2)
    assert r_pre2.returncode == 0, r_pre2.stdout + r_pre2.stderr
    victim = tmp2 / "victim.txt"
    victim.write_text("untouched\n", encoding="utf-8")
    (Path(state2) / "write-receipt.out").symlink_to(victim)
    r_post2 = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo2,
        env={**env2, "REVIEW_STATE_DIR": state2, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post2.returncode != 0
    assert "stale or unsafe output path" in r_post2.stderr
    assert victim.read_text(encoding="utf-8") == "untouched\n"

    # Scenario 3: symlinked docs/measurements with clean REVIEW_STATE_DIR fails with component diagnostic.
    repo3, tmp3, env3, _br3, _rdir3 = _setup_enrolled_repo(tmp_path / "s3-dir", lane, output_var)
    r_pre3_clean, state3 = _run_step5_pre(doc_text, lane, repo3, env3)
    assert r_pre3_clean.returncode == 0, r_pre3_clean.stdout + r_pre3_clean.stderr
    outside_meas = tmp3 / "outside-measurements"
    (outside_meas / "counter-model").mkdir(parents=True)
    shutil.rmtree(repo3 / "docs" / "measurements")
    (repo3 / "docs" / "measurements").symlink_to(outside_meas)

    r_pre3_sym, _ = _run_step5_pre(doc_text, lane, repo3, env3)
    assert r_pre3_sym.returncode != 0
    assert "unsafe symlink at receipt directory component" in r_pre3_sym.stderr

    r_post3_sym = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo3,
        env={**env3, "REVIEW_STATE_DIR": state3, "PASSES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post3_sym.returncode != 0
    assert "unsafe symlink at receipt directory component" in r_post3_sym.stderr
    assert list((outside_meas / "counter-model").iterdir()) == []
