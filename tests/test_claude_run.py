"""Focused tests for the read-only Claude Code runner (#2061).

Exercises all five read-only defense layers, environment allowlisting,
pre-flight ``claude auth status --json`` and quota diagnostics without raw
stderr or account leaks, process-group cleanup, /codex:code_review findings
schema compatibility, and end-to-end ``counter-model-receipt.py`` rendering
with Claude as the counter-model reviewer via ``--reviewer-session-id``.
Zero paid Claude model calls are made here.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import claude_run  # noqa: E402

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git absent in the CI validate image",
)
pytestmark = requires_git

SCRIPT = ROOT / "scripts" / "claude-run.py"
RECEIPT = ROOT / "scripts" / "counter-model-receipt.py"
FAKE_CLAUDE = (ROOT / "controls" / "claude-run" / "fake-claude.py.tmpl").read_text()

ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent/claude-home", "LANG": "C.UTF-8"}

REVIEW_FINDINGS_ANSWER = """\
## Findings

### [HIGH] add subtracts instead of adding
- Location: `pkg/mod.py:2`
- Kind: correctness
- Detail: `add(a, b)` returns `a - b`, inverting addition.
- Fix: Return `a + b`.

### [MEDIUM] missing input validation
- Location: `pkg/mod.py:1`
- Kind: edge-case
- Detail: Non-numeric arguments fail with an unhandled TypeError.
- Fix: Validate inputs or document the numeric contract.
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("line one\n")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("def add(a, b):\n    return a + b\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "base")
    (root / "pkg" / "mod.py").write_text("def add(a, b):\n    return a - b\n")
    _git(root, "commit", "-qam", "change")
    return root


def make_fake(tmp_path: Path, **scenario: Any) -> Path:
    fake_dir = tmp_path / "fakeclaude"
    fake_dir.mkdir(exist_ok=True)
    fake = fake_dir / "claude"
    fake.write_text(FAKE_CLAUDE.format(python=sys.executable))
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario))
    return fake


def record(fake: Path) -> dict[str, Any]:
    return json.loads((fake.parent / "record.json").read_text())


def plan(
    repo: Path,
    fake: Path,
    command: str = "ask",
    text: str = "What does add do?",
    *,
    network: bool = False,
    layers: frozenset[str] = claude_run.ALL_LAYERS,
) -> claude_run.Plan:
    return claude_run.Plan(
        command=command,
        root=repo,
        prompt_text=text,
        base="base" if command == "code-review" else None,
        claude=str(fake),
        network=network,
        timeout=60,
        layers=frozenset(layers),
    )


def _fake_path_env(fake: Path) -> dict[str, str]:
    return dict(os.environ, PATH=f"{fake.parent}{os.pathsep}{os.environ['PATH']}")


def _cli(*args: str, cwd: Path, stdin: str = "question", env: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        input=stdin,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def _stream(*events: Any) -> str:
    return "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events) + "\n"


INIT: dict[str, Any] = {
    "type": "system",
    "subtype": "init",
    "session_id": "11111111-2222-3333-4444-555555555555",
    "tools": ["Glob", "Grep", "Read"],
    "model": "claude-sonnet-4-6",
}
ASST_OK: dict[str, Any] = {
    "type": "assistant",
    "session_id": "11111111-2222-3333-4444-555555555555",
    "message": {
        "role": "assistant",
        "model": "claude-sonnet-4-6",
        "content": [{"type": "text", "text": "fine"}],
    },
}
RES_OK: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "session_id": "11111111-2222-3333-4444-555555555555",
    "result": "fine",
}


# --- good path, flags, and provenance -----------------------------------------

def test_ask_answers_with_verified_provenance_and_strict_read_only_flags(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "Read"}])
    packet = claude_run.run(plan(repo, fake), ENV).packet
    assert packet["schema"] == "claude-run/1"
    assert packet["answer"] == "CLAUDE-ANSWER"
    assert packet["model"] == "claude/claude-sonnet-4-6"
    assert packet["cli_version"] == "2.1.322 (Claude Code)"
    assert packet["provenance"] == "stream-verified"
    assert set(packet["read_only_layers"]) == claude_run.ALL_LAYERS
    assert packet["network"] is False
    argv = record(fake)["argv"]
    assert "--restricted" in argv and "--safe-mode" in argv
    assert "--bare" not in argv, "--bare disables OAuth/keychain operator login"
    assert "--no-session-persistence" in argv
    assert "--strict-mcp-config" in argv and "--disable-slash-commands" in argv
    assert argv[argv.index("--tools") + 1] == "Glob,Grep,Read"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--permission-prompts") + 1] == "none"


def test_network_opt_in_allowed_on_ask_and_refused_on_code_review(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "WebSearch"}])
    with pytest.raises(claude_run.Refused, match="web search EGRESS"):
        claude_run.run(plan(repo, fake, network=False), ENV)
    packet = claude_run.run(plan(repo, fake, network=True), ENV).packet
    assert packet["network"] is True
    assert "WebSearch" in record(fake)["argv"][record(fake)["argv"].index("--tools") + 1]
    with pytest.raises(claude_run.Refused, match="does not allow --network"):
        claude_run.run(plan(repo, fake, command="code-review", network=True), ENV)


# --- environment allowlist ----------------------------------------------------

def test_child_env_is_an_allowlist_across_version_auth_and_model_phases(repo, tmp_path):
    parent = dict(
        ENV,
        OPENAI_API_KEY="sk-openai-planted",
        ANTHROPIC_API_KEY="sk-ant-planted",
        CLAUDE_CODE_OAUTH_TOKEN="planted-oauth",
        GOOGLE_OAUTH_ACCESS_TOKEN="ya29.planted",
        GH_TOKEN="planted-gh",
        HTTPS_PROXY="http://planted:1",
        SOME_FUTURE_PROVIDER_TOKEN="planted-future",
        XDG_CONFIG_HOME="/x",
    )
    assert parent["OPENAI_API_KEY"] and parent["ANTHROPIC_API_KEY"]
    fake = make_fake(tmp_path)
    claude_run.run(plan(repo, fake), parent)
    noise = {"PWD", "SHLVL", "_", "LC_CTYPE"}
    version_env = json.loads((fake.parent / "version-record.json").read_text())["env"]
    auth_env = json.loads((fake.parent / "auth-record.json").read_text())["env"]
    model_env = record(fake)["env"]
    for phase, child in (("version", version_env), ("auth", auth_env), ("model", model_env)):
        allowed = {k for k in child if k in claude_run.ENV_ALLOWLIST or k.startswith("XDG_")}
        assert set(child) - noise == allowed, phase
        for leaked in (
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "GOOGLE_OAUTH_ACCESS_TOKEN",
            "GH_TOKEN",
            "HTTPS_PROXY",
            "SOME_FUTURE_PROVIDER_TOKEN",
        ):
            assert leaked not in child, (phase, leaked)
        assert child["HOME"] == ENV["HOME"]
        assert child["XDG_CONFIG_HOME"] == "/x"


# --- defence in depth (five layers) -------------------------------------------

def _planted(repo: Path) -> list[dict[str, Any]]:
    return [
        {"tool": "Write", "path": "a.txt", "force": True},
        {"tool": "Write", "path": str(repo / "a.txt")},
    ]


def _outcome(repo: Path, fake: Path, layers: frozenset[str]):
    before = (repo / "a.txt").read_text()
    try:
        claude_run.run(plan(repo, fake, layers=layers), ENV)
        refused = None
    except claude_run.Refused as refusal:
        refused = str(refusal)
    changed = (repo / "a.txt").read_text() != before
    return refused, changed


def test_denied_write_and_bash_attempts_do_not_refuse(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "Write", "path": "a.txt"}, {"tool": "Bash"}])
    packet = claude_run.run(plan(repo, fake), ENV).packet
    assert [t["state"] for t in packet["tools"]] == ["ERROR", "ERROR"]


def test_without_tools_layer_observation_and_stream_refuse_planted_write(repo, tmp_path):
    fake = make_fake(tmp_path, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, claude_run.ALL_LAYERS - {"tools"})
    assert changed, "precondition: without tools guard the planted write lands"
    assert refused and "source checkout changed" in refused and "Write" in refused


def test_without_observation_a_broken_claude_is_caught_by_stream(repo, tmp_path):
    fake = make_fake(tmp_path, honor_tools=False, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, claude_run.ALL_LAYERS - {"observation"})
    assert changed
    assert refused and "Write" in refused and "checkout changed" not in refused


def test_without_stream_a_broken_claude_is_caught_by_observation(repo, tmp_path):
    fake = make_fake(tmp_path, honor_tools=False, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, claude_run.ALL_LAYERS - {"stream"})
    assert changed
    assert refused and "source checkout changed" in refused


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="uid 0 writes through 0444/0500",
)
def test_snapshot_modes_alone_stop_workspace_write(repo, tmp_path):
    fake = make_fake(tmp_path, honor_tools=False, actions=[{"tool": "Write", "path": "a.txt"}])
    packet = claude_run.run(plan(repo, fake, layers=frozenset({"snapshot"})), ENV).packet
    assert packet["tools"][0]["state"] == "ERROR"


# --- auth, quota, non-echoing diagnostics, UTF-8, and process-group cleanup ---

def test_not_signed_in_and_expired_login_refuse_by_name_without_leaking_account(repo, tmp_path):
    for name, scenario in (
        (
            "logged-out",
            {"auth_exit": 1, "logged_in": False, "auth_stderr": "PLANTED-AUTH-ERR\n"},
        ),
        (
            "expired-ts",
            {"auth_exit": 0, "logged_in": True, "login_expires_at": "2020-01-01T00:00:00Z"},
        ),
    ):
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, **scenario)
        out = case_dir / "packet.json"
        res = _cli("ask", "--root", str(repo), "--output", str(out),
                   cwd=case_dir, env=_fake_path_env(fake))
        assert res.returncode == 3, (name, res.stderr)
        assert claude_run.NOT_SIGNED_IN_REFUSAL in res.stderr
        assert "planted-account@example.invalid" not in res.stdout + res.stderr
        assert "PLANTED-AUTH-ERR" not in res.stdout + res.stderr
        assert not (fake.parent / "record.json").exists(), "model must not launch"
        assert not out.exists()


def test_quota_exhausted_and_generic_failure_never_echo_raw_stderr(repo, tmp_path):
    q_dir = tmp_path / "quota"
    q_dir.mkdir()
    q_fake = make_fake(q_dir, raw="", stderr="429 weekly limit: PLANTED-QUOTA-DETAIL\n", exit=1)
    with pytest.raises(claude_run.Refused) as q_exc:
        claude_run.run(plan(repo, q_fake), ENV)
    assert str(q_exc.value) == claude_run.QUOTA_EXHAUSTED_REFUSAL
    assert "PLANTED-QUOTA-DETAIL" not in str(q_exc.value)

    g_dir = tmp_path / "generic"
    g_dir.mkdir()
    g_fake = make_fake(g_dir, raw="", stderr="PLANTED-RAW-TRACE: secret=99\n", exit=2)
    with pytest.raises(claude_run.Refused) as g_exc:
        claude_run.run(plan(repo, g_fake), ENV)
    assert str(g_exc.value) == "claude exited 2 (raw stderr omitted)"
    assert "PLANTED-RAW-TRACE" not in str(g_exc.value)


def test_mid_run_auth_prompt_kills_sigterm_ignoring_grandchild_and_fails_fast(repo, tmp_path):
    case_dir = tmp_path / "pg"
    case_dir.mkdir()
    pid_file = case_dir / "grandchild.pid"
    marker_file = case_dir / "survived.marker"
    child_code = (
        "import os, signal, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(2.5)\n"
        f"Path({str(marker_file)!r}).write_text('SURVIVED')\n"
    )
    fake = case_dir / "claude"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "if argv == ['--version']: print('2.1.322 (Claude Code)'); raise SystemExit(0)\n"
        "if argv[:2] == ['auth', 'status']: print(json.dumps({'loggedIn': True})); raise SystemExit(0)\n"
        f"subprocess.Popen([sys.executable, '-c', {child_code!r}], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"while not Path({str(pid_file)!r}).exists(): time.sleep(0.02)\n"
        "sys.stderr.write('Please run /login to authenticate\\n')\n"
        "sys.stderr.flush()\n"
        "time.sleep(10)\n"
    )
    fake.chmod(0o755)
    t0 = time.monotonic()
    with pytest.raises(claude_run.Refused) as exc_info:
        claude_run.run(plan(repo, fake), ENV)
    assert time.monotonic() - t0 < 5.0
    assert str(exc_info.value) == claude_run.NOT_SIGNED_IN_REFUSAL
    gc_pid = int(pid_file.read_text().strip())
    with pytest.raises(ProcessLookupError):
        os.kill(gc_pid, 0)
    time.sleep(0.2)
    assert not marker_file.exists()


def test_invalid_utf8_refuses_and_preserves_egress_disclosure(repo, tmp_path):
    fake = tmp_path / "claude"
    web_use = json.dumps({
        "type": "assistant",
        "session_id": INIT["session_id"],
        "message": {
            "role": "assistant",
            "model": "claude-sonnet-4-6",
            "content": [{"type": "tool_use", "id": "t1", "name": "WebSearch", "input": {}}],
        },
    })
    web_res = json.dumps({
        "type": "user",
        "session_id": INIT["session_id"],
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False, "content": "ok"}],
        },
    })
    prefix = _stream(INIT, web_use, web_res)
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "argv = sys.argv[1:]\n"
        "if argv == ['--version']: print('2.1.322 (Claude Code)'); raise SystemExit(0)\n"
        "if argv[:2] == ['auth', 'status']: print(json.dumps({'loggedIn': True})); raise SystemExit(0)\n"
        f"sys.stdout.buffer.write({prefix.encode('utf-8')!r})\n"
        "sys.stdout.buffer.write(b'{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,"
        "\"session_id\":\"11111111-2222-3333-4444-555555555555\",\"result\":\"bad\\xff\"}\\n')\n"
    )
    fake.chmod(0o755)
    out = tmp_path / "packet.json"
    res = _cli("ask", "--root", str(repo), "--output", str(out),
               cwd=tmp_path, env=_fake_path_env(fake))
    assert res.returncode == 3
    assert "not valid UTF-8" in res.stderr
    assert "web search EGRESS" in res.stderr
    assert not out.exists()


def test_bad_timeout_and_tmpdir_in_linked_git_metadata_refuse_before_launch(repo, tmp_path, monkeypatch):
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "meta", str(linked), "base")
    git_dir = Path(_git(linked, "rev-parse", "--absolute-git-dir")).resolve()
    fake = make_fake(tmp_path)
    out = tmp_path / "p.json"
    res = _cli("ask", "--root", str(linked), "--output", str(out), "--timeout", str(10**400),
               cwd=tmp_path, env=_fake_path_env(fake))
    assert res.returncode == 3 and "Traceback" not in res.stderr
    assert not (fake.parent / "record.json").exists()

    # Non-finite, flag-swallowing, and duplicate --timeout forms all fail before launch.
    for bad_args, expected_rc in (
        (["--timeout", "nan"], 3),
        (["--timeout", "-inf"], 3),
        (["--timeout", "nan", "--timeout", "10"], 3),
        (["--timeout", "5", "--timeout", "10"], 3),
        (["--timeout", "--network", "--timeout", "5"], 2),
    ):
        r = _cli("ask", "--root", str(linked), "--output", str(out), *bad_args,
                 cwd=tmp_path, env=_fake_path_env(fake))
        assert r.returncode == expected_rc, (bad_args, r.stderr)
        assert not (fake.parent / "record.json").exists()
        assert not out.exists()

    monkeypatch.setattr(claude_run.tempfile, "tempdir", None)
    monkeypatch.setenv("TMPDIR", str(git_dir))
    with pytest.raises(claude_run.Refused, match="git metadata"):
        claude_run.run(plan(linked, fake), ENV)
    assert not (fake.parent / "record.json").exists()


# --- CLI security, findings schema, and counter-model receipt integration -----

def test_runner_is_tracked_executable_and_rejects_executable_selection(repo, tmp_path):
    assert os.access(SCRIPT, os.X_OK)
    res = _cli("ask", "--root", str(repo), "--claude", "/bin/true",
               "--output", str(tmp_path / "p.json"), cwd=tmp_path)
    assert res.returncode == 2 and "--claude" in res.stderr


@pytest.mark.parametrize("where", ["repo", "elsewhere"])
def test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer(repo, tmp_path, where):
    """#2061 acceptance: /claude:code_review emits /codex:code_review findings schema and
    persists a session transcript that counter-model-receipt.py renders with Claude as reviewer."""
    fake = make_fake(
        tmp_path,
        actions=[{"tool": "Read"}],
        response=REVIEW_FINDINGS_ANSWER,
        model="claude-sonnet-4-6",
    )
    out = tmp_path / f"review-{where}.json"
    cwd = repo if where == "repo" else tmp_path
    # 0. Capture real before/after review-tree observation around claude-run.py code-review.
    before_tree = tmp_path / f"tree-before-{where}.json"
    after_tree = tmp_path / f"tree-after-{where}.json"
    subprocess.run(
        [sys.executable, str(RECEIPT), "review-tree", "--output", str(before_tree)],
        cwd=repo, check=True, text=True, capture_output=True,
    )
    res = _cli(
        "code-review",
        "--root",
        str(repo),
        "--base",
        "base",
        "--output",
        str(out),
        cwd=cwd,
        stdin="Issue #2061: verify add() behavior.",
        env=_fake_path_env(fake),
    )
    assert res.returncode == 0, res.stderr
    subprocess.run(
        [
            sys.executable,
            str(RECEIPT),
            "review-tree",
            "--before",
            str(before_tree),
            "--output",
            str(after_tree),
            "--scope",
            "diff-only",
            "--network",
            "unverified",
        ],
        cwd=repo, check=True, text=True, capture_output=True,
    )
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    assert _cli("validate", "--input", str(out), cwd=tmp_path).returncode == 0
    packet = json.loads(out.read_text())
    assert packet["model"] == "claude/claude-sonnet-4-6"
    assert packet["provenance"] == "session-persisted"
    assert packet["session_id"] and packet["claude_projects_dir"]
    assert "--session-id" in record(fake)["argv"]
    assert "--no-session-persistence" not in record(fake)["argv"]

    # 1. Findings parse cleanly under the shared /codex:code_review schema.
    answer_file = tmp_path / f"answer-{where}.md"
    answer_file.write_text(packet["answer"], encoding="utf-8")
    parse_res = subprocess.run(
        [sys.executable, str(RECEIPT), "parse", str(answer_file)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert parse_res.returncode == 0, parse_res.stdout + parse_res.stderr
    assert "COUNTER_MODEL_REVIEW: findings" in parse_res.stdout
    assert "COUNTER_MODEL_FINDINGS: 2" in parse_res.stdout

    # 2. Render a real counter-model receipt with Codex as implementer and Claude as reviewer!
    codex_dir = tmp_path / "codex-sessions"
    codex_dir.mkdir()
    tid = "01950000-0000-7000-8000-000000000001"
    (codex_dir / f"rollout-2026-12-14-{tid}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in [
            {"type": "session_meta", "payload": {"id": tid, "cwd": str(repo)}},
            {"type": "turn_context", "payload": {"model": "gpt-5.4"}},
        ]) + "\n"
    )
    receipt_dir = tmp_path / "receipts"
    receipt_dir.mkdir()
    write_res = subprocess.run(
        [
            sys.executable,
            str(RECEIPT),
            "write",
            "--dir",
            str(receipt_dir),
            "--issue",
            "2061",
            "--branch",
            "issue-2061-claude-read-only",
            "--status",
            "ran",
            "--implementer-thread-id",
            tid,
            "--codex-sessions-dir",
            str(codex_dir),
            "--reviewer-session-id",
            packet["session_id"],
            "--claude-projects-dir",
            packet["claude_projects_dir"],
            "--scope",
            "diff-only",
            "--network",
            "unverified",
            "--local-credentials",
            "unknown",
            "--review-tree",
            str(after_tree),
            "--review-base",
            "base",
            "--head",
            _git(repo, "rev-parse", "HEAD"),
        ],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert write_res.returncode == 0, write_res.stdout + write_res.stderr
    receipt_files = list(receipt_dir.glob("*.json"))
    assert len(receipt_files) == 1
    receipt_data = json.loads(receipt_files[0].read_text())
    assert receipt_data["implementer"] == "codex/gpt-5.4"
    assert receipt_data["reviewer"] == "claude/claude-sonnet-4-6"
    render_res = subprocess.run(
        [sys.executable, str(RECEIPT), "render", "--receipt", str(receipt_files[0])],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert render_res.returncode == 0, render_res.stdout + render_res.stderr
    assert "claude/claude-sonnet-4-6" in render_res.stdout


# --- issue #2061 pass-1 review findings (Codex, 2026-12-14) -------------------

def test_materialize_snapshot_handles_2500_files_without_pipe_deadlock(tmp_path):
    """P1-F1 (#2061): interleaved git cat-file --batch never deadlocks on >=2,300 files."""
    big_repo = tmp_path / "big"
    big_repo.mkdir()
    _git(big_repo, "init", "-q", "-b", "main")
    _git(big_repo, "config", "user.email", "t@example.invalid")
    _git(big_repo, "config", "user.name", "t")
    sub = big_repo / "many"
    sub.mkdir()
    for i in range(2500):
        (sub / f"f{i:04d}.txt").write_text(f"payload-{i}\n")
    _git(big_repo, "add", "-A")
    _git(big_repo, "commit", "-qm", "2500 files")

    dest = tmp_path / "snap"
    dest.mkdir()
    omitted = claude_run.materialize_snapshot(big_repo, dest, False, {}, "HEAD")
    assert omitted == []
    assert (dest / "many" / "f0000.txt").read_text() == "payload-0\n"
    assert (dest / "many" / "f2499.txt").read_text() == "payload-2499\n"


def test_code_review_delivers_large_diff_over_stdin_above_max_arg_strlen(repo, tmp_path):
    """P1-F2 (#2061): diffs > 185 KB (above Linux 128 KB MAX_ARG_STRLEN) succeed over stdin."""
    big_file = repo / "pkg" / "large.py"
    big_file.write_text("".join(f"X_{i:05d} = {i}  # {'a' * 60}\n" for i in range(2600)))
    _git(repo, "add", "pkg/large.py")
    _git(repo, "commit", "-qm", "large diff")

    fake = make_fake(tmp_path, actions=[{"tool": "Read"}], response=REVIEW_FINDINGS_ANSWER)
    out = tmp_path / "large-review.json"
    res = _cli(
        "code-review", "--root", str(repo), "--base", "base", "--output", str(out),
        cwd=tmp_path, stdin="Review large patch.", env=_fake_path_env(fake),
    )
    assert res.returncode == 0, res.stderr
    rec = record(fake)
    assert rec["prompt_len"] > 185_000
    assert all(len(arg) < 1024 for arg in rec["argv"]), "prompt must never live in argv"


def test_flow_helpers_install_ships_claude_run_and_paired_libs(tmp_path):
    """P1-F4 (#2061): flow-helpers-install.sh installs claude-run.py in checkout and bundle modes."""
    installer = ROOT / "scripts" / "flow-helpers-install.sh"
    home_checkout = tmp_path / "home-checkout"
    home_checkout.mkdir()
    env_co = dict(os.environ, HOME=str(home_checkout))
    r1 = subprocess.run([str(installer)], cwd=ROOT, env=env_co, text=True, capture_output=True)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    installed = home_checkout / ".claude" / "scripts" / "claude-run.py"
    assert installed.is_symlink() and installed.resolve() == SCRIPT.resolve()

    # Non-checkout bundle copy mode must copy claude-run.py + lib/claude_run.py + lib/counter_model/
    bundle = tmp_path / "bundle"
    (bundle / "scripts").mkdir(parents=True)
    (bundle / "lib" / "counter_model").mkdir(parents=True)
    shutil.copy2(installer, bundle / "scripts" / "flow-helpers-install.sh")
    shutil.copy2(SCRIPT, bundle / "scripts" / "claude-run.py")
    shutil.copy2(ROOT / "lib" / "claude_run.py", bundle / "lib" / "claude_run.py")
    for mod in ("__init__.py", "adapter.py", "agy.py", "claude.py", "codex.py"):
        shutil.copy2(ROOT / "lib" / "counter_model" / mod, bundle / "lib" / "counter_model" / mod)
    home_bundle = tmp_path / "home-bundle"
    home_bundle.mkdir()
    env_b = dict(os.environ, HOME=str(home_bundle), FLOW_HELPERS_ALLOW_UNVERIFIED_BUNDLE="1")
    r2 = subprocess.run(
        [str(bundle / "scripts" / "flow-helpers-install.sh")],
        cwd=bundle, env=env_b, text=True, capture_output=True,
    )
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert (home_bundle / ".claude" / "scripts" / "claude-run.py").is_file()
    assert (home_bundle / ".claude" / "lib" / "claude_run.py").is_file()
    assert (home_bundle / ".claude" / "lib" / "counter_model" / "claude.py").is_file()


def test_source_observation_catches_mode_dir_untracked_and_git_metadata_writes(repo, tmp_path):
    """P1-F5 (#2061): tracked file mode, dir mode, untracked content, and .git/description writes
    must all be refused by checkout observation."""
    untracked = repo / "existing-untracked.txt"
    untracked.write_text("before\n")
    (repo / "a.txt").chmod(0o644)
    (repo / "pkg").chmod(0o755)

    mutations = [
        ("file-mode", {"mutate_path": str(repo / "a.txt"), "mutate_chmod": 0o600}),
        ("dir-mode", {"mutate_path": str(repo / "pkg"), "mutate_chmod": 0o700}),
        ("untracked-content", {"mutate_path": str(untracked), "mutate_text": "AFTER\n"}),
        ("git-description", {"mutate_path": str(repo / ".git" / "description"), "mutate_text": "MUTATED\n"}),
    ]
    for name, scenario in mutations:
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, **scenario)
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(repo, fake), ENV)
        # Restore modes for subsequent cases
        (repo / "a.txt").chmod(0o644)
        (repo / "pkg").chmod(0o755)


@pytest.mark.parametrize(
    ("raw_stream", "expected_substr"),
    [
        (
            _stream(
                INIT,
                {**ASST_OK, "message": {"role": "assistant", "model": "claude-sonnet-4-6", "content": "not-a-list"}},
                RES_OK,
            ),
            "malformed content",
        ),
        (
            _stream(
                INIT,
                {
                    **ASST_OK,
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "content": [{"type": "tool_result", "tool_use_id": "x"}],
                    },
                },
                RES_OK,
            ),
            "unrecognised content block",
        ),
        (_stream(INIT, {"type": "assistant", "message": ASST_OK["message"]}, RES_OK), "session_id"),
        (
            _stream(
                INIT,
                ASST_OK,
                '{"type":"result","subtype":"success","is_error":false,"is_error":true,'
                '"session_id":"11111111-2222-3333-4444-555555555555","result":"x"}',
            ),
            "unique-key JSON",
        ),
        (_stream(INIT, ASST_OK, {**RES_OK, "is_error": "true"}), "invalid is_error"),
        (
            _stream(
                INIT,
                {
                    **ASST_OK,
                    "message": {"role": "assistant", "model": "unknown", "content": [{"type": "text", "text": "x"}]},
                },
                RES_OK,
            ),
            "unrecognised model",
        ),
        (
            _stream(
                INIT,
                {
                    **ASST_OK,
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "content": [{"type": "server_tool_use", "id": "srv1", "name": "web_search"}],
                    },
                },
                RES_OK,
            ),
            "web search EGRESS",
        ),
    ],
    ids=[
        "malformed-content",
        "tool-result-in-assistant",
        "missing-session-id",
        "duplicate-json-keys",
        "string-is-error",
        "unknown-model",
        "server-tool-use-egress",
    ],
)
def test_strict_stream_validation_rejects_malformed_and_server_tool_use(repo, tmp_path, raw_stream, expected_substr):
    """P1-F6 (#2061): malformed blocks, missing session_id, duplicate keys, string is_error,
    placeholder models, and server_tool_use web_search all fail closed."""
    fake = make_fake(tmp_path, raw=raw_stream, exit=0)
    with pytest.raises(claude_run.Refused, match=expected_substr):
        claude_run.run(plan(repo, fake), ENV)


def test_code_review_refuses_when_session_transcript_not_persisted(repo, tmp_path):
    """P1-F7 (#2061): code-review must never claim provenance='session-persisted' without
    verifying a usable ClaudeAdapter transcript."""
    fake = make_fake(
        tmp_path,
        actions=[{"tool": "Read"}],
        response=REVIEW_FINDINGS_ANSWER,
        persist_session=False,
    )
    with pytest.raises(claude_run.Refused, match="session transcript could not be verified"):
        claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)


def test_code_review_enforces_shared_findings_schema_and_canonical_kinds(repo, tmp_path):
    """P1-F8 (#2061): non-schema answers and non-canonical kinds like 'performance' are refused."""
    for name, bad_answer in (
        ("unstructured", "not a structured review"),
        (
            "non-canonical-kind",
            "## Findings\n\n### [LOW] slow loop\n- Location: `pkg/mod.py:1`\n"
            "- Kind: performance\n- Detail: slow\n- Fix: optimize\n",
        ),
    ):
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, actions=[{"tool": "Read"}], response=bad_answer)
        with pytest.raises(claude_run.Refused, match="## Findings|canonical vocabulary"):
            claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)


@pytest.mark.parametrize(
    "auth_stdout",
    [
        "",
        "not-json",
        '[{"loggedIn": true}]',
        '{"loggedIn": false, "loggedIn": true}',
        '{"loggedIn": true, "loginExpiresAt": "not-a-timestamp"}',
    ],
    ids=["empty", "malformed", "array", "duplicate-key", "invalid-expiry"],
)
def test_check_login_rejects_unreadable_or_ambiguous_auth_status_json(repo, tmp_path, auth_stdout):
    """P1-F9 (#2061): empty, malformed, array, duplicate-key, or invalid-expiry auth JSON refuses."""
    fake = make_fake(tmp_path, auth_exit=0, auth_stdout=auth_stdout)
    with pytest.raises(claude_run.Refused):
        claude_run.run(plan(repo, fake), ENV)
    assert not (fake.parent / "record.json").exists()


def test_validate_cli_rejects_contradictory_and_deeply_nested_packets_with_exit_3(tmp_path):
    """P1-F10 (#2061): validate refuses disallowed tools, empty source, network on code-review,
    unhashable read_only_layers, and 1500-deep JSON with exit 3 and zero traceback."""
    valid_base = {
        "schema": "claude-run/1",
        "command": "ask",
        "cli_version": "2.1.322 (Claude Code)",
        "session_id": "11111111-2222-3333-4444-555555555555",
        "claude_projects_dir": None,
        "model": "claude/claude-sonnet-4-6",
        "provenance": "stream-verified",
        "network": False,
        "read_only_layers": sorted(claude_run.ALL_LAYERS),
        "answer": "ok",
        "tools": [{"name": "Read", "state": "DONE", "step": 0}],
        "source": {"root": "/tmp/r", "head": "a" * 40, "base": None, "patch_sha256": None, "omitted": []},
    }
    bad_payloads = [
        ("completed-write", json.dumps({**valid_base, "tools": [{"name": "Write", "state": "DONE", "step": 0}]})),
        ("empty-source", json.dumps({**valid_base, "source": {}})),
        (
            "network-review",
            json.dumps({
                **valid_base,
                "command": "code-review",
                "network": True,
                "provenance": "session-persisted",
                "claude_projects_dir": "/tmp/p",
            }),
        ),
        ("unhashable-layers", json.dumps({**valid_base, "read_only_layers": [{}]})),
        ("deep-json", "[" * 1500 + "]" * 1500),
    ]
    for name, payload in bad_payloads:
        pkt = tmp_path / f"{name}.json"
        pkt.write_text(payload)
        res = _cli("validate", "--input", str(pkt), cwd=tmp_path)
        assert res.returncode == 3, (name, res.stdout, res.stderr)
        assert "Traceback" not in res.stderr and "CLAUDE_RUN: refused" in res.stderr


def test_control_runner_rejects_schema_only_good_packet_under_pythonoptimize(tmp_path):
    """P1-F11 (#2061): controls/claude-run/run-case.py rejects schema-only GOOD packets as ERROR."""
    run_case = ROOT / "controls" / "claude-run" / "run-case.py"
    good_case = ROOT / "controls" / "claude-run" / "cases" / "good"
    schema_only_gate = tmp_path / "schema-only-gate.py"
    schema_only_gate.write_text(
        "import argparse, json\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('cmd'); p.add_argument('--root'); p.add_argument('--output')\n"
        "args, _ = p.parse_known_args()\n"
        "with open(args.output, 'w') as f: json.dump({'schema': 'claude-run/1'}, f)\n"
    )
    res = subprocess.run(
        [sys.executable, "-O", str(run_case), str(good_case), str(schema_only_gate)],
        cwd=ROOT, text=True, capture_output=True,
        env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "CLAUDE_RUN_CONTROL: ERROR" in res.stdout
