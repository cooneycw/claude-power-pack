"""Local Copilot child controls; never sign in or call a live provider."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from lib import copilot


@pytest.fixture
def fake_gateway():
    state = {"status": 200, "body": {"remainingRequests": 3, "usedRequests": 1}, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            state["requests"].append({"path": self.path, "headers": dict(self.headers)})
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            if state["status"] == 302:
                self.send_header("Location", "/v1/redirect-target")
            self.end_headers()
            content = state["body"]
            self.wfile.write(content if isinstance(content, bytes) else json.dumps(content).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    state["environment"] = {
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
        "ANTHROPIC_AUTH_TOKEN": "fixture-session-key",
        "ANTHROPIC_API_KEY": "planted-parent-key",
    }
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_fake_gateway_budget_and_bearer_only(fake_gateway):
    assert fake_gateway["environment"]["ANTHROPIC_API_KEY"] == "planted-parent-key"
    assert copilot.remaining_requests(fake_gateway["environment"]) == 3
    [request] = fake_gateway["requests"]
    assert request["path"] == "/v1/status"
    assert request["headers"]["Authorization"] == "Bearer fixture-session-key"
    assert "x-api-key" not in {key.lower() for key in request["headers"]}


@pytest.mark.parametrize("remaining", [0, -1, None, True, "3"])
def test_fake_gateway_refuses_unknown_or_exhausted_budget(fake_gateway, remaining):
    fake_gateway["body"] = {"remainingRequests": remaining, "usedRequests": 1}
    assert fake_gateway["body"]["remainingRequests"] == remaining
    with pytest.raises(copilot.CopilotUnavailable, match="budget unknown|cap exhausted"):
        copilot.remaining_requests(fake_gateway["environment"])


def test_fake_gateway_refuses_redirect_without_forwarding_key(fake_gateway):
    fake_gateway["status"] = 302
    assert fake_gateway["status"] == 302
    with pytest.raises(copilot.CopilotUnavailable, match="HTTP 302"):
        copilot.remaining_requests(fake_gateway["environment"])
    assert len(fake_gateway["requests"]) == 1


@pytest.mark.parametrize("body", [b"not-json", b"x" * 262145, [], {"remainingRequests": 1}])
def test_fake_gateway_malformed_budget_fails_closed(fake_gateway, body):
    fake_gateway["body"] = body
    assert fake_gateway["body"] == body
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.remaining_requests(fake_gateway["environment"])


@pytest.fixture
def repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("snapshot controls require git")
    root = tmp_path / "repo"
    root.mkdir()
    for args in (
        ("init", "-q"), ("config", "user.name", "Fixture"),
        ("config", "user.email", "fixture@example.invalid"),
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    (root / "source.py").write_text("answer = 42\n")
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "source"], check=True)
    return root


def test_env_drops_planted_credentials_and_custom_headers(tmp_path):
    planted = {
        "ANTHROPIC_API_KEY": "planted-api-key",
        "GITHUB_TOKEN": "planted-github-token",
        "KYLE_MCP_TOKEN": "planted-session-token",
    }
    parent = dict(os.environ, **planted)
    parent.update({
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
        "ANTHROPIC_AUTH_TOKEN": "fixture-gateway-auth",
        "ANTHROPIC_CUSTOM_HEADERS": "x-api-key: planted-custom-header",
        "CLAUDE_CODE_MAX_RETRIES": "9",
    })
    assert all(parent[name] == value for name, value in planted.items())
    actual = copilot.gateway_environment(parent, tmp_path, "fixture-run")
    assert not (planted.keys() & actual.keys())
    assert actual["ANTHROPIC_AUTH_TOKEN"] == "fixture-gateway-auth"
    assert actual["ANTHROPIC_CUSTOM_HEADERS"] == "X-CPP-Copilot-Run-Id: fixture-run"
    assert actual["CLAUDE_CODE_MAX_RETRIES"] == "0"


@pytest.mark.parametrize("base", ["", "file:///tmp/gateway", "http://user:pass@localhost", "http://host/?token=secret"])
def test_gateway_refuses_missing_or_credentialed_url(tmp_path, base):
    with pytest.raises(copilot.CopilotUnavailable, match="unavailable"):
        copilot.gateway_environment({"ANTHROPIC_BASE_URL": base, "ANTHROPIC_AUTH_TOKEN": "fixture"}, tmp_path, "run")


def test_child_flags_disable_writes_hooks_and_mcp():
    argv = copilot.child_argv("claude", "requested-alias", "fixture-session")
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    assert argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")] == ["Read", "Grep", "Glob"]
    assert argv[argv.index("--disallowedTools") + 1:] == ["Edit", "Write", "NotebookEdit", "Bash", "WebFetch"]
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--settings") + 1] == '{"disableAllHooks": true}'
    assert "--strict-mcp-config" in argv
    assert "--no-session-persistence" in argv


def test_snapshot_preserves_source_and_refuses_writable_member(repo, tmp_path):
    target = tmp_path / "snapshot"
    try:
        identity = copilot.snapshot(repo, target)
        assert (target / "source.py").read_bytes() == (repo / "source.py").read_bytes()
        before = copilot.snapshot_digest(target)
        assert identity == copilot.source_identity(repo)
        assert len(before) == 64
        (target / "source.py").chmod(0o644)
        assert (target / "source.py").stat().st_mode & 0o222
        with pytest.raises(copilot.CopilotUnavailable, match="writable"):
            copilot.snapshot_digest(target)
    finally:
        copilot.remove_snapshot(target)


def test_snapshot_refuses_dirty_source(repo, tmp_path):
    (repo / "source.py").write_text("uncommitted\n")
    assert (repo / "source.py").read_text() != "answer = 42\n"
    with pytest.raises(copilot.CopilotUnavailable, match="commit tracked changes"):
        copilot.snapshot(repo, tmp_path / "snapshot")


def test_snapshot_refuses_symlink(repo, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("snapshot controls require git")
    (repo / "link").symlink_to("source.py")
    assert (repo / "link").is_symlink()
    subprocess.run(["git", "-C", str(repo), "add", "link"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "link"], check=True)
    with pytest.raises(copilot.CopilotUnavailable, match="symlink"):
        copilot.snapshot(repo, tmp_path / "snapshot")


def test_snapshot_refuses_assume_unchanged_content(repo, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("snapshot controls require git")
    subprocess.run(["git", "-C", str(repo), "update-index", "--assume-unchanged", "source.py"], check=True)
    (repo / "source.py").write_text("hidden modification\n")
    status = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"])
    assert status == b"", "fixture must hide modification from ordinary status"
    with pytest.raises(copilot.CopilotUnavailable, match="commit tracked changes"):
        copilot.snapshot(repo, tmp_path / "snapshot")


def test_snapshot_ignores_archive_export_rules(repo, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("snapshot controls require git")
    (repo / ".gitattributes").write_text("source.py export-ignore\n")
    subprocess.run(["git", "-C", str(repo), "add", ".gitattributes"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "archive rule"], check=True)
    target = tmp_path / "snapshot"
    try:
        copilot.snapshot(repo, target)
        assert (target / "source.py").read_bytes() == (repo / "source.py").read_bytes()
    finally:
        copilot.remove_snapshot(target)


@pytest.mark.parametrize("message", [None, "text", {"content": "text"}, {"content": [None]}])
def test_malformed_assistant_is_unavailable(message):
    stream = json.dumps({"type": "assistant", "session_id": "fixture-run", "message": message})
    with pytest.raises(copilot.CopilotUnavailable, match="malformed"):
        copilot.parse_child_stream(stream, "fixture-run")


@pytest.mark.parametrize("case", ["good", "bad-write-tool", "bad-session", "bad-budget-exhausted", "bad-incomplete"])
def test_committed_stream_controls(case):
    cases = json.loads((Path(__file__).parent / "fixtures/copilot/child-streams.fixture").read_text())
    records = cases[case]
    assert records
    content = "\n".join(json.dumps(record) for record in records)
    if case == "good":
        assert copilot.parse_child_stream(content, "fixture-run")[0] == "Answer"
    else:
        assert case.startswith("bad-")
        with pytest.raises(copilot.CopilotUnavailable):
            copilot.parse_child_stream(content, "fixture-run")


def test_real_child_boundary_uses_stdin_and_empty_environment(repo, tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text(f"#!{sys.executable}\n" + '''
import json, os, pathlib, sys
args = sys.argv[1:]
sid = args[args.index('--session-id') + 1]
assert sys.stdin.read() == 'question through stdin'
assert 'question through stdin' not in args
assert not any(name in os.environ for name in ('ANTHROPIC_API_KEY', 'GITHUB_TOKEN', 'KYLE_MCP_TOKEN'))
assert os.environ['CLAUDE_CODE_MAX_RETRIES'] == '0'
assert not (pathlib.Path('source.py').stat().st_mode & 0o222)
assert args[args.index('--tools') + 1] == 'Read,Grep,Glob'
assert not (pathlib.Path.home() / '.claude' / 'settings.json').exists()
print(json.dumps({'type': 'result', 'session_id': sid, 'subtype': 'success', 'is_error': False, 'result': 'answer'}))
''')
    fake.chmod(0o755)
    for name in ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "KYLE_MCP_TOKEN"):
        monkeypatch.setenv(name, "planted-not-for-child")
    assert os.environ["ANTHROPIC_API_KEY"] == "planted-not-for-child"
    parent = dict(os.environ, ANTHROPIC_BASE_URL="http://127.0.0.1:1", ANTHROPIC_AUTH_TOKEN="fixture-auth")
    result = copilot.launch(repo, "question through stdin", "requested-alias", parent, binary=str(fake))
    assert result["answer"] == "answer"
    assert result["source"] == copilot.source_identity(repo)
