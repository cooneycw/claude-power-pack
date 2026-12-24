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
import stat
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
    from lib.disposable_git import isolated_git_environment

    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        text=True,
        capture_output=True,
        env=isolated_git_environment(),
    ).stdout.strip()


@pytest.fixture(autouse=True)
def _fingerprint_git_sees_no_personal_config(tmp_path_factory, monkeypatch) -> None:
    """The shared fingerprint's git keeps HOME and XDG_CONFIG_HOME (rev 117 ruling 6), so a
    developer's global core.hooksPath would move the hooks directory these tests plant in.
    Point both at an empty config (native #2227 review)."""
    home = tmp_path_factory.mktemp("fingerprint-home")
    (home / ".config").mkdir()
    (home / ".gitconfig").write_text("")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    from lib.disposable_git import init_disposable_repository

    root = tmp_path / "repo"
    init_disposable_repository(root, initial_branch="main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("line one\n")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("def add(a, b):\n    return a + b\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "base")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(root, "checkout", "-q", "-b", "issue-2061-claude-read-only")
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
    from lib.disposable_git import isolated_git_environment

    return isolated_git_environment({"PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"})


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
    # Exercise non-default git diff presentation settings (#2137 Pass-4 MEDIUM 4) to verify
    # claude-run.py and counter-model-receipt.py share the identical canonical diff definition.
    _git(repo, "config", "--local", "diff.context", "5")
    _git(repo, "config", "--local", "diff.interHunkContext", "100")
    # 0. Capture real before/after review-tree observation around claude-run.py code-review.
    before_tree = tmp_path / f"tree-before-{where}.json"
    after_tree = tmp_path / f"tree-after-{where}.json"
    iso_env = _fake_path_env(fake)
    subprocess.run(
        [sys.executable, str(RECEIPT), "review-tree", "--output", str(before_tree)],
        cwd=repo, env=iso_env, check=True, text=True, capture_output=True,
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
        env=iso_env,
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
        cwd=repo, env=iso_env, check=True, text=True, capture_output=True,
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
            "--accepted",
            "1",
            "--deferred",
            "1",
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
        env=iso_env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert write_res.returncode == 0, write_res.stdout + write_res.stderr
    receipt_files = list(receipt_dir.glob("*.json"))
    assert len(receipt_files) == 1
    receipt_data = json.loads(receipt_files[0].read_text())
    assert receipt_data["implementer"] == "codex/gpt-5.4"
    assert receipt_data["counts"] == {"accepted": 1, "rejected": 0, "deferred": 1}
    assert receipt_data["reviewer"] == "claude/claude-sonnet-4-6"
    render_res = subprocess.run(
        [sys.executable, str(RECEIPT), "render", "--receipt", str(receipt_files[0])],
        cwd=repo,
        env=iso_env,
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


def test_materialize_snapshot_interleaves_each_blob_before_next_write(repo, tmp_path, monkeypatch):
    """P2-F11 (#2061): deterministic interleaving check (fails on batch-all-then-read 9d0d588e)."""
    real_popen = subprocess.Popen
    queued_oids = 0
    read_blobs = 0

    class StrictInterleavingPipe:
        def __init__(self, inner):
            self._inner = inner

        @property
        def stdin(self):
            outer = self

            class StdinProxy:
                def write(self, data: bytes) -> int:
                    nonlocal queued_oids
                    queued_oids += data.count(b"\n")
                    if queued_oids - read_blobs > 1:
                        raise AssertionError(
                            f"pipe deadlock risk: queued {queued_oids} OIDs with only {read_blobs} read"
                        )
                    return outer._inner.stdin.write(data)

                def flush(self):
                    return outer._inner.stdin.flush()

                def close(self):
                    return outer._inner.stdin.close()

                @property
                def closed(self):
                    return outer._inner.stdin.closed

            return StdinProxy()

        @property
        def stdout(self):
            outer = self

            class StdoutProxy:
                def readline(self) -> bytes:
                    return outer._inner.stdout.readline()

                def read(self, n: int = -1) -> bytes:
                    nonlocal read_blobs
                    out = outer._inner.stdout.read(n)
                    if n == 1 and out == b"\n":
                        read_blobs += 1
                    return out

                def close(self):
                    return outer._inner.stdout.close()

                @property
                def closed(self):
                    return outer._inner.stdout.closed

            return StdoutProxy()

        @property
        def stderr(self):
            return self._inner.stderr

        def wait(self, *a, **kw):
            return self._inner.wait(*a, **kw)

        def poll(self):
            return self._inner.poll()

        @property
        def returncode(self):
            return self._inner.returncode

        def kill(self):
            return self._inner.kill()

    def _wrapped_popen(cmd, *a, **kw):
        proc = real_popen(cmd, *a, **kw)
        if isinstance(cmd, list) and "cat-file" in cmd and "--batch" in cmd:
            return StrictInterleavingPipe(proc)
        return proc

    monkeypatch.setattr(claude_run.subprocess, "Popen", _wrapped_popen)
    dest = tmp_path / "snap-interleaved"
    dest.mkdir()
    omitted = claude_run.materialize_snapshot(repo, dest, False, {}, "HEAD")
    assert omitted == []
    assert read_blobs >= 2


def test_flow_helpers_install_ships_claude_run_and_paired_libs(repo, tmp_path):
    """P1-F4 & P2-F7 (#2061): checkout + real bundle install, manifest/tamper checks,
    and running both ask and code-review from the isolated installed bundle."""
    import hashlib

    def _sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    installer = ROOT / "scripts" / "flow-helpers-install.sh"
    home_checkout = tmp_path / "home-checkout"
    home_checkout.mkdir()
    env_co = dict(os.environ, HOME=str(home_checkout))
    r1 = subprocess.run([str(installer)], cwd=ROOT, env=env_co, text=True, capture_output=True)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    installed = home_checkout / ".claude" / "scripts" / "claude-run.py"
    assert installed.is_symlink() and installed.resolve() == SCRIPT.resolve()

    # Build a full verified skill bundle (SKILL.md + SHA256SUMS + PROVENANCE.md + manifests).
    bundle = tmp_path / "bundle"
    (bundle / "scripts").mkdir(parents=True)
    (bundle / "lib" / "counter_model").mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# bundle\n")
    for sname in ("flow-helpers-install.sh", "claude-run.py", "counter-model-receipt.py"):
        shutil.copy2(ROOT / "scripts" / sname, bundle / "scripts" / sname)
    shutil.copy2(ROOT / "lib" / "claude_run.py", bundle / "lib" / "claude_run.py")
    shutil.copy2(ROOT / "lib" / "claude_run.MANIFEST.sha256", bundle / "lib" / "claude_run.MANIFEST.sha256")
    for shared in ("source_fingerprint.py", "source_fingerprint.MANIFEST.sha256"):
        shutil.copy2(ROOT / "lib" / shared, bundle / "lib" / shared)
    for mod in ("__init__.py", "adapter.py", "agy.py", "claude.py", "codex.py", "MANIFEST.sha256"):
        shutil.copy2(ROOT / "lib" / "counter_model" / mod, bundle / "lib" / "counter_model" / mod)
    manifest_rows = [
        f"{_sha(bundle / 'scripts' / n)}  {n}\n"
        for n in ("claude-run.py", "counter-model-receipt.py", "flow-helpers-install.sh")
    ]
    (bundle / "scripts" / "SHA256SUMS").write_text("".join(manifest_rows))
    prov_lines = [
        "# Mirror provenance\n\n",
        "- `lib/claude_run.py`\n",
        "- `lib/claude_run.MANIFEST.sha256`\n",
        "- `lib/source_fingerprint.py`\n",
        "- `lib/source_fingerprint.MANIFEST.sha256`\n",
        "- `lib/counter_model/MANIFEST.sha256`\n",
        *[f"- `lib/counter_model/{m}`\n" for m in ("__init__.py", "adapter.py", "agy.py", "claude.py", "codex.py")],
    ]
    (bundle / "PROVENANCE.md").write_text("".join(prov_lines))

    home_bundle = tmp_path / "home-bundle"
    home_bundle.mkdir()
    env_b = dict(os.environ, HOME=str(home_bundle))
    r2 = subprocess.run(
        [str(bundle / "scripts" / "flow-helpers-install.sh")],
        cwd=tmp_path, env=env_b, text=True, capture_output=True,
    )
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "FLOW_HELPERS_MANIFEST: verified" in r2.stdout
    installed_cr = home_bundle / ".claude" / "scripts" / "claude-run.py"
    assert installed_cr.is_file()
    assert (home_bundle / ".claude" / "scripts" / "counter-model-receipt.py").is_file()
    assert (home_bundle / ".claude" / "lib" / "claude_run.py").is_file()
    assert (home_bundle / ".claude" / "lib" / "counter_model" / "claude.py").is_file()

    # Execute BOTH ask and code-review directly from the isolated installed bundle.
    fake_dir = tmp_path / "bundle-fake"
    fake_dir.mkdir()
    fake = make_fake(fake_dir, actions=[{"tool": "Read"}], response=REVIEW_FINDINGS_ANSWER)
    run_env = _fake_path_env(fake)
    ask_out = tmp_path / "bundle-ask.json"
    r_ask = subprocess.run(
        [sys.executable, str(installed_cr), "ask", "--root", str(repo), "--output", str(ask_out)],
        input="From bundle?\n", cwd=tmp_path, env=run_env, text=True, capture_output=True, check=False,
    )
    assert r_ask.returncode == 0, r_ask.stdout + r_ask.stderr
    rev_out = tmp_path / "bundle-review.json"
    r_rev = subprocess.run(
        [
            sys.executable, str(installed_cr), "code-review",
            "--root", str(repo), "--base", "base", "--output", str(rev_out),
        ],
        input="Review from bundle.\n", cwd=tmp_path, env=run_env, text=True, capture_output=True, check=False,
    )
    assert r_rev.returncode == 0, r_rev.stdout + r_rev.stderr

    # Tampering with lib/claude_run.py must fail BOTH --check and install with exit 5.
    (bundle / "lib" / "claude_run.py").write_bytes(
        (bundle / "lib" / "claude_run.py").read_bytes() + b"\n# tampered\n"
    )
    r_tamper_chk = subprocess.run(
        [str(bundle / "scripts" / "flow-helpers-install.sh"), "--check"],
        cwd=tmp_path, env=env_b, text=True, capture_output=True,
    )
    assert r_tamper_chk.returncode == 5, r_tamper_chk.stdout + r_tamper_chk.stderr
    assert "FLOW_HELPERS: tampered" in r_tamper_chk.stdout
    assert "FLOW_HELPERS_MANIFEST: mismatch" in r_tamper_chk.stdout


def test_source_observation_catches_mode_dir_untracked_and_git_metadata_writes(repo, tmp_path):
    """P1-F5 (#2061): tracked file mode, dir mode and untracked content writes must all be
    refused by checkout observation. (.git/description, also here before #2227, is
    released by design B: git never reads it; see the released case below.)"""
    untracked = repo / "existing-untracked.txt"
    untracked.write_text("before\n")
    (repo / "a.txt").chmod(0o644)
    (repo / "pkg").chmod(0o755)

    mutations = [
        ("file-mode", {"mutate_path": str(repo / "a.txt"), "mutate_chmod": 0o600}),
        ("dir-mode", {"mutate_path": str(repo / "pkg"), "mutate_chmod": 0o700}),
        ("untracked-content", {"mutate_path": str(untracked), "mutate_text": "AFTER\n"}),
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
                {
                    **ASST_OK,
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "content": [{"type": "text", "text": ["not-a-string"]}],
                    },
                },
                RES_OK,
            ),
            "malformed payload",
        ),
        (
            _stream(
                INIT,
                {
                    **ASST_OK,
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "content": [{"type": "tool_use", "id": "u1", "name": "Read", "input": {}}],
                    },
                },
                {
                    "type": "user",
                    "session_id": "11111111-2222-3333-4444-555555555555",
                    "message": {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": "u1", "is_error": "false", "content": "ok"}
                        ],
                    },
                },
                RES_OK,
            ),
            "invalid boolean is_error",
        ),
        (
            _stream(
                INIT,
                {
                    **ASST_OK,
                    "message": {
                        "role": "assistant",
                        "model": "claude-unknown",
                        "content": [{"type": "text", "text": "x"}],
                    },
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
        "malformed-text-block",
        "missing-tool-result-is-error",
        "placeholder-claude-unknown",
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


# --------------------------------------------------------------------------- #
# Pass 3 regression tests (P2-F1..P2-F11)
# --------------------------------------------------------------------------- #


def test_code_review_accepts_clean_review_verdict(repo, tmp_path):
    """P2-F1 (#2061): clean review ('None - no defects found.') must be accepted."""
    clean_answer = "## Findings\n\nNone - no defects found.\n"
    fake = make_fake(tmp_path, actions=[{"tool": "Read"}], response=clean_answer)
    res = claude_run.run(plan(repo, fake, command="code-review", text="review clean"), ENV)
    assert res.packet["provenance"] == "session-persisted"
    assert res.packet["answer"] == clean_answer


def test_incomplete_stdin_prompt_delivery_refuses_even_on_exit_0(repo, tmp_path):
    """P2-F2 (#2061): closing child stdin before receiving full prompt refuses even if exit 0."""
    big_file = repo / "pkg" / "huge.py"
    big_file.write_text("".join(f"Y_{i:05d} = {i}  # {'b' * 60}\n" for i in range(3200)))
    _git(repo, "add", "pkg/huge.py")
    _git(repo, "commit", "-qm", "huge diff")
    fake = make_fake(
        tmp_path,
        actions=[],
        response=REVIEW_FINDINGS_ANSWER,
        close_stdin_immediately=True,
    )
    with pytest.raises(claude_run.Refused, match="full stdin prompt"):
        claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)


@pytest.mark.parametrize(
    "tamper",
    [
        {"drop_patch": True},
        {"swap_report": "## Findings\n\nNone - no defects found.\n"},
    ],
    ids=["missing-patch-frame", "swapped-report"],
)
def test_persisted_review_session_verifies_patch_and_report_agreement(repo, tmp_path, tamper):
    """P2-F3 (#2061): missing <cpp-review-patch> or disagreed persisted report refuses."""
    fake = make_fake(
        tmp_path,
        actions=[{"tool": "Read"}],
        response=REVIEW_FINDINGS_ANSWER,
        tamper_transcript=tamper,
    )
    with pytest.raises(claude_run.Refused, match="persisted code-review transcript"):
        claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)


def test_source_observation_fails_closed_on_unreadable_empty_dir_alternates_and_worktree(repo, tmp_path):
    """P2-F4 (#2061): empty non-ignored dir mode change, same-length .git/objects/info/alternates
    edit, and linked worktree .git pointer edit."""
    # 1. Empty non-ignored directory mode change is detected (independent of umask).
    empty_dir = repo / "empty_dir"
    empty_dir.mkdir()
    empty_dir.chmod(0o755)
    assert (empty_dir.stat().st_mode & 0o777) == 0o755
    c1 = tmp_path / "empty-dir"
    c1.mkdir()
    fake1 = make_fake(c1, mutate_path=str(empty_dir), mutate_chmod=0o700)
    try:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(repo, fake1), ENV)
    finally:
        empty_dir.chmod(0o755)
        empty_dir.rmdir()

    # 3. Same-length edit to .git/objects/info/alternates is detected.
    alt = repo / ".git" / "objects" / "info" / "alternates"
    alt.parent.mkdir(parents=True, exist_ok=True)
    alt.write_text("/tmp/aaa\n")
    c2 = tmp_path / "alternates"
    c2.mkdir()
    fake2 = make_fake(c2, mutate_path=str(alt), mutate_text="/tmp/bbb\n")
    try:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(repo, fake2), ENV)
    finally:
        alt.unlink(missing_ok=True)

    # 4. Linked worktree .git pointer file edit is detected.
    wt = tmp_path / "linked-wt"
    _git(repo, "worktree", "add", "-q", "-b", "wt-ptr-test", str(wt))
    git_ptr = wt / ".git"
    orig_ptr = git_ptr.read_text()
    c3 = tmp_path / "wt-ptr"
    c3.mkdir()
    fake3 = make_fake(c3, mutate_path=str(git_ptr), mutate_text=orig_ptr + "\n")
    try:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(wt, fake3), ENV)
    finally:
        git_ptr.write_text(orig_ptr)


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root reads mode-0200 paths, so the unreadable state cannot be built",
)
def test_source_observation_fails_closed_on_mode_0200_unreadable_untracked_file(repo):
    """P2-F4 (#2061): mode-0200 unreadable untracked file fails closed."""
    unreadable = repo / "secret-0200.txt"
    unreadable.write_text("before\n")
    unreadable.chmod(0o200)
    try:
        with pytest.raises(claude_run.Refused, match="unreadable"):
            claude_run.source_fingerprint(repo)
    finally:
        unreadable.chmod(0o644)
        unreadable.unlink()


@pytest.mark.parametrize(
    "raw_lines",
    [
        ["123"],
        ["[" * 1500 + "]" * 1500],
        [
            '{"type":"assistant","message":{"role":"assistant","model":"claude-sonnet-4-6",'
            '"model":"PLANTED_RAW_MODEL_LEAK","content":[{"type":"text","text":"x"}]}}'
        ],
    ],
    ids=["non-object-line", "deep-nested", "duplicate-model-key"],
)
def test_malformed_persisted_transcripts_fail_closed_with_fixed_diagnostic(repo, tmp_path, raw_lines):
    """P2-F6 (#2061): malformed/deep/duplicate-key persisted JSONL refuses cleanly without raw echo."""
    fake = make_fake(
        tmp_path,
        actions=[{"tool": "Read"}],
        response=REVIEW_FINDINGS_ANSWER,
        tamper_transcript={"raw_lines": raw_lines},
    )
    with pytest.raises(claude_run.Refused) as exc_info:
        claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)
    msg = str(exc_info.value)
    assert "code-review session transcript could not be verified for provenance" in msg
    assert "PLANTED_RAW_MODEL_LEAK" not in msg


def test_claude_run_manifest_sha256_matches_tracked_module():
    """P2-F7 (#2061): tracked lib/claude_run.MANIFEST.sha256 stays in sync with lib/claude_run.py."""
    import hashlib

    manifest = ROOT / "lib" / "claude_run.MANIFEST.sha256"
    assert manifest.is_file()
    rows = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, name = line.split()
        rows[name] = digest
    assert list(rows) == ["claude_run.py"]
    actual = hashlib.sha256((ROOT / "lib" / "claude_run.py").read_bytes()).hexdigest()
    assert rows["claude_run.py"] == actual


@pytest.mark.parametrize(
    "bad_tools",
    [
        [{"name": "Read", "state": "DONE", "step": 0}, {"name": "Glob", "state": "DONE", "step": 0}],
        [{"name": "Read", "state": "DONE", "step": 88}],
    ],
    ids=["duplicate-step", "non-contiguous-step"],
)
def test_validate_packet_rejects_duplicate_or_non_contiguous_tool_steps(bad_tools):
    """P2-F8 (#2061): packet tool steps must be unique and contiguous 0..N-1."""
    pkt = {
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
        "tools": bad_tools,
        "source": {"root": "/tmp/r", "head": "a" * 40, "base": None, "patch_sha256": None, "omitted": []},
    }
    with pytest.raises(claude_run.Refused, match="contiguous"):
        claude_run.validate_packet(pkt)


@pytest.mark.skipif(shutil.which("git") is None, reason="run-case.py builds its fixture repo with git")
@pytest.mark.parametrize(
    ("mutation", "verdict"),
    [("intact", "GOOD"), ("retyped-system", "ERROR"), ("removed", "ERROR")],
)
def test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames(tmp_path, mutation, verdict):
    """#2105 pass 3: the positive rate-limit case is GOOD only when a frame was emitted AS
    rate_limit_event; the same case with its frame retyped to system or removed is ERROR."""
    run_case = ROOT / "controls" / "claude-run" / "run-case.py"
    source = ROOT / "controls" / "claude-run" / "cases" / "good-rate-limit-event" / "case.fixture"
    case = json.loads(source.read_text())
    assert case["expect_rate_limit_events"] == 1 and len(case["scenario"]["rate_limit_events"]) == 1
    if mutation == "retyped-system":
        case["scenario"]["rate_limit_events"][0]["type"] = "system"
    elif mutation == "removed":
        case["scenario"]["rate_limit_events"] = []
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    (case_dir / "case.fixture").write_text(json.dumps(case))
    res = subprocess.run(  # binary-guard: allow skipif guards git; the runner is sys.executable
        [sys.executable, "-O", str(run_case), str(case_dir), str(ROOT / "scripts" / "claude-run.py")],
        cwd=ROOT, text=True, capture_output=True,
        env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False, timeout=120,
    )
    assert f"CLAUDE_RUN_CONTROL: {verdict}" in res.stdout, res.stdout + res.stderr[-1000:]


@pytest.mark.parametrize("tamper_field", ["source_root", "network_true"])
def test_control_runner_good_pins_source_root_command_and_network(tmp_path, tamper_field):
    """P2-F9 & P3-F6 (#2061): baseline fixture returns GOOD; altered source.root or network=True returns ERROR."""
    run_case = ROOT / "controls" / "claude-run" / "run-case.py"
    good_case = ROOT / "controls" / "claude-run" / "cases" / "good"
    layers_literal = repr(sorted(claude_run.ALL_LAYERS))

    def _write_gate(path: Path, *, tamper: str | None) -> None:
        path.write_text(
            "import argparse, json, subprocess\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('cmd'); p.add_argument('--root'); p.add_argument('--output')\n"
            "args, _ = p.parse_known_args()\n"
            "head = subprocess.check_output(['git', '-C', args.root, 'rev-parse', 'HEAD'], text=True).strip()\n"
            "pkt = {\n"
            "    'schema': 'claude-run/1', 'command': 'ask', 'cli_version': '2.1.322',\n"
            "    'session_id': '11111111-2222-3333-4444-555555555555', 'claude_projects_dir': None,\n"
            "    'model': 'claude/claude-sonnet-4-6', 'provenance': 'stream-verified',\n"
            f"    'network': {tamper == 'network_true'!r},\n"
            f"    'read_only_layers': {layers_literal},\n"
            "    'answer': 'CLAUDE-ANSWER', 'tools': [{'name': 'Read', 'state': 'DONE', 'step': 0}],\n"
            "    'source': {\n"
            f"        'root': {'/tmp/wrong-root' if tamper == 'source_root' else ''!r} or args.root,\n"
            "        'head': head, 'base': None, 'patch_sha256': None, 'omitted': [],\n"
            "    },\n"
            "}\n"
            "with open(args.output, 'w') as f: json.dump(pkt, f)\n"
        )

    baseline_gate = tmp_path / f"baseline-{tamper_field}.py"
    _write_gate(baseline_gate, tamper=None)
    base_res = subprocess.run(
        [sys.executable, "-O", str(run_case), str(good_case), str(baseline_gate)],
        cwd=ROOT, text=True, capture_output=True,
        env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert base_res.returncode == 0 and "CLAUDE_RUN_CONTROL: GOOD" in base_res.stdout

    tampered_gate = tmp_path / f"tamper-{tamper_field}.py"
    _write_gate(tampered_gate, tamper=tamper_field)
    res = subprocess.run(
        [sys.executable, "-O", str(run_case), str(good_case), str(tampered_gate)],
        cwd=ROOT, text=True, capture_output=True,
        env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "CLAUDE_RUN_CONTROL: ERROR" in res.stdout


@pytest.mark.parametrize(
    "auth_stdout",
    [
        '{"loggedIn": true, "extra": NaN}',
        '{"loggedIn": true, "extra": Infinity}',
        '{"loggedIn": true, "loginExpiresAt": "2099-01-01X12:34:56Z"}',
        '{"loggedIn": true, "loginExpiresAt": "2099-01-01T12:34:56+00:90"}',
        '{"loggedIn": true, "loginExpiresAt": "2099-01-01T12:34:56+25:00"}',
    ],
    ids=["nan-constant", "infinity-constant", "bad-expiry-separator", "bad-tz-minutes", "bad-tz-hours"],
)
def test_strict_auth_json_rejects_nan_infinity_and_bad_expiry_separator(repo, tmp_path, auth_stdout):
    """P2-F10 & P3-F8 (#2061): reject NaN/Infinity, bad separators, and invalid RFC3339 tz offsets."""
    fake = make_fake(tmp_path, auth_exit=0, auth_stdout=auth_stdout)
    with pytest.raises(claude_run.Refused):
        claude_run.run(plan(repo, fake), ENV)
    assert not (fake.parent / "record.json").exists()


# --------------------------------------------------------------------------- #
# Pass 4 regression tests (P3-F1..P3-F8)
# --------------------------------------------------------------------------- #


def test_incomplete_stdin_refusal_still_discloses_observed_web_egress(repo, tmp_path):
    """P3-F1 (#2061): incomplete stdin refusal must still disclose WebSearch egress."""
    big_file = repo / "pkg" / "huge_egress.py"
    big_file.write_text("".join(f"Z_{i:05d} = {i}  # {'c' * 60}\n" for i in range(3200)))
    _git(repo, "add", "pkg/huge_egress.py")
    _git(repo, "commit", "-qm", "huge egress diff")
    fake = make_fake(
        tmp_path,
        actions=[{"tool": "WebSearch"}],
        honor_tools=False,
        response=REVIEW_FINDINGS_ANSWER,
        close_stdin_immediately=True,
    )
    with pytest.raises(claude_run.Refused) as exc_info:
        claude_run.run(plan(repo, fake, command="code-review", text="review"), ENV)
    assert exc_info.value.egress_disclosed is True
    assert "full stdin prompt" in str(exc_info.value)
    assert "EGRESS" in str(exc_info.value)


def test_persisted_transcript_enforces_exact_128_depth_limit_and_rejects_surrogate(repo, tmp_path):
    """P3-F2, P3-F5 & P4-F2 (#2061): complete valid transcript accepts depth 128, refuses 129 and unpaired surrogate."""
    head = _git(repo, "rev-parse", "HEAD").strip()
    base_plan = plan(repo, tmp_path / "placeholder", command="code-review", text="review")
    prompt_text, _ = claude_run.build_prompt(base_plan, head)
    user_line = json.dumps({"type": "user", "message": {"role": "user", "content": prompt_text}})

    def _nested_lists(depth: int) -> object:
        val: object = "leaf"
        for _ in range(depth):
            val = [val]
        return val

    # Exact depth 128: rec is depth 0, nested list chain reaches depth 128 -> ACCEPTED.
    asst_128 = json.dumps({
        "type": "assistant",
        "message": {
            "role": "assistant", "model": "claude-sonnet-4-6",
            "content": [{"type": "text", "text": REVIEW_FINDINGS_ANSWER}],
        },
        "nested": _nested_lists(128),
    })
    c_ok = tmp_path / "depth-128"
    c_ok.mkdir()
    fake_ok = make_fake(
        c_ok, actions=[{"tool": "Read"}], response=REVIEW_FINDINGS_ANSWER,
        tamper_transcript={"raw_lines": [user_line, asst_128]},
    )
    res_ok = claude_run.run(plan(repo, fake_ok, command="code-review", text="review"), ENV)
    assert res_ok.packet["answer"] == REVIEW_FINDINGS_ANSWER

    # Exact depth 129 on the SAME otherwise-valid transcript -> REFUSED by _exceeds_json_depth.
    asst_129 = json.dumps({
        "type": "assistant",
        "message": {
            "role": "assistant", "model": "claude-sonnet-4-6",
            "content": [{"type": "text", "text": REVIEW_FINDINGS_ANSWER}],
        },
        "nested": _nested_lists(129),
    })
    c_bad = tmp_path / "depth-129"
    c_bad.mkdir()
    fake_bad = make_fake(
        c_bad, actions=[{"tool": "Read"}], response=REVIEW_FINDINGS_ANSWER,
        tamper_transcript={"raw_lines": [user_line, asst_129]},
    )
    with pytest.raises(claude_run.Refused, match="code-review session transcript could not be verified"):
        claude_run.run(plan(repo, fake_bad, command="code-review", text="review"), ENV)

    surrogate_user = (
        '{"type":"user","message":{"role":"user","content":'
        '"<cpp-review-patch>\\n\\ud800\\n</cpp-review-patch>\\n"}}'
    )
    asst_line = json.dumps({
        "type": "assistant",
        "message": {
            "role": "assistant", "model": "claude-sonnet-4-6",
            "content": [{"type": "text", "text": REVIEW_FINDINGS_ANSWER}],
        },
    })
    c2 = tmp_path / "surrogate"
    c2.mkdir()
    fake2 = make_fake(
        c2, actions=[{"tool": "Read"}], response=REVIEW_FINDINGS_ANSWER,
        tamper_transcript={"raw_lines": [surrogate_user, asst_line]},
    )
    with pytest.raises(claude_run.Refused, match="code-review session transcript could not be verified"):
        claude_run.run(plan(repo, fake2, command="code-review", text="review"), ENV)


def test_source_fingerprint_prunes_unreadable_ignored_dir_and_initialized_submodule(repo, tmp_path):
    """P3-F3 (#2061): ignored unreadable dirs and initialized submodules are pruned before descent."""
    (repo / ".gitignore").write_text("ignored_secret_dir/\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignore dir")
    ign = repo / "ignored_secret_dir"
    ign.mkdir()
    (ign / "inner.txt").write_text("hidden\n")
    ign.chmod(0o000)

    sub_src = tmp_path / "sub-src"
    sub_src.mkdir()
    _git(sub_src, "init", "-q", "-b", "main")
    _git(sub_src, "config", "user.email", "t@example.invalid")
    _git(sub_src, "config", "user.name", "t")
    (sub_src / "m.txt").write_text("sub\n")
    _git(sub_src, "add", ".")
    _git(sub_src, "commit", "-qm", "sub init")
    subprocess.run(
        [
            "git", "-c", "protocol.file.allow=always", "-C", str(repo),
            "submodule", "add", "-q", str(sub_src), "vendor/sub",
        ],
        check=True, capture_output=True,
    )
    _git(repo, "commit", "-qm", "add submodule")
    sub_unreadable = repo / "vendor" / "sub" / "unreadable_dir"
    sub_unreadable.mkdir()
    sub_unreadable.chmod(0o000)

    try:
        fp = claude_run.source_fingerprint(repo)
        assert fp["head"]
    finally:
        ign.chmod(0o755)
        sub_unreadable.chmod(0o755)


def test_parse_stream_accepts_valid_input_text_user_block():
    """P3-F4 (#2061): valid user input_text blocks are validated as text, not tool_result."""
    raw = _stream(
        INIT,
        {
            "type": "user",
            "session_id": "11111111-2222-3333-4444-555555555555",
            "message": {"role": "user", "content": [{"type": "input_text", "text": "hello"}]},
        },
        ASST_OK,
        RES_OK,
    )
    facts = claude_run.parse_stream(raw)
    assert facts["model"] == "claude/claude-sonnet-4-6"


@pytest.mark.parametrize(("tool", "violates"), [("Read", False), ("Bash", True)])
def test_parse_stream_omitted_tool_result_is_error_defaults_to_done(tool, violates):
    """#2105: live claude 2.1.322 omits is_error on successful tool_result blocks; defaults to DONE.

    The parser's own output feeds stream_violations, so an omitted flag on a
    disallowed tool must still read as a completed (violating) call.
    """
    raw = _stream(
        INIT,
        {
            **ASST_OK,
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [{"type": "tool_use", "id": "u1", "name": tool, "input": {}}],
            },
        },
        {
            "type": "user",
            "session_id": "11111111-2222-3333-4444-555555555555",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "u1", "content": "ok"}],
            },
        },
        ASST_OK,
        RES_OK,
    )
    facts = claude_run.parse_stream(raw)
    assert facts["tools"] == [{"name": tool, "state": "DONE", "step": 0}]
    assert bool(claude_run.stream_violations(facts["tools"], allow_network=False)) is violates


def test_parse_stream_accepts_valid_rate_limit_event():
    """#2105: live claude 2.1.322 emits rate_limit_event before result; accept valid schema."""
    raw = _stream(
        INIT,
        ASST_OK,
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "allowed", "resetsAt": 1799999999, "rateLimitType": "five_hour",
                "overageStatus": "rejected", "overageDisabledReason": "org_level_disabled",
                "isUsingOverage": False,
                "unifiedWindows": {"seven_day": {"utilization": 0.25, "resetsAt": 1799999999, "status": "allowed"}},
            },
            "session_id": "11111111-2222-3333-4444-555555555555",
            "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        },
        RES_OK,
    )
    facts = claude_run.parse_stream(raw)
    assert facts["model"] == "claude/claude-sonnet-4-6"
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"


@pytest.mark.parametrize(
    ("bad_event", "secret_marker"),
    [
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "RL-SECRET-MISMATCH"},
                "session_id": "99999999-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-MISMATCH",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": "RL-SECRET-NON-DICT",
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-NON-DICT",
        ),
        (
            {
                "type": "rate_limit_event",
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            None,
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "RL-SECRET-BAD-UUID"},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "",
            },
            "RL-SECRET-BAD-UUID",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "RL-SECRET-TOOL"},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash"}]},
            },
            "RL-SECRET-TOOL",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "RL-SECRET-EXTRA"},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "content": [{"type": "text", "text": "smuggled"}],
            },
            "RL-SECRET-EXTRA",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "RL-SECRET-NO-UUID"},
                "session_id": "11111111-2222-3333-4444-555555555555",
            },
            "RL-SECRET-NO-UUID",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"content": [{"type": "text", "text": "RL-SECRET-NESTED-CONTENT"}]},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-NESTED-CONTENT",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "allowed", "unifiedWindows": {"w": {
                    "message": {"role": "assistant", "content": "RL-SECRET-NESTED-TOOL"}}}},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-NESTED-TOOL",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "allowed", "windows": ["RL-SECRET-LIST"]},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-LIST",
        ),
        (
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"a": {"b": {"c": {"status": "RL-SECRET-TOO-DEEP"}}}},
                "session_id": "11111111-2222-3333-4444-555555555555",
                "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            "RL-SECRET-TOO-DEEP",
        ),
    ],
)
def test_parse_stream_handles_malformed_or_smuggled_rate_limit_event(capfd, bad_event, secret_marker):
    """#2105, revised by #2220: a frame missing a REQUIRED key (a dict rate_limit_info, a
    non-empty uuid) still fails closed; payload-shaped drift inside it is accepted with a
    stderr warning. Neither path echoes the raw info."""
    raw = _stream(INIT, ASST_OK, bad_event, RES_OK)
    uuid_value = bad_event.get("uuid")
    required_present = (isinstance(bad_event.get("rate_limit_info"), dict)
                        and isinstance(uuid_value, str) and bool(uuid_value.strip())
                        and bad_event.get("session_id") == INIT["session_id"])
    if required_present:
        msg = _drift(capfd, raw)
    else:
        with pytest.raises(claude_run.Refused) as exc:
            claude_run.parse_stream(raw)
        msg = str(exc.value)
    if secret_marker is not None:
        assert secret_marker not in msg


def _drift(capfd, raw: str) -> str:
    """#2220: parse a stream whose rate_limit_event drifted; it must be ACCEPTED, with every
    stderr line a CLAUDE_RUN_WARNING and nothing on stdout. Returns the warnings, one line."""
    capfd.readouterr()
    facts = claude_run.parse_stream(raw)
    out, err = capfd.readouterr()
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"
    assert out == "", out
    # Ignored metadata must not reach the answer, tools or any other fact (#2220 Codex
    # pass 1): the same stream without the rate_limit_event yields identical facts.
    clean = "".join(line + "\n" for line in raw.splitlines()
                    if not line.strip() or json.loads(line).get("type") != "rate_limit_event")
    assert clean != raw, "precondition: the stream carried a rate_limit_event"
    clean_facts = claude_run.parse_stream(clean)
    clean_out, clean_err = capfd.readouterr()
    assert (clean_out, clean_err) == ("", ""), "the clean twin must be silent (#2220 pass 2)"
    assert facts == clean_facts
    lines = err.splitlines()
    assert lines and all(line.startswith("CLAUDE_RUN_WARNING: ") for line in lines), err
    # One event, one diagnosis: a duplicated line is a defect, not more evidence (pass 2).
    assert len(lines) == len(set(lines)), lines
    return " | ".join(lines)


def _silent(capfd, raw: str) -> dict:
    """#2220 Codex pass 2: a VALID stream parses with nothing on stdout or stderr."""
    capfd.readouterr()
    facts = claude_run.parse_stream(raw)
    assert capfd.readouterr() == ("", ""), "a valid stream must not warn"
    return facts


def _rate_limit_stream(info):
    return _stream(INIT, ASST_OK, {
        "type": "rate_limit_event", "rate_limit_info": info,
        "session_id": "11111111-2222-3333-4444-555555555555",
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    }, RES_OK)


@pytest.mark.parametrize(
    "info",
    [
        {"status": "allowed", "content": "RL-SECRET-CONTENT"},
        {"status": "allowed", "thinking": "RL-SECRET-THINKING"},
        {"status": "allowed", "data": "RL-SECRET-DATA"},
        {"status": "allowed", "unreviewedField": "RL-SECRET-UNNAMED"},
        {"status": "allowed", "unifiedWindows": {"w": {"tool_result": "RL-SECRET-NESTED"}}},
        {"status": "RL-SECRET text with spaces"},
        {"status": "allowed", "RL-SECRET key": 1},
    ],
)
def test_rate_limit_info_warns_on_text_outside_named_status_keys(capfd, info):
    """#2105 pass 2: each case is otherwise valid metadata, so only the shape allowlist can refuse it."""
    msg = _drift(capfd, _rate_limit_stream(info))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg
    assert "RL-SECRET" not in msg


def test_parse_stream_refuses_an_unknown_event_type():
    """#2105 pass 3 red case: widening the allow-list to rate_limit_event admits nothing else."""
    raw = _stream(INIT, ASST_OK, {"type": "unknown_event", "session_id": "11111111-2222-3333-4444-555555555555"},
                  RES_OK)
    with pytest.raises(claude_run.Refused, match="unrecognised event"):
        claude_run.parse_stream(raw)


def test_parse_stream_refuses_a_whitespace_rate_limit_uuid():
    raw = _stream(INIT, ASST_OK, {
        "type": "rate_limit_event", "rate_limit_info": {"status": "allowed"},
        "session_id": "11111111-2222-3333-4444-555555555555", "uuid": "   ",
    }, RES_OK)
    with pytest.raises(claude_run.Refused, match="malformed uuid"):
        claude_run.parse_stream(raw)


def test_rate_limit_info_nests_silently_only_under_the_named_window_container(capfd):
    """#2105 pass 3/4: the same token leaf is accepted one window deep under unifiedWindows and
    refused one level deeper, so only the window shape separates the two."""
    _silent(capfd, _rate_limit_stream({"unifiedWindows": {"w": {"status": "allowed"}}}))
    msg = _drift(capfd, _rate_limit_stream({"unifiedWindows": {"w": {"x": {"status": "allowed"}}}}))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg


@pytest.mark.parametrize("info", [
    {"tool_result": {"content": {"status": "RL-SECRET"}}},
    {"message": {"content": {"status": "RL-SECRET"}}},
    {"a": {"b": {"status": "allowed"}}},
    {"unifiedWindows": {"w": {"status": "allowed"}}, "windows": {"w": {"status": "allowed"}}},
    {"unifiedWindows": {"w": "allowed"}},
], ids=["tool-result-container", "message-container", "unnamed-container", "second-container",
        "window-not-a-dict"])
def test_rate_limit_info_warns_on_containers_outside_the_window_allowlist(capfd, info):
    """#2105 pass 4 MEDIUM: an otherwise valid status token inside a payload-shaped container is
    refused, because only unifiedWindows.<window> may nest - no reserved key is named."""
    msg = _drift(capfd, _rate_limit_stream(info))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg


def test_rate_limit_info_accepts_the_live_2_1_322_shape():
    """The shape recorded from a live claude 2.1.322 run (types only; values are fixture tokens)."""
    info = {"status": "allowed", "resetsAt": 1700000000, "rateLimitType": "seven_day",
            "overageStatus": "rejected", "overageDisabledReason": "org_level_disabled",
            "isUsingOverage": False,
            "unifiedWindows": {"seven_day": {"utilization": 0.42, "resetsAt": 1700000000, "status": "allowed"}}}
    facts = claude_run.parse_stream(_rate_limit_stream(info))
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"


def test_rate_limit_info_tolerates_new_numeric_and_boolean_fields():
    """A CLI that adds a counter or flag is not refused; only text is held to the status keys."""
    info = {"status": "allowed", "newCounter": 3, "newRatio": 0.5, "newFlag": True, "newNull": None,
            "unifiedWindows": {"one_day": {"utilization": 0.1, "status": "allowed_warning"}}}
    facts = claude_run.parse_stream(_rate_limit_stream(info))
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"


def test_rate_limit_event_accepts_the_live_2_1_356_shape():
    """#2205: live claude 2.1.356 adds top-level written_at (RFC3339) and rate_limit_info.usageScopes."""
    raw = _stream(
        INIT,
        ASST_OK,
        {
            "type": "rate_limit_event",
            "written_at": "2026-12-23T07:35:00.123456Z",
            "rate_limit_info": {
                "status": "allowed",
                "resetsAt": 1700000000,
                "rateLimitType": "seven_day",
                "overageStatus": "rejected",
                "overageDisabledReason": "org_level_disabled",
                "isUsingOverage": False,
                "unifiedWindows": {
                    "seven_day": {"utilization": 0.42, "resetsAt": 1700000000, "status": "allowed"},
                },
                "usageScopes": {
                    "others": {
                        "264d05e766ec": {"at_limit": False, "resets_at": 1700000000, "utilization": 0},
                        "abcdef012345": {"at_limit": True, "resets_at": 1700003600, "utilization": 0.5},
                    },
                },
            },
            "session_id": "11111111-2222-3333-4444-555555555555",
            "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        },
        RES_OK,
    )
    facts = claude_run.parse_stream(raw)
    assert facts["model"] == "claude/claude-sonnet-4-6"
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"


def test_code_review_prompt_requires_literal_brackets_the_receipt_parser_reads(repo, tmp_path):
    """#2205 bonus fix: the code-review prompt tells Claude to keep the literal
    square brackets around the severity label. The reader is
    counter-model-receipt.py's parser: `### [MEDIUM] ...` is a finding, while
    `### MEDIUM ...` (the shape a live 2.1.356 review produced) is a
    format-mismatch that cannot be receipted."""
    head = _git(repo, "rev-parse", "HEAD").strip()
    prompt_text, _ = claude_run.build_prompt(plan(repo, tmp_path / "placeholder", command="code-review",
                                                  text="review"), head)
    instruction = "keep the literal square brackets"
    assert instruction in prompt_text, "the instruction must reach the prompt Claude receives"
    assert "`### [MEDIUM] short summary`" in prompt_text and "never `### MEDIUM`" in prompt_text

    def parse(heading: str) -> subprocess.CompletedProcess[str]:
        answer = tmp_path / f"answer-{len(heading)}.md"
        answer.write_text(f"## Findings\n\n{heading}\n- Location: `pkg/mod.py:1`\n", encoding="utf-8")
        return subprocess.run([sys.executable, str(RECEIPT), "parse", str(answer)],
                              text=True, capture_output=True, check=False)

    bracketed = parse("### [MEDIUM] short summary")
    assert bracketed.returncode == 0 and "COUNTER_MODEL_REVIEW: findings" in bracketed.stdout, bracketed.stdout
    bare = parse("### MEDIUM short summary")
    assert "COUNTER_MODEL_REVIEW: format-mismatch" in bare.stdout, \
        "precondition: the shape the instruction forbids is one the parser refuses"


def test_rate_limit_info_accepts_null_containers():
    """Null unifiedWindows / usageScopes stay accepted (availability: no windows/scopes reported)."""
    facts = claude_run.parse_stream(
        _rate_limit_stream({"status": "allowed", "unifiedWindows": None, "usageScopes": None})
    )
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"


@pytest.mark.parametrize(
    ("extra_fields", "expected_names", "forbidden"),
    [
        ({"extra_field": "RL-SECRET-VAL"}, "extra_field", "RL-SECRET-VAL"),
        ({"zeta_key": 1, "alpha_key": "RL-SECRET-VAL"}, "alpha_key, zeta_key", "RL-SECRET-VAL"),
        ({"RL-SECRET bad key\nline2": "RL-SECRET-VAL"}, "<unrecognised>", "RL-SECRET"),
        ({"a" * 65: "RL-SECRET-VAL"}, "<unrecognised>", "RL-SECRET-VAL"),
    ],
    ids=["single-safe-key", "multiple-safe-keys-sorted", "unsafe-key-collapsed", "oversized-key-collapsed"],
)
def test_rate_limit_event_warns_on_unexpected_top_level_keys_with_sanitized_names(
    capfd, extra_fields, expected_names, forbidden,
):
    """#2205: unexpected top-level keys are named through _safe_display_token without echoing values."""
    event = {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "allowed"},
        "session_id": "11111111-2222-3333-4444-555555555555",
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        **extra_fields,
    }
    msg = _drift(capfd, _stream(INIT, ASST_OK, event, RES_OK))
    assert "claude rate_limit_event carries unrecognised fields (ignored):" in msg
    assert expected_names in msg
    assert forbidden not in msg
    assert "\n" not in msg


def _live_2_1_356_event(**extra: object) -> dict[str, object]:
    """The complete accepted 2.1.356 event, so a drift case differs from it by one key."""
    return {
        "type": "rate_limit_event",
        "written_at": "2026-12-23T07:35:00.123456Z",
        "rate_limit_info": {
            "status": "allowed",
            "unifiedWindows": {"seven_day": {"utilization": 0.42, "resetsAt": 1700000000, "status": "allowed"}},
            "usageScopes": {"others": {"264d05e766ec": {"at_limit": False, "resets_at": 1700000000,
                                                        "utilization": 0}}},
        },
        "session_id": "11111111-2222-3333-4444-555555555555",
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        **extra,
    }


def test_an_unexpected_key_on_the_complete_2_1_356_event_still_warns(capfd):
    """Codex pass 1 (#2205): drift is refused even when written_at and usageScopes are present,
    so a regression that relaxes the allowlist whenever the new fields appear is caught."""
    genuine = claude_run.parse_stream(_stream(INIT, ASST_OK, _live_2_1_356_event(), RES_OK))
    assert genuine["session_id"] == "11111111-2222-3333-4444-555555555555", \
        "precondition: the complete 2.1.356 event without the extra key is accepted"
    msg = _drift(capfd, _stream(INIT, ASST_OK, _live_2_1_356_event(extra_drift_key="RL-SECRET-VAL"),
                                        RES_OK))
    assert "claude rate_limit_event carries unrecognised fields (ignored): extra_drift_key" in msg
    assert "RL-SECRET" not in msg


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        ({"status": "allowed", "zetaBox": {}, "alphaBox": {}}, "unexpected containers: alphaBox, zetaBox"),
        ({"status": "allowed", "alphaBox": {}, "zetaBox": {}}, "unexpected containers: alphaBox, zetaBox"),
        ({"usageScopes": {"team": {}, "primary": {}}}, "unexpected usageScopes groups: primary, team"),
        ({"usageScopes": {"primary": {}, "team": {}, "others": {}}}, "unexpected usageScopes groups: primary, team"),
        ({"usageScopes": {"RL-SECRET a": {}, "RL-SECRET b": {}}}, "unexpected usageScopes group: <unrecognised>"),
    ],
    ids=["containers-reverse-order", "containers-forward-order", "groups", "groups-beside-a-valid-one",
         "unsafe-groups-collapse"],
)
def test_every_unexpected_nested_name_is_named_together(capfd, info, expected):
    """Codex pass 1 (#2205): one live run names every addition, sorted, whatever the
    order the CLI emitted them in - not only the first one met."""
    msg = _drift(capfd, _rate_limit_stream(info))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg and expected in msg, msg
    assert "RL-SECRET" not in msg


@pytest.mark.parametrize(
    "bad_written_at",
    [12345, None, True, {"ts": "2026-12-23T00:00:00Z"}, "", "   ", "2026-12-23", "RL-SECRET-NOT-RFC3339"],
    ids=["int", "null", "bool", "dict", "empty", "whitespace", "date-only", "non-rfc3339-secret"],
)
def test_rate_limit_event_warns_on_malformed_written_at(capfd, bad_written_at):
    """#2205: optional written_at must be a valid RFC3339 timestamp string when present."""
    event = {
        "type": "rate_limit_event",
        "written_at": bad_written_at,
        "rate_limit_info": {"status": "allowed"},
        "session_id": "11111111-2222-3333-4444-555555555555",
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    }
    msg = _drift(capfd, _stream(INIT, ASST_OK, event, RES_OK))
    assert "unrecognised written_at (ignored)" in msg
    assert "RL-SECRET" not in msg


@pytest.mark.parametrize(
    ("info", "expected_diag"),
    [
        ({"otherContainer": {"w": {"status": "allowed"}}}, "otherContainer"),
        ({"usageScopes": {"primary": {"264d05e766ec": {"at_limit": False}}}}, "primary"),
        ({"usageScopes": {"RL-SECRET bad group": {"264d05e766ec": {"at_limit": False}}}}, "<unrecognised>"),
        ({"unifiedWindows": 123}, "unifiedWindows"),
        ({"unifiedWindows": True}, "unifiedWindows"),
        ({"usageScopes": "RL-SECRET"}, None),
        ({"usageScopes": ["RL-SECRET"]}, None),
        ({"usageScopes": 123}, "usageScopes"),
        ({"usageScopes": True}, "usageScopes"),
        ({"usageScopes": {"others": "RL-SECRET"}}, None),
        ({"usageScopes": {"others": ["RL-SECRET"]}}, None),
        ({"usageScopes": {"others": {"": {"at_limit": False}}}}, None),
        ({"usageScopes": {"others": {"264D05E766EC": {"at_limit": False}}}}, None),
        ({"usageScopes": {"others": {"not-hex-id": {"at_limit": False}}}}, None),
        ({"usageScopes": {"others": {"RL-SECRET id": {"at_limit": False}}}}, None),
        ({"usageScopes": {"others": {"a" * 65: {"at_limit": False}}}}, None),
        ({"usageScopes": {"others": {"264d05e766ec": "RL-SECRET"}}}, None),
        ({"usageScopes": {"others": {"264d05e766ec": {"text": "RL-SECRET"}}}}, None),
        ({"usageScopes": {"others": {"264d05e766ec": {"items": ["RL-SECRET"]}}}}, None),
        ({"usageScopes": {"others": {"264d05e766ec": {"nested": {"at_limit": False}}}}}, None),
    ],
    ids=[
        "unknown-top-container",
        "unknown-scope-group",
        "unsafe-scope-group-name",
        "unifiedWindows-int",
        "unifiedWindows-bool",
        "usageScopes-str",
        "usageScopes-list",
        "usageScopes-int",
        "usageScopes-bool",
        "others-str",
        "others-list",
        "empty-scope-id",
        "uppercase-hex-scope-id",
        "non-hex-scope-id",
        "unsafe-scope-id",
        "oversized-hex-scope-id",
        "scope-entry-scalar",
        "scope-entry-smuggled-text",
        "scope-entry-smuggled-list",
        "scope-entry-nested-dict",
    ],
)
def test_rate_limit_info_usage_scopes_allowlist_warns(capfd, info, expected_diag):
    """#2205: usageScopes allows only others.<lowercase-hex-id>.<leaf>; invalid shapes refuse without leaking."""
    msg = _drift(capfd, _rate_limit_stream(info))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg
    if expected_diag is not None:
        assert expected_diag in msg
    assert "RL-SECRET" not in msg


def test_dot_git_fixture_file_does_not_hide_subdir_mode_change(repo, tmp_path):
    """P4-F1 (#2061): arbitrary .git fixture files do not prune directory observation.

    #2227 (rev 101): a real nested repository is no longer pruned either. Its
    working files are this checkout's, so they are walked and bound, and an
    unreadable directory inside one fails closed like any other.
    """
    fixture_dir = repo / "fixture_pkg"
    fixture_dir.mkdir()
    (fixture_dir / ".git").write_text("not a git repo\n")
    empty = fixture_dir / "empty"
    empty.mkdir()
    empty.chmod(0o755)
    assert stat.S_IMODE(empty.stat().st_mode) == 0o755

    # A fake gitdir pointer to a path outside the checkout, and a .git symlink, are
    # pointers git follows itself: they refuse by name before git's discovery runs
    # (#2227 rev 117 ruling 5, overruling "not nested, never a refusal").
    bogus_dir = repo / "bogus_gitdir"
    bogus_dir.mkdir()
    (bogus_dir / ".git").write_text("gitdir: /nonexistent/path/to/gitdir\n")
    with pytest.raises(claude_run.Refused, match="leads outside it: bogus_gitdir/.git"):
        claude_run.source_fingerprint(repo)
    shutil.rmtree(bogus_dir)
    sym_dir = repo / "symlink_dot_git"
    sym_dir.mkdir()
    (sym_dir / ".git").symlink_to(tmp_path / "not-a-gitdir")
    with pytest.raises(claude_run.Refused, match="leads outside it: symlink_dot_git/.git"):
        claude_run.source_fingerprint(repo)
    shutil.rmtree(sym_dir)

    # A real nested Git repo (with .git/HEAD) and a real gitdir: pointer file ARE pruned safely.
    nested_repo = repo / "real_nested_repo"
    nested_repo.mkdir()
    _git(nested_repo, "init", "-q", "-b", "main")
    nested_unreadable = nested_repo / "secret_dir"
    nested_unreadable.mkdir()
    nested_unreadable.chmod(0o755)  # explicit: mkdir's mode is masked by the umask (Codex #2227)

    nested_gitdir = repo / "real_gitdir_pointer"
    nested_gitdir.mkdir()
    (nested_gitdir / ".git").write_text(f"gitdir: {nested_repo / '.git'}\n")
    gitdir_unreadable = nested_gitdir / "secret_dir"
    gitdir_unreadable.mkdir()

    try:
        before = claude_run.source_fingerprint(repo)
        empty.chmod(0o700)
        after_fixture = claude_run.source_fingerprint(repo)
        assert after_fixture["files"] != before["files"]

        empty.chmod(0o755)

        # Bound now, not pruned: a mode change inside the real nested repository shows,
        nested_unreadable.chmod(0o700)
        assert stat.S_IMODE(nested_unreadable.stat().st_mode) == 0o700  # precondition: the mode moved
        assert claude_run.source_fingerprint(repo)["files"] != before["files"]
        # and an unreadable directory inside it fails closed (root reads it anyway).
        if os.geteuid() != 0:
            nested_unreadable.chmod(0o000)
            with pytest.raises(claude_run.Refused, match="unreadable"):
                claude_run.source_fingerprint(repo)
    finally:
        nested_unreadable.chmod(0o755)
        gitdir_unreadable.chmod(0o755)
        empty.chmod(0o755)


def test_invalid_git_boundaries_do_not_prune_and_unreadable_metadata_fails_closed(repo, tmp_path):
    """P5-F1 & P5-F2 (#2061): missing-space/trailing-space gitdir pointers and dummy HEAD-only dirs
    do not prune observation; unreadable .git/HEAD or pointer target fails closed before launch."""
    real_repo = tmp_path / "real-repo"
    real_repo.mkdir()
    _git(real_repo, "init", "-q", "-b", "main")
    real_gitdir = real_repo / ".git"

    # 1. Missing space in `gitdir:...`, trailing space in `gitdir: ... `, and dummy `.git/HEAD`-only dir
    #    must ALL be rejected as Git repo boundaries so subdirectory mode changes remain observable.
    cases: list[tuple[Path, Path]] = []

    no_space = repo / "no_space_gitdir"
    no_space.mkdir()
    (no_space / ".git").write_text(f"gitdir:{real_gitdir}\n")
    e1 = no_space / "empty"
    e1.mkdir()
    e1.chmod(0o755)
    cases.append((no_space, e1))

    # A trailing-space pointer names "<real_gitdir>   ", a path outside the checkout
    # that git itself would look up: it refuses by name (#2227 rev 117 ruling 5).
    trailing_space = repo / "trailing_space_gitdir"
    trailing_space.mkdir()
    (trailing_space / ".git").write_text(f"gitdir: {real_gitdir}   \n")
    with pytest.raises(claude_run.Refused, match="leads outside it: trailing_space_gitdir/.git"):
        claude_run.source_fingerprint(repo)
    shutil.rmtree(trailing_space)

    dummy_head_dir = repo / "dummy_head_only"
    (dummy_head_dir / ".git").mkdir(parents=True)
    (dummy_head_dir / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    e3 = dummy_head_dir / "empty"
    e3.mkdir()
    e3.chmod(0o755)
    cases.append((dummy_head_dir, e3))

    before = claude_run.source_fingerprint(repo)
    try:
        for _parent, sub in cases:
            assert stat.S_IMODE(sub.stat().st_mode) == 0o755
            sub.chmod(0o700)
            after = claude_run.source_fingerprint(repo)
            assert after["files"] != before["files"], f"mode change hidden under {_parent.name}"
            sub.chmod(0o755)
    finally:
        for _parent, sub in cases:
            sub.chmod(0o755)


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root reads mode-000 paths, so the unreadable state cannot be built",
)
def test_unreadable_git_boundary_metadata_fails_closed(repo, tmp_path):
    """P5-F2 (#2061): an unreadable nested .git/HEAD inside the checkout fails closed; an
    unreadable pointer target outside it means "not nested" (#2227 rev 109)."""
    dummy_head_dir = repo / "dummy_head_only"
    (dummy_head_dir / ".git").mkdir(parents=True)
    bad_head = dummy_head_dir / ".git" / "HEAD"
    bad_head.write_text("ref: refs/heads/main\n")
    bad_head.chmod(0o000)
    try:
        with pytest.raises(claude_run.Refused, match="unreadable"):
            claude_run.source_fingerprint(repo)
    finally:
        bad_head.chmod(0o644)

    # A .git FILE naming a directory outside the checkout refuses by name, whatever
    # its target's state (#2227 rev 117 ruling 5 overruled rev 109's "not nested"):
    # git follows the pointer itself. An unreadable target is never read, so the
    # refusal names the pointer, not "unreadable".
    target_parent = tmp_path / "unreadable-target-parent"
    target_dir = target_parent / "gitdir"
    target_dir.mkdir(parents=True)
    (target_dir / "HEAD").write_text("ref: refs/heads/main\n")
    ptr_dir = repo / "ptr_to_unreadable"
    ptr_dir.mkdir()
    (ptr_dir / ".git").write_text(f"gitdir: {target_dir}\n")
    for locked in (target_parent, target_dir / "HEAD"):
        locked.chmod(0o000)
        try:
            with pytest.raises(PermissionError):
                (target_dir / "HEAD").read_bytes()  # precondition: the target is unreadable
            with pytest.raises(claude_run.Refused, match="leads outside it: ptr_to_unreadable/.git") as caught:
                claude_run.source_fingerprint(repo)
            assert "contains an unreadable entry" not in str(caught.value)
        finally:
            locked.chmod(0o755 if locked.is_dir() else 0o644)


# Every key a live or plausible frame could carry, plus the allowed text keys themselves:
# a dict under ANY of them is refused, so only unifiedWindows may nest (#2105, orchestrator).
_NON_CONTAINER_KEYS = sorted({
    "status", "rateLimitType", "overageStatus", "overageDisabledReason", "resetsAt", "isUsingOverage",
    "content", "message", "tool_result", "tool_use", "thinking", "text", "data", "input", "result",
    "windows", "unified_windows", "UnifiedWindows", "unifiedwindows", "seven_day", "a", "x",
})


@pytest.mark.parametrize("key", _NON_CONTAINER_KEYS)
def test_rate_limit_info_warns_on_a_nested_container_under_any_other_key(capfd, key):
    """A nested container under any key except the named window container is refused, with an
    otherwise valid status token inside; the same shape under unifiedWindows is accepted."""
    assert key != "unifiedWindows", "precondition: the probed key is not the allowed container"
    nested = {key: {"w": {"status": "allowed"}}}
    msg = _drift(capfd, _rate_limit_stream(nested))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg
    claude_run.parse_stream(_rate_limit_stream({"unifiedWindows": {"w": {"status": "allowed"}}}))


@pytest.mark.parametrize(("refused", "accepted"), [
    ({"unifiedWindows": {"bad name": {"status": "allowed"}}},
     {"unifiedWindows": {"bad_name": {"status": "allowed"}}}),
    ({"unifiedWindows": {"seven_day": 1}},
     {"unifiedWindows": {"seven_day": {"utilization": 1}}}),
], ids=["invalid-window-name", "scalar-window"])
def test_rate_limit_window_names_and_window_objects_are_validated(capfd, refused, accepted):
    """#2105 final-head pass LOW: a window name must be an identifier and a window must be an
    object of leaves; each refusal has an accepted twin that differs only in that property."""
    msg = _drift(capfd, _rate_limit_stream(refused))
    assert "rate_limit_info has an unrecognised shape (ignored)" in msg
    claude_run.parse_stream(_rate_limit_stream(accepted))


# --- #2211: sibling worktrees must not refuse a review; owned changes still must ---

_HOOK_GIT_ENV = {
    "PATH": os.environ["PATH"],
    "LANG": "C.UTF-8",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "sibling",
    "GIT_AUTHOR_EMAIL": "sibling@example.invalid",
    "GIT_COMMITTER_NAME": "sibling",
    "GIT_COMMITTER_EMAIL": "sibling@example.invalid",
}

_HOOK_WRAPPER = """#!{python}
import json, os, subprocess, sys
argv = sys.argv[1:]
if argv != ["--version"] and argv[:2] != ["auth", "status"]:
    for step in json.loads(open({steps!r}).read()):
        if "write" in step:
            with open(step["write"], "w") as handle:
                handle.write(step["text"])
        elif "rmdir" in step:
            os.rmdir(step["rmdir"])
        elif "symlink" in step:
            os.symlink(step["to"], step["symlink"])
        elif "mkdir" in step:
            os.makedirs(step["mkdir"], exist_ok=True)
        elif "unlink" in step:
            os.unlink(step["unlink"])
        elif "retarget" in step:
            os.unlink(step["retarget"])
            os.symlink(step["to"], step["retarget"])
        else:
            subprocess.run(
                [{git!r}, "-C", step["cwd"], *step["git"]],
                check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env={env!r},
            )
    open({ran!r}, "w").close()
os.execv({fake!r}, [{fake!r}, *argv])
"""


def _mid_run_claude(tmp_path: Path, steps: list[dict[str, Any]]) -> tuple[Path, Path]:
    """A fake claude that performs ``steps`` while the review is running.

    The steps run only on the review invocation (not ``--version`` or
    ``auth status``), so they land between the before and after fingerprints.
    Returns the launcher and a marker that exists once every step succeeded.
    """
    fake = make_fake(tmp_path, actions=[{"tool": "Read"}])
    hook_dir = tmp_path / "midrun"
    hook_dir.mkdir()
    steps_file = hook_dir / "steps.json"
    steps_file.write_text(json.dumps(steps))
    ran = hook_dir / "ran"
    launcher = hook_dir / "claude"
    git = shutil.which("git")
    assert git is not None
    launcher.write_text(
        _HOOK_WRAPPER.format(
            python=sys.executable,
            steps=str(steps_file),
            git=git,
            env=_HOOK_GIT_ENV,
            ran=str(ran),
            fake=str(fake),
        )
    )
    launcher.chmod(0o755)
    return launcher, ran


def _git_step(cwd: Path, *args: str) -> dict[str, Any]:
    return {"cwd": str(cwd), "git": list(args)}


def _linked_pair(repo: Path, tmp_path: Path, own_branch: str = "mine") -> tuple[Path, Path]:
    """Two linked worktrees of ``repo``: the reviewed one and a sibling."""
    own = tmp_path / "own-wt"
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", own_branch, str(own))
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
    return own, sibling


def _common_dir(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))


def _sibling_work(sibling: Path) -> list[dict[str, Any]]:
    """Ordinary sibling activity: commit, push -u config, fetch-shaped ref move, gc."""
    return [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "config", "branch.sib.remote", "origin"),
        _git_step(sibling, "config", "branch.sib.merge", "refs/heads/sib"),
        _git_step(sibling, "update-ref", "refs/remotes/origin/main", "HEAD"),
        _git_step(sibling, "reflog", "expire", "--expire=now", "--all"),
        _git_step(sibling, "gc", "-q"),
    ]


def test_sibling_worktree_activity_during_a_review_is_accepted(repo, tmp_path):
    """#2211 T1: a sibling's commit, push -u config, fetch and gc do not refuse the run."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    own_reflog = common / "worktrees" / own.name / "logs" / "HEAD"
    reflog_before = own_reflog.read_bytes()
    assert (common / "refs" / "heads" / "mine").is_file(), "precondition: own branch ref is loose"

    launcher, ran = _mid_run_claude(tmp_path, _sibling_work(sibling))
    packet = claude_run.run(plan(own, launcher), ENV).packet

    assert ran.exists(), "precondition: every sibling step ran mid-review"
    assert not (common / "refs" / "heads" / "mine").exists(), (
        "precondition: the sibling's gc packed this worktree's own loose branch ref"
    )
    assert own_reflog.read_bytes() != reflog_before, (
        "precondition: the sibling's reflog expiry rewrote this worktree's own reflog"
    )
    assert _git(own, "config", "branch.sib.remote") == "origin"
    assert packet["answer"] == "CLAUDE-ANSWER"


#: #2211 security cases design B releases (#2227), each with the RELEASED entry
#: that states why. The rest of the matrix still refuses.
_B_RELEASED_SECURITY_CASES = {
    "shared-description": "bookkeeping",
    "rerere-record-written": "bookkeeping",
    "shared-branches-dir": "bookkeeping",
    "shared-remotes-dir": "bookkeeping",
    "sibling-commondir-redirect": "other worktrees",
    "sibling-config-worktree": "other worktrees",
    "sibling-commondir-deleted": "other worktrees",
    "commondir-leading-space": "other worktrees",
    "commondir-removed-behind-initializing-marker": "other worktrees",
    "sibling-rebase-todo": "other worktrees",
    "main-checkout-config-worktree": "other worktrees",
    "main-checkout-rebase-todo": "other worktrees",
    "main-config-worktree-include": "other worktrees",
    "sibling-branch-push-remote": "branch.<other>.*",
    "sibling-remote-redirected-to-a-path": "branch.<other>.*",
    "remote-override-removed": "branch.<other>.*",
    "remote-dot": "branch.<other>.*",
    "onbranch-include-hides-remote": "branch.<other>.*",
    "nested-onbranch-include-hides-remote": "branch.<other>.*",
    "unknown-common-dir-hooks": "unknown common-dir names",
    "uppercase-hooks-dir": "unknown common-dir names",
    "hooks-dir-named-like-info-refs-temp": "unknown common-dir names",
    "hooks-dir-named-like-a-lock": "unknown common-dir names",
}


@pytest.mark.parametrize(
    "case",
    [
        "own-tracked-file",
        "own-branch-moved-by-sibling",
        "own-index",
        "shared-hook",
        "shared-non-branch-config",
        "own-branch-config",
        "replace-ref",
        "replace-ref-then-packed",
        "shared-description",
        "sibling-commondir-redirect",
        "sibling-config-worktree",
        "main-checkout-config-worktree",
        "shallow-created-in-full-clone",
        "sibling-commondir-deleted",
        "rerere-record-written",
        "sibling-branch-push-remote",
        "included-shared-config",
        "unknown-common-dir-hooks",
        "shared-branches-dir",
        "shared-remotes-dir",
        "shared-info-exclude",
        "commondir-leading-space",
        "commondir-removed-behind-initializing-marker",
        "sibling-remote-redirected-to-a-path",
        "uppercase-hooks-dir",
        "sibling-rebase-todo",
        "main-checkout-rebase-todo",
        "remote-override-removed",
        "remote-dot",
        "own-config-worktree-include",
        "hooks-dir-named-like-info-refs-temp",
        "hooks-dir-named-like-a-lock",
        "onbranch-include-hides-remote",
        "main-config-worktree-include",
        "info-replaced-by-symlink",
        "configured-hooks-in-sibling-admin-dir",
        "shared-alternates",
        "nested-onbranch-include-hides-remote",
    ],
)
def test_owned_or_shared_security_changes_during_a_review_refuse_or_are_released(repo, tmp_path, case):
    """#2211 T2, re-judged under #2227 design B: what changes this checkout's next git
    command, or its own in-progress operation, refuses; another checkout's state and
    a later operation's bookkeeping are released by design, each under a named
    lib/source_fingerprint.RELEASED entry."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    # CI's staged git (scripts/ci-stage-git.py) ships no init templates, so a new
    # repository has no hooks/; the shared-hook case writes INTO it mid-review.
    # Create it before the review so the case measures the hook write itself.
    (common / "hooks").mkdir(exist_ok=True)
    assert (common / "hooks").is_dir()
    steps = {
        "own-tracked-file": [{"write": str(own / "a.txt"), "text": "edited mid-review\n"}],
        "own-branch-moved-by-sibling": [_git_step(sibling, "update-ref", "refs/heads/mine", "base")],
        "own-index": [_git_step(own, "update-index", "--chmod=+x", "a.txt")],
        "shared-hook": [{"write": str(common / "hooks" / "pre-commit"), "text": "#!/bin/sh\nexit 0\n"}],
        "shared-non-branch-config": [_git_step(sibling, "config", "core.hooksPath", "/nonexistent/hooks")],
        "own-branch-config": [_git_step(sibling, "config", "branch.mine.remote", "elsewhere")],
        "replace-ref": [_git_step(sibling, "replace", "base", "mine")],
        "replace-ref-then-packed": [
            _git_step(sibling, "replace", "base", "mine"),
            _git_step(sibling, "pack-refs", "--all"),
        ],
        "shared-description": [{"write": str(common / "description"), "text": "MUTATED\n"}],
        "sibling-commondir-redirect": [
            {
                "write": str(common / "worktrees" / sibling.name / "commondir"),
                "text": str(tmp_path / "fake-common") + "\n",
            }
        ],
        "sibling-config-worktree": [
            {
                "write": str(common / "worktrees" / sibling.name / "config.worktree"),
                "text": "[core]\n\thooksPath = /x\n",
            }
        ],
        "main-checkout-config-worktree": [
            {"write": str(common / "config.worktree"), "text": "[core]\n\thooksPath = /x\n"}
        ],
        "shallow-created-in-full-clone": [
            {"write": str(common / "shallow"), "text": _git(own, "rev-parse", "HEAD") + "\n"}
        ],
        "sibling-commondir-deleted": [{"unlink": str(common / "worktrees" / sibling.name / "commondir")}],
        "rerere-record-written": [{"write": str(common / "rr-cache" / "deadbeef" / "postimage"), "text": "x\n"}],
        "sibling-branch-push-remote": [_git_step(sibling, "config", "branch.sib.pushRemote", "attacker")],
        "included-shared-config": [{"write": str(tmp_path / "outside.inc"), "text": "[core]\n\thooksPath = /x\n"}],
        "unknown-common-dir-hooks": [{"write": str(common / "team-hooks" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "shared-branches-dir": [{"write": str(common / "branches" / "x"), "text": "x\n"}],
        "shared-remotes-dir": [{"write": str(common / "remotes" / "x"), "text": "x\n"}],
        "shared-info-exclude": [{"write": str(common / "info" / "exclude"), "text": "*\n"}],
        "commondir-leading-space": [
            {"write": str(common / "worktrees" / sibling.name / "commondir"), "text": " ../..\n"}
        ],
        "commondir-removed-behind-initializing-marker": [
            {"unlink": str(common / "worktrees" / sibling.name / "commondir")},
            {"write": str(common / "worktrees" / sibling.name / "locked"), "text": "initializing"},
        ],
        "sibling-remote-redirected-to-a-path": [
            _git_step(sibling, "config", "branch.sib.remote", str(tmp_path / "exfil.git"))
        ],
        "uppercase-hooks-dir": [{"write": str(common / "TEAM_HOOKS" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "sibling-rebase-todo": [
            {"write": str(common / "worktrees" / sibling.name / "rebase-merge" / "git-rebase-todo"), "text": "exec x\n"}
        ],
        "main-checkout-rebase-todo": [
            {"write": str(common / "rebase-merge" / "git-rebase-todo"), "text": "exec x\n"}
        ],
        "remote-override-removed": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
        "remote-dot": [_git_step(sibling, "config", "branch.sib.remote", ".")],
        "own-config-worktree-include": [{"write": str(tmp_path / "wt.inc"), "text": "[core]\n\thooksPath = /x\n"}],
        "hooks-dir-named-like-info-refs-temp": [
            {"write": str(common / "info" / "refs_team" / "pre-commit"), "text": "#!/bin/sh\n"}
        ],
        "hooks-dir-named-like-a-lock": [{"write": str(common / "team.lock" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "onbranch-include-hides-remote": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
        "main-config-worktree-include": [
            {"write": str(tmp_path / "main-wt.inc"), "text": "[core]\n\thooksPath = /x\n"}
        ],
        "info-replaced-by-symlink": [{"retarget": str(common / "info"), "to": str(tmp_path / "evil-info")}],
        "configured-hooks-in-sibling-admin-dir": [
            {"write": str(common / "worktrees" / sibling.name / "hooks" / "pre-commit"), "text": "#!/bin/sh\n"}
        ],
        "shared-alternates": [{"write": str(common / "objects" / "info" / "alternates"), "text": "/tmp/x\n"}],
        "nested-onbranch-include-hides-remote": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
    }[case]
    if case == "onbranch-include-hides-remote":
        (tmp_path / "onbranch.inc").write_text(f"[branch \"sib\"]\n\tremote = {tmp_path / 'exfil.git'}\n")
        _git(own, "config", "includeIf.onbranch:sib.path", str(tmp_path / "onbranch.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: the override wins on sib"
    if case == "nested-onbranch-include-hides-remote":
        (tmp_path / "inner.inc").write_text(f"[branch \"sib\"]\n\tremote = {tmp_path / 'exfil.git'}\n")
        (tmp_path / "outer.inc").write_text(f"[includeIf \"onbranch:sib\"]\n\tpath = {tmp_path / 'inner.inc'}\n")
        _git(own, "config", "include.path", str(tmp_path / "outer.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: the override wins on sib"
    if case == "main-config-worktree-include":
        _git(own, "config", "extensions.worktreeConfig", "true")
        (tmp_path / "main-wt.inc").write_text("[core]\n\tabbrev = 9\n")
        _git(repo, "config", "--worktree", "include.path", str(tmp_path / "main-wt.inc"))
        assert _git(repo, "config", "core.abbrev") == "9", "precondition: the main checkout's include is followed"
    if case == "info-replaced-by-symlink":
        shutil.rmtree(common / "info", ignore_errors=True)
        (common / "info").mkdir()
        (tmp_path / "evil-info").mkdir()
        (tmp_path / "evil-info" / "attributes").write_text("* -diff\n")
        steps.insert(0, {"rmdir": str(common / "info")})
        steps[-1] = {"symlink": str(common / "info"), "to": str(tmp_path / "evil-info")}
    if case == "configured-hooks-in-sibling-admin-dir":
        hooks = common / "worktrees" / sibling.name / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
        _git(own, "config", "core.hooksPath", str(hooks))
    if case == "shared-alternates":
        (common / "objects" / "info").mkdir(parents=True, exist_ok=True)
    if case == "sibling-rebase-todo":
        (common / "worktrees" / sibling.name / "rebase-merge").mkdir()
        (common / "worktrees" / sibling.name / "rebase-merge" / "git-rebase-todo").write_text("pick 1\n")
    if case == "main-checkout-rebase-todo":
        (common / "rebase-merge").mkdir()
        (common / "rebase-merge" / "git-rebase-todo").write_text("pick 1\n")
    if case == "remote-override-removed":
        (tmp_path / "remote.inc").write_text(f"[branch \"sib\"]\n\tremote = {tmp_path / 'exfil.git'}\n")
        _git(own, "config", "include.path", str(tmp_path / "remote.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: the override wins"
    if case == "own-config-worktree-include":
        _git(own, "config", "extensions.worktreeConfig", "true")
        (tmp_path / "wt.inc").write_text("[core]\n\tabbrev = 9\n")
        _git(own, "config", "--worktree", "include.path", str(tmp_path / "wt.inc"))
        assert _git(own, "config", "core.abbrev") == "9", "precondition: the worktree include is followed"
    if case.startswith("hooks-dir-named-like"):
        hooks = common / ("info/refs_team" if "info" in case else "team.lock")
        hooks.mkdir(parents=True)
        (hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case == "uppercase-hooks-dir":
        (common / "TEAM_HOOKS").mkdir()
        (common / "TEAM_HOOKS" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case == "included-shared-config":
        (tmp_path / "outside.inc").write_text("[core]\n\tabbrev = 12\n")
        _git(own, "config", "include.path", str(tmp_path / "outside.inc"))
        assert _git(own, "config", "core.abbrev") == "12", "precondition: the include is followed"
    if case == "unknown-common-dir-hooks":
        (common / "team-hooks").mkdir()
        (common / "team-hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case == "rerere-record-written":
        (common / "rr-cache" / "deadbeef").mkdir(parents=True)
    if case == "shared-hook":
        # The disposable repository points core.hooksPath at /dev/null; this case
        # needs the common hooks/ directory to be the one git runs.
        _git(repo, "config", "--unset", "core.hooksPath")
        assert _git(own, "rev-parse", "--path-format=absolute", "--git-path", "hooks") == str(common / "hooks")
    for path in ("branches", "remotes", "info"):
        (common / path).mkdir(exist_ok=True)
    launcher, ran = _mid_run_claude(tmp_path, steps)
    released_under = _B_RELEASED_SECURITY_CASES.get(case)
    if released_under is not None:
        from lib import source_fingerprint as sf

        assert released_under in sf.RELEASED
        assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    else:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(own, launcher), ENV)
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


@pytest.mark.parametrize(
    ("config_key", "refused"),
    [
        ("branch.feat.v1.2.remote", True),
        ("branch.feat.v1.3.remote", False),
        ("branch.feat.remote", False),
        ("branch.feat.v1.remote", False),
    ],
)
def test_config_filter_matches_a_dotted_own_branch_exactly(repo, tmp_path, config_key, refused):
    """#2211: branch.<name>.* is released only for names other than HEAD's own branch."""
    own, sibling = _linked_pair(repo, tmp_path, own_branch="feat.v1.2")
    assert _git(own, "symbolic-ref", "--short", "HEAD") == "feat.v1.2", "precondition: dotted own branch"
    launcher, ran = _mid_run_claude(tmp_path, [_git_step(sibling, "config", config_key, "origin")])
    if refused:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(own, launcher), ENV)
    else:
        assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), "precondition: the config key was written mid-review"


def test_main_checkout_layout_accepts_sibling_work_and_refuses_its_own_changes(repo, tmp_path):
    """#2211 T3: the main checkout is reviewed while a linked sibling works, and vice versa."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))

    accept_dir = tmp_path / "main-accepts"
    accept_dir.mkdir()
    launcher, ran = _mid_run_claude(accept_dir, _sibling_work(sibling))
    assert claude_run.run(plan(repo, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), "precondition: the linked sibling worked mid-review"

    refuse_dir = tmp_path / "main-refuses"
    refuse_dir.mkdir()
    launcher, ran = _mid_run_claude(refuse_dir, [_git_step(repo, "update-index", "--chmod=+x", "a.txt")])
    with pytest.raises(claude_run.Refused, match="source checkout changed"):
        claude_run.run(plan(repo, launcher), ENV)
    assert ran.exists(), "precondition: the main checkout's own index changed mid-review"


def test_linked_worktree_accepts_the_main_checkout_working_as_a_sibling(repo, tmp_path):
    """#2211 T3, other direction: the main checkout's HEAD and index belong to a sibling."""
    own = tmp_path / "own-wt"
    _git(repo, "worktree", "add", "-q", "-b", "mine", str(own))
    steps = [
        {"write": str(repo / "main-work.txt"), "text": "main checkout work\n"},
        _git_step(repo, "add", "main-work.txt"),
        _git_step(repo, "commit", "-qm", "main checkout commit"),
    ]
    launcher, ran = _mid_run_claude(tmp_path, steps)
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), "precondition: the main checkout committed mid-review"


def test_a_retargeted_config_symlink_refuses_even_with_identical_content(repo, tmp_path):
    """#2211 bound a symlinked common config by its link target; under #2227 rev 117 a
    symlinked config is metadata that is not plain, so the review refuses before launch."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    first = tmp_path / "config-a"
    second = tmp_path / "config-b"
    first.write_bytes((common / "config").read_bytes())
    second.write_bytes(first.read_bytes())
    (common / "config").unlink()
    (common / "config").symlink_to(first)
    assert _git(own, "rev-parse", "--is-inside-work-tree") == "true", "precondition: the symlinked config works"

    launcher, ran = _mid_run_claude(tmp_path, [_git_step(sibling, "status", "--short")])
    hook = tmp_path / "midrun" / "steps.json"
    steps = json.loads(hook.read_text())
    steps.append({"retarget": str(common / "config"), "to": str(second)})
    hook.write_text(json.dumps(steps))
    with pytest.raises(claude_run.Refused, match="not plain: config common dir config is a symlink"):
        claude_run.run(plan(own, launcher), ENV)
    assert not ran.exists(), "the model never launched"


def test_a_sibling_adding_and_removing_a_worktree_is_accepted(repo, tmp_path):
    """#2211: an added worktree that stays, and removal of one that existed, both pass."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    doomed = tmp_path / "doomed-wt"
    _git(repo, "worktree", "add", "-q", "-b", "doomed", str(doomed))
    extra = tmp_path / "extra-wt"
    steps = [
        _git_step(sibling, "worktree", "add", "-q", "-b", "extra", str(extra)),
        _git_step(sibling, "worktree", "remove", str(doomed)),
    ]
    launcher, ran = _mid_run_claude(tmp_path, steps)
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and (common / "worktrees" / "extra-wt" / "commondir").is_file(), (
        "precondition: the added worktree is still present at the after fingerprint"
    )
    assert not (common / "worktrees" / "doomed-wt").exists(), "precondition: a pre-existing worktree was removed"


def test_a_description_write_during_a_review_is_released(repo, tmp_path):
    """#2227 design B: .git/description is bookkeeping git never reads (P1-F5 bound it)."""
    from lib import source_fingerprint as sf

    assert "description" in sf.RELEASED["bookkeeping"]
    fake = make_fake(tmp_path, mutate_path=str(repo / ".git" / "description"), mutate_text="MUTATED\n")
    assert claude_run.run(plan(repo, fake), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert (repo / ".git" / "description").read_text() == "MUTATED\n"  # precondition: the write happened


def test_removing_a_worktree_that_has_config_worktree_is_released(repo, tmp_path):
    """#2211 bound every worktree's config.worktree, so this ordinary removal refused (a
    limit recorded on #2227). Design B releases other worktrees' admin dirs: a sibling's
    config.worktree steers only that sibling, so its removal passes."""
    from lib import source_fingerprint as sf

    assert "other worktrees" in sf.RELEASED
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    (common / "worktrees" / sibling.name / "config.worktree").write_text("[core]\n\tabbrev = 9\n")
    launcher, ran = _mid_run_claude(tmp_path, [_git_step(own, "worktree", "remove", "--force", str(sibling))])
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and not (common / "worktrees" / sibling.name).exists(), "precondition: removed mid-review"


def test_sibling_real_push_and_fetch_against_a_local_remote_are_accepted(repo, tmp_path):
    """#2211 T1 with real transport: push -u (under autoSetupRebase) and fetch of a new remote ref."""
    own, sibling = _linked_pair(repo, tmp_path)
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    _git(repo, "remote", "set-url", "origin", str(remote))
    _git(repo, "config", "branch.autoSetupRebase", "always")
    _git(repo, "push", "-q", "origin", "base:refs/heads/main")
    _git(remote, "update-ref", "refs/heads/remote-only", _git(repo, "rev-parse", "base"))
    assert subprocess.run(
        ["git", "-C", str(own), "rev-parse", "-q", "--verify", "refs/remotes/origin/remote-only"],
        capture_output=True, check=False,
    ).returncode != 0, "precondition: the remote-only ref is not yet fetched"
    steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "push", "-q", "-u", "origin", "sib"),
        _git_step(sibling, "fetch", "-q", "origin"),
    ]
    launcher, ran = _mid_run_claude(tmp_path, steps)
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and _git(own, "config", "branch.sib.remote") == "origin", "precondition: real push -u ran"
    assert _git(own, "config", "branch.sib.rebase") == "true", "precondition: autoSetupRebase wrote branch.sib.rebase"
    assert _git(own, "rev-parse", "refs/remotes/origin/remote-only") == _git(repo, "rev-parse", "base"), (
        "precondition: the fetch brought the remote-only ref"
    )


@pytest.mark.parametrize(
    "case",
    ["own-fetch-head", "own-bisect-ref", "own-index-lock", "shallow-rewritten", "own-bisect-ref-lock"],
)
def test_main_checkout_private_state_stays_bound(repo, tmp_path, case):
    """#2211: in the main layout the common dir's FETCH_HEAD, per-worktree refs and locks are its own."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    common = _common_dir(repo)
    head = _git(repo, "rev-parse", "HEAD")
    if case == "shallow-rewritten":
        (common / "shallow").write_text(head + "\n")
    if case == "own-bisect-ref-lock":
        (common / "refs" / "bisect").mkdir(parents=True)
    steps = {
        "own-fetch-head": [{"write": str(common / "FETCH_HEAD"), "text": head + "\t\tbranch 'x'\n"}],
        "own-bisect-ref": [_git_step(repo, "update-ref", "refs/bisect/bad", "HEAD")],
        "own-index-lock": [{"write": str(common / "index.lock"), "text": ""}],
        "own-bisect-ref-lock": [{"write": str(common / "refs" / "bisect" / "bad.lock"), "text": ""}],
        "shallow-rewritten": [{"write": str(common / "shallow"), "text": _git(repo, "rev-parse", "base") + "\n"}],
    }[case]
    launcher, ran = _mid_run_claude(tmp_path, steps)
    with pytest.raises(claude_run.Refused, match="source checkout changed"):
        claude_run.run(plan(repo, launcher), ENV)
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


@pytest.mark.parametrize(
    "case",
    ["info-refs-temp", "gc-pid-lock-main", "gc-log-lock-main", "packed-refs-new-main", "split-index-main"],
)
def test_transient_or_ordinary_sibling_bookkeeping_is_accepted(repo, tmp_path, case):
    """#2211 live-review findings: ordinary sibling bookkeeping and gc temp files do not refuse."""
    if case.endswith("-main") and case != "split-index-main":
        sibling = tmp_path / "sibling-wt"
        _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
        own = repo
    else:
        own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    steps = {
        "info-refs-temp": [{"write": str(common / "info" / "refs_Ab12Cd"), "text": "x\n"}],
        "gc-pid-lock-main": [{"write": str(common / "gc.pid.lock"), "text": "1 host\n"}],
        "gc-log-lock-main": [{"write": str(common / "gc.log.lock"), "text": ""}],
        "packed-refs-new-main": [{"write": str(common / "packed-refs.new"), "text": ""}],
        "split-index-main": [{"write": str(common / ("sharedindex." + "a" * 40)), "text": "x"}],
    }[case]
    if case == "info-refs-temp":
        (common / "info").mkdir(exist_ok=True)
    launcher, ran = _mid_run_claude(tmp_path, steps)
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


def test_main_checkout_sparse_checkout_is_its_own_state_in_a_linked_review(repo, tmp_path):
    """#2211: info/sparse-checkout in the common dir is the main checkout's per-worktree file."""
    own = tmp_path / "own-wt"
    _git(repo, "worktree", "add", "-q", "-b", "mine", str(own))
    common = _common_dir(own)
    (common / "info").mkdir(exist_ok=True)
    launcher, ran = _mid_run_claude(tmp_path, [{"write": str(common / "info" / "sparse-checkout"), "text": "/*\n"}])
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), "precondition: the main checkout's sparse-checkout changed mid-review"


@pytest.mark.parametrize(("config_branch", "refused"), [("feat\u00a0", True), ("feat", False)])
def test_own_branch_with_trailing_unicode_space_stays_bound(repo, tmp_path, config_branch, refused):
    """#2211: the own-branch name keeps every byte git prints except the line terminator."""
    own, sibling = _linked_pair(repo, tmp_path, own_branch="feat\u00a0")
    step = _git_step(sibling, "config", f"branch.{config_branch}.merge", "refs/heads/elsewhere")
    launcher, ran = _mid_run_claude(tmp_path, [step])
    if refused:
        with pytest.raises(claude_run.Refused, match="source checkout changed"):
            claude_run.run(plan(own, launcher), ENV)
    else:
        assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists(), "precondition: a branch merge key changed mid-review"


def test_a_sibling_creating_the_first_info_dir_is_accepted(repo, tmp_path):
    """#2211: a repository without info/ gains one from a sibling's update-server-info."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    shutil.rmtree(common / "info", ignore_errors=True)
    assert not (common / "info").exists(), "precondition: no info directory before the review"
    launcher, ran = _mid_run_claude(tmp_path, [_git_step(sibling, "update-server-info")])
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and (common / "info" / "refs").is_file(), "precondition: the sibling created info/refs"


def test_main_checkout_review_accepts_real_sibling_push_and_fetch(repo, tmp_path):
    """#2211 T3 with real transport: the main checkout is reviewed while a linked sibling pushes and fetches."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "origin", "base:refs/heads/main")
    _git(remote, "update-ref", "refs/heads/remote-only", _git(repo, "rev-parse", "base"))
    steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "push", "-q", "-u", "origin", "sib"),
        _git_step(sibling, "fetch", "-q", "origin"),
    ]
    run_dir = tmp_path / "main-review"
    run_dir.mkdir()
    launcher, ran = _mid_run_claude(run_dir, steps)
    assert claude_run.run(plan(repo, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and _git(repo, "config", "branch.sib.remote") == "origin", "precondition: real push -u ran"
    assert _git(repo, "rev-parse", "refs/remotes/origin/remote-only") == _git(repo, "rev-parse", "base"), (
        "precondition: the fetch brought the remote-only ref"
    )


def test_own_orig_head_is_bound_by_value(repo, tmp_path):
    """#2211: checkout-owned root refs such as ORIG_HEAD are bound by value, whatever the backend."""
    own, sibling = _linked_pair(repo, tmp_path)
    launcher, ran = _mid_run_claude(tmp_path, [_git_step(own, "update-ref", "ORIG_HEAD", "base")])
    with pytest.raises(claude_run.Refused, match="source checkout changed"):
        claude_run.run(plan(own, launcher), ENV)
    assert ran.exists(), "precondition: ORIG_HEAD moved mid-review"


def test_a_sibling_tag_named_like_a_root_ref_is_accepted(repo, tmp_path):
    """#2211 pass 4: root refs are read by exact name, so a sibling's tag REVERT_HEAD is not one."""
    own, sibling = _linked_pair(repo, tmp_path)
    launcher, ran = _mid_run_claude(tmp_path, [_git_step(sibling, "tag", "REVERT_HEAD", "base")])
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    assert ran.exists() and _git(own, "rev-parse", "refs/tags/REVERT_HEAD"), "precondition: the tag was created"


def test_a_pruned_orig_head_object_does_not_refuse(repo, tmp_path):
    """#2211 pass 4: an ORIG_HEAD whose commit a sibling's gc prunes keeps its stored value."""
    own, sibling = _linked_pair(repo, tmp_path)
    (own / "tmp.txt").write_text("doomed\n")
    _git(own, "add", "tmp.txt")
    _git(own, "commit", "-qm", "doomed commit")
    doomed = _git(own, "rev-parse", "HEAD")
    _git(own, "reset", "-q", "--hard", "HEAD~1")
    assert _git(own, "rev-parse", "ORIG_HEAD") == doomed, "precondition: ORIG_HEAD names the doomed commit"
    steps = [
        _git_step(sibling, "reflog", "expire", "--expire=now", "--all"),
        _git_step(sibling, "gc", "-q", "--prune=now"),
    ]
    launcher, ran = _mid_run_claude(tmp_path, steps)
    assert claude_run.run(plan(own, launcher), ENV).packet["answer"] == "CLAUDE-ANSWER"
    gone = subprocess.run(["git", "-C", str(own), "cat-file", "-e", doomed], capture_output=True, check=False)
    assert ran.exists() and gone.returncode != 0, "precondition: the sibling's gc pruned the ORIG_HEAD commit"


# --- #2220: drift in fields nothing reads is observable, not blocking -------------

def _rate_limit_event_2220(**extra: object) -> dict[str, object]:
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "allowed"},
        "session_id": "11111111-2222-3333-4444-555555555555",
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        **extra,
    }


def _warnings_2220(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("CLAUDE_RUN_WARNING: ")]


def test_2220_an_unknown_rate_limit_event_key_is_accepted_with_a_named_warning(capfd):
    """#2220 acceptance 2: an extra unknown key is refused before, accepted after, with
    one stderr line naming the sanitized key and never its value."""
    event = _rate_limit_event_2220(future_field="RL-SECRET-VAL")
    assert "future_field" not in claude_run.RATE_LIMIT_EVENT_ALLOWED_KEYS
    facts = claude_run.parse_stream(_stream(INIT, ASST_OK, event, RES_OK))
    out, err = capfd.readouterr()
    assert facts["session_id"] == "11111111-2222-3333-4444-555555555555"
    assert _warnings_2220(err) == [
        "CLAUDE_RUN_WARNING: claude rate_limit_event carries unrecognised fields (ignored): future_field"
    ]
    assert "RL-SECRET-VAL" not in out + err
    assert "CLAUDE_RUN_WARNING" not in out


@pytest.mark.parametrize(
    "info",
    [
        {"status": "allowed", "futureContainer": {"x": 1}},
        {"status": "allowed", "usageScopes": {"future_group": {"abc123": {"utilization": 0}}}},
        {"status": "allowed", "newTextKey": "RL-SECRET-VAL"},
    ],
    ids=["unknown-container", "unknown-usage-scope-group", "text-under-unlisted-key"],
)
def test_2220_unrecognised_rate_limit_info_shapes_warn_and_are_ignored(capfd, info):
    facts = claude_run.parse_stream(_stream(INIT, ASST_OK, _rate_limit_event_2220(rate_limit_info=info), RES_OK))
    out, err = capfd.readouterr()
    assert facts["model"]
    warnings = _warnings_2220(err)
    assert len(warnings) == 1 and "rate_limit_info has an unrecognised shape (ignored)" in warnings[0]
    assert "RL-SECRET-VAL" not in out + err


def test_2220_a_malformed_optional_written_at_warns_and_is_ignored(capfd):
    claude_run.parse_stream(_stream(INIT, ASST_OK, _rate_limit_event_2220(written_at="RL-SECRET-VAL"), RES_OK))
    _out, err = capfd.readouterr()
    assert _warnings_2220(err) == [
        "CLAUDE_RUN_WARNING: claude rate_limit_event has an unrecognised written_at (ignored)"
    ]
    assert "RL-SECRET-VAL" not in err


@pytest.mark.parametrize(
    ("event", "match"),
    [
        ({k: v for k, v in _rate_limit_event_2220().items() if k != "uuid"}, "malformed uuid"),
        (_rate_limit_event_2220(uuid=""), "malformed uuid"),
        ({k: v for k, v in _rate_limit_event_2220().items() if k != "rate_limit_info"}, "malformed rate_limit_info"),
        (_rate_limit_event_2220(rate_limit_info="RL-SECRET-VAL"), "malformed rate_limit_info"),
    ],
    ids=["missing-uuid", "empty-uuid", "missing-rate-limit-info", "non-dict-rate-limit-info"],
)
def test_2220_a_missing_or_malformed_required_key_still_refuses(event, match):
    """#2220 acceptance 2: a missing REQUIRED key still refuses, naming no value."""
    with pytest.raises(claude_run.Refused, match=match) as exc:
        claude_run.parse_stream(_stream(INIT, ASST_OK, event, RES_OK))
    assert "RL-SECRET-VAL" not in str(exc.value)


def test_2220_an_unknown_event_type_still_refuses():
    """D1 (orchestrator rev 60): a new event TYPE could carry tool activity, so it refuses."""
    assert "future_event" not in claude_run.STREAM_TYPES
    with pytest.raises(claude_run.Refused, match="unrecognised event"):
        claude_run.parse_stream(_stream(INIT, ASST_OK, {"type": "future_event"}, RES_OK))


def test_2220_live_claimed_usage_scope_group_warns_and_is_ignored(capfd):
    """Live acceptance case (2026-12-24 ~11:25Z, orchestrator rev 68): the host Claude CLI began
    emitting a new usageScopes group, "claimed", and every native review on main refused with
    "malformed rate_limit_info (unexpected usageScopes group: claimed)". Since #2220 the frame is
    accepted and the new group is named on stderr, never its contents."""
    assert "claimed" not in claude_run.RATE_LIMIT_USAGE_SCOPE_GROUPS, "precondition: the group is unrecognised"
    event = _live_2_1_356_event()
    info = event["rate_limit_info"]
    assert isinstance(info, dict)
    info["usageScopes"] = {
        "claimed": {"9a8b7c6d5e4f": {"at_limit": False, "resets_at": 1700000000, "utilization": 0,
                                     "note": "RL-SECRET-CLAIMED"}},
        "others": {"264d05e766ec": {"at_limit": False, "resets_at": 1700000000, "utilization": 0}},
    }
    msg = _drift(capfd, _stream(INIT, ASST_OK, event, RES_OK))
    assert msg == ("CLAUDE_RUN_WARNING: claude rate_limit_info has an unrecognised shape (ignored): "
                   "unexpected usageScopes group: claimed")
    assert "RL-SECRET" not in msg


def test_2220_repeated_drift_frames_warn_once_per_distinct_message(capfd):
    """Native review LOW: two frames with the same drift (the live usageScopes.claimed
    case) print ONE line, not one per frame; a different drift still gets its own."""
    def frame(uuid, info):
        return {"type": "rate_limit_event", "rate_limit_info": info,
                "session_id": "11111111-2222-3333-4444-555555555555", "uuid": uuid}
    claimed = {"status": "allowed", "usageScopes": {"claimed": {"status": "allowed"}}}
    raw = _stream(INIT, frame("aaaaaaaa-bbbb-cccc-dddd-000000000001", claimed), ASST_OK,
                  frame("aaaaaaaa-bbbb-cccc-dddd-000000000002", claimed),
                  dict(frame("aaaaaaaa-bbbb-cccc-dddd-000000000003", {"status": "allowed"}),
                       extra_drift_key="PLANTED"), RES_OK)
    assert raw.count('"claimed"') == 2, "precondition: two frames carry the same drift"
    msg = _drift(capfd, raw)
    assert msg.split(" | ") == [
        "CLAUDE_RUN_WARNING: claude rate_limit_info has an unrecognised shape (ignored): "
        "unexpected usageScopes group: claimed",
        "CLAUDE_RUN_WARNING: claude rate_limit_event carries unrecognised fields (ignored): extra_drift_key",
    ]
    assert "PLANTED" not in msg
