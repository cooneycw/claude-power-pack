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
    # Dedent uniform leading indentation from numbered list blocks.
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
    tmp_path: Path, lane: str, output_var: str
) -> tuple[Path, Path, dict[str, str], str, Path]:
    """Create a disposable enrolled repo with a pre-existing historical receipt and real lane fixtures."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir(mode=0o700)
    scripts_dir = home / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "counter-model-receipt.py").symlink_to(CM_RECEIPT)

    base_env = {
        k: v
        for k, v in isolated_git_environment().items()
        if k not in ("CODEX_HOME", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PLUGIN_ROOT", "XDG_DATA_HOME")
    }
    env = {
        **base_env,
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "TMPDIR": str(tmp_dir),
    }

    repo = tmp_path / "repo"
    repo.mkdir()
    init_disposable_repository(repo, environment=env)
    receipt_dir = repo / "docs" / "measurements" / "counter-model"
    receipt_dir.mkdir(parents=True)
    historical = {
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
    pre_needle = f'{lane}-review-XXXXXX'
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
    post_script = _extract_bash_block_containing(doc_text, '"$CM_RECEIPT" write --dir docs/measurements/counter-model')
    return (
        post_script
        .replace("<findings fixed>", "0")
        .replace("<n>", "0")
    )


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "expected_impl"), LANES)
def test_rendered_step5_commands_order_and_write_valid_required_receipt(
    tmp_path: Path, lane: str, output_var: str, expected_impl: str
) -> None:
    """Rendered Step 5 blocks for codex/qwen/gemma write and validate a real --required receipt."""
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

    repo, tmp_dir, shell_env, branch, receipt_dir = _setup_enrolled_repo(tmp_path, lane, output_var)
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

    # Fresh Shell 2: post-review observation, write --required, validate, and stage ONLY the new receipt.
    post_script = _prepare_step5_post_script(doc_text)
    post_env = {**shell_env, "REVIEW_STATE_DIR": state_dir_str}
    r_post = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env=post_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post.returncode == 0, r_post.stdout + r_post.stderr

    new_receipts = [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name]
    assert len(new_receipts) == 1
    rec = json.loads(new_receipts[0].read_text(encoding="utf-8"))
    assert rec["implementer"] == expected_impl
    assert rec["reviewer"] == "claude/claude-opus-4-6"
    assert rec["scope"] == "full"
    assert rec["network"] == "unverified"
    assert rec["review_limitations"] == ["network-unprobed"]
    obs = rec["reviewed_artifact"]["tree_observation"]
    assert obs["before"]["head"] == head and obs["after"]["head"] == head
    assert obs["before"]["tree"] == head_tree and obs["after"]["tree"] == head_tree

    # Confirm ONLY the newly validated receipt was staged (not unrelated historical files).
    staged = _git(repo, shell_env, "diff", "--cached", "--name-only").splitlines()
    assert staged == [f"docs/measurements/counter-model/{new_receipts[0].name}"]

    # Confirm enrolled finish-gate evaluation accepts the committed receipt.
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

    # Confirm pre-existing historical receipt would fail --dir --required (proving --file --required + --dir).
    r_dir_req = subprocess.run(
        [sys.executable, "-I", str(CM_RECEIPT), "validate", "--dir", str(receipt_dir), "--required"],
        cwd=repo,
        env=shell_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_dir_req.returncode != 0


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_when_review_tree_observation_is_removed(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """ADR 0008 negative control: removing only --review-tree from the rendered command is refused."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, _tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(tmp_path, lane, output_var)

    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr

    post_script = _prepare_step5_post_script(doc_text)
    obs_flag = '--review-tree "$REVIEW_TREE_OBS" \\\n'
    assert obs_flag in post_script, f"{lane}: missing expected --review-tree flag line"
    mutated = post_script.replace(obs_flag, "", 1)

    r_bad = subprocess.run(
        ["bash", "-c", mutated],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_str},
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
def test_rendered_step5_post_fix_repeat_requires_fresh_observation(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """After a fix commit, stale before-review state is refused and a fresh capture succeeds."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, _tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(tmp_path, lane, output_var)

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
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_1},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_stale.returncode != 0
    assert [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name] == []

    # Repeat pre-review capture on the fixed checkpoint -> fresh directory, succeeds!
    r_pre2, state_dir_2 = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre2.returncode == 0, r_pre2.stdout + r_pre2.stderr
    assert state_dir_2 and state_dir_2 != state_dir_1

    r_ok = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_2, "PASSES": "2"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    new_receipts = [p for p in receipt_dir.glob("*.json") if "issue-2138" in p.name]
    assert len(new_receipts) == 1
    assert json.loads(new_receipts[0].read_text(encoding="utf-8"))["passes"] == 2


@requires_git_and_bash
@pytest.mark.parametrize(("lane", "output_var", "_expected_impl"), LANES)
def test_rendered_step5_refuses_cross_principal_symlinks_and_unsafe_paths(
    tmp_path: Path, lane: str, output_var: str, _expected_impl: str
) -> None:
    """Cross-principal write guard: symlinked receipt dir or state files are refused."""
    doc_text = (ROOT / ".claude" / "commands" / lane / "auto.md").read_text(encoding="utf-8")
    repo, tmp_dir, shell_env, _branch, receipt_dir = _setup_enrolled_repo(tmp_path, lane, output_var)
    post_script = _prepare_step5_post_script(doc_text)

    # 1) Pre-review and post-review refuse a symlinked write-receipt.out inside REVIEW_STATE_DIR.
    r_pre, state_dir_str = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre.returncode == 0, r_pre.stdout + r_pre.stderr
    victim = tmp_dir / "victim.txt"
    victim.write_text("untouched\n", encoding="utf-8")
    (Path(state_dir_str) / "write-receipt.out").symlink_to(victim)
    r_sym_out = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_str},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_sym_out.returncode != 0
    assert victim.read_text(encoding="utf-8") == "untouched\n"

    # 2) Pre-review and post-review refuse a symlinked docs/measurements/counter-model.
    outside_dir = tmp_dir / "outside-receipts"
    outside_dir.mkdir()
    shutil.rmtree(receipt_dir)
    receipt_dir.symlink_to(outside_dir)

    r_pre_sym, _ = _run_step5_pre(doc_text, lane, repo, shell_env)
    assert r_pre_sym.returncode != 0
    r_post_sym = subprocess.run(
        ["bash", "-c", post_script],
        cwd=repo,
        env={**shell_env, "REVIEW_STATE_DIR": state_dir_str},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_post_sym.returncode != 0
    assert list(outside_dir.iterdir()) == []
