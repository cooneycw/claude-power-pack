"""Local Copilot child controls; never sign in or call a live provider."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from lib import copilot

#: The launcher every CLI test below drives (bound once, so the verify-coverage
#: driver check can see this module runs it).
COPILOT_RUN = Path(__file__).resolve().parents[1] / "scripts" / "copilot-run.py"


@pytest.fixture
def fake_gateway():
    state = {"status": 200, "body": {
        "remainingRequests": 3, "usedRequests": 1, "environment": "dev", "session_id": 17,
        "generation": 3, "registration_id": "44444444-4444-4444-8444-444444444444",
    }, "requests": [], "audit": {}, "receipts": {}}

    class Handler(BaseHTTPRequestHandler):
        # #2038 review: the fake gateway enforces what the real one does - the
        # session bearer on every route, and audit records kept PER RUN (from the
        # launcher-chosen run header), so a neighbouring run's requests can never
        # be sealed into this run's receipt.
        def log_message(self, *args):
            pass

        def refuse_unauthenticated(self):
            if self.headers.get("Authorization") == "Bearer " + state["environment"]["ANTHROPIC_AUTH_TOKEN"]:
                return False
            self.send_response(401)
            self.end_headers()
            return True

        def do_GET(self):
            state["requests"].append({"path": self.path, "headers": dict(self.headers)})
            if self.refuse_unauthenticated():
                return
            receipt = self.path.startswith("/v1/receipts/")
            run = self.path.split("/")[3] if receipt else None
            self.send_response(404 if receipt and run not in state["receipts"] else state["status"])
            self.send_header("Content-Type", "application/json")
            if state["status"] == 302:
                self.send_header("Location", "/v1/redirect-target")
            self.end_headers()
            # "refetch" lets a test return a record that differs from the seal reply.
            content = state.get("refetch", state["receipts"].get(run, {})) if receipt else state["body"]
            self.wfile.write(content if isinstance(content, bytes) else json.dumps(content).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            if self.refuse_unauthenticated():
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.endswith("/seal"):
                run_id = self.path.split("/")[-2]
                scope = state["body"]
                mine = state["audit"].get(run_id, [])
                spent = sum(item["attempts"] for items in state["audit"].values() for item in items)
                state["receipt"] = state["receipts"][run_id] = {
                    "schema_version": 1, "run_id": run_id, "environment": scope["environment"],
                    "session_id": scope["session_id"], "generation": scope["generation"],
                    "registration_id": scope["registration_id"], "state": "sealed", "pending_requests": 0,
                    "requests": sorted(mine, key=lambda item: item["request_id"]),
                    "allowance": {"used": scope["usedRequests"] + spent,
                                  "remaining": scope["remainingRequests"] - spent,
                                  "limit": scope["usedRequests"] + scope["remainingRequests"]},
                }
                self.wfile.write(json.dumps(state["receipt"]).encode())
                return
            state["audit"].setdefault(self.headers.get("X-CPP-Copilot-Run-Id"), []).append({
                "request_id": str(uuid.uuid4()), "provider": "github-copilot", "requested_model": body["model"],
                "upstream_model": "actual-upstream", "response_model": "actual-upstream",
                "initiator": "user", "attempts": 1, "outcome": "ok",
            })
            self.wfile.write(json.dumps({
                "id": "msg_fixture", "type": "message", "role": "assistant", "model": "actual-upstream",
                "content": [{"type": "text", "text": state.get("answer", "fixture answer")}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 2},
            }).encode())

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


# #2038 review pass 2: the budget checks run on the PRODUCTION path
# (run_with_evidence -> gateway_status), and a refusal means /v1/status was the
# only request - no child launched, no allowance spent.
def statuses_only(fake_gateway):
    return [request["path"] for request in fake_gateway["requests"]]


def test_preflight_status_is_bearer_only(repo, fake_gateway, gateway_child):
    assert fake_gateway["environment"]["ANTHROPIC_API_KEY"] == "planted-parent-key"
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    request = fake_gateway["requests"][0]
    assert request["path"] == "/v1/status"
    assert request["headers"]["Authorization"] == "Bearer fixture-session-key"
    assert "x-api-key" not in {key.lower() for key in request["headers"]}


@pytest.mark.parametrize("remaining", [0, -1, None, True, "3"])
def test_unknown_or_exhausted_budget_spends_no_request(repo, fake_gateway, gateway_child, remaining):
    fake_gateway["body"] = {**fake_gateway["body"], "remainingRequests": remaining}
    assert fake_gateway["body"]["remainingRequests"] == remaining
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable, match="budget"):
        copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert statuses_only(fake_gateway) == ["/v1/status"]


def test_redirect_is_refused_without_forwarding_the_key(repo, fake_gateway, gateway_child):
    fake_gateway["status"] = 302
    assert fake_gateway["status"] == 302
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable, match="HTTP 302"):
        copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert statuses_only(fake_gateway) == ["/v1/status"]


@pytest.mark.parametrize("body", [b"not-json", b"x" * 262145, [], {"remainingRequests": 1}],
                         ids=["not-json", "oversized", "list", "partial"])
def test_malformed_status_body_spends_no_request(repo, fake_gateway, gateway_child, body):
    fake_gateway["body"] = body
    assert fake_gateway["body"] == body
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert statuses_only(fake_gateway) == ["/v1/status"]


@pytest.fixture
def repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("snapshot controls require git")
    from lib.disposable_git import init_disposable_repository

    root = tmp_path / "repo"
    git_env = init_disposable_repository(root, initial_branch="main")
    (root / "source.py").write_text("answer = 42\n")
    subprocess.run(["git", "-C", str(root), "add", "."], env=git_env, check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "source"], env=git_env, check=True)
    return root


def test_env_drops_planted_credentials_and_custom_headers(tmp_path):
    planted = {
        "ANTHROPIC_API_KEY": "planted-api-key",
        "GITHUB_TOKEN": "planted-github-token",
        "KYLE_MCP_TOKEN": "planted-session-token",
    }
    parent = dict(planted)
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
    assert argv[argv.index("--disallowedTools") + 1:] == [
        "Edit", "MultiEdit", "Write", "NotebookEdit", "Bash", "WebFetch", "WebSearch", "Task",
    ]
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
    # #2038 review: plant settings in a fixture-owned PARENT home; the child
    # must get a distinct 0700 HOME with its config directory beneath it.
    parent_home = tmp_path / "parent-home"
    (parent_home / ".claude").mkdir(parents=True)
    (parent_home / ".claude" / "settings.json").write_text('{"planted": true}')
    assert (parent_home / ".claude" / "settings.json").is_file()
    fake = tmp_path / "claude"
    fake.write_text(f"#!{sys.executable}\nPARENT_HOME = {str(parent_home)!r}\n" + '''
import json, os, pathlib, sys
home = pathlib.Path(os.environ['HOME'])
assert home.resolve() != pathlib.Path(PARENT_HOME).resolve()
assert home.stat().st_mode & 0o777 == 0o700
assert pathlib.Path(os.environ['CLAUDE_CONFIG_DIR']).resolve().parent == home.resolve()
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
    parent = {"PATH": os.environ.get("PATH", os.defpath), "ANTHROPIC_API_KEY": "planted-not-for-child",
              "GITHUB_TOKEN": "planted-not-for-child", "KYLE_MCP_TOKEN": "planted-not-for-child",
              "ANTHROPIC_BASE_URL": "http://127.0.0.1:1", "ANTHROPIC_AUTH_TOKEN": "fixture-auth",
              "HOME": str(parent_home)}
    result = copilot.launch(repo, "question through stdin", "requested-alias", parent, binary=str(fake))
    assert result["answer"] == "answer"
    assert result["source"] == copilot.source_identity(repo)


@pytest.fixture
def gateway_child(tmp_path):
    fake = tmp_path / "claude"
    fake.write_text(f"#!{sys.executable}\n" + '''
import json, os, sys, urllib.request
args = sys.argv[1:]
sid = args[args.index('--session-id') + 1]
model = args[args.index('--model') + 1]
header, value = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(': ', 1)
headers = {'Content-Type': 'application/json', header: value,
           'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN']}
if 'ANTHROPIC_API_KEY' in os.environ:
    headers['x-api-key'] = os.environ['ANTHROPIC_API_KEY']
payload = {'model': model, 'max_tokens': 16, 'messages': [{'role': 'user', 'content': sys.stdin.read()}]}
request = urllib.request.Request(os.environ['ANTHROPIC_BASE_URL'] + '/v1/messages',
    data=json.dumps(payload).encode(), headers=headers)
with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as response:
    value = json.load(response)
# Model echo is intentionally different from the fake gateway's upstream id.
print(json.dumps({'type': 'assistant', 'session_id': sid, 'message': {'model': model, 'content': value['content']}}))
print(json.dumps({'type': 'result', 'session_id': sid, 'subtype': 'success',
                  'is_error': False, 'result': value['content'][0]['text']}))
''')
    fake.chmod(0o755)
    return fake


def test_fake_child_calls_only_local_gateway_with_scrubbed_headers(repo, fake_gateway, gateway_child):
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    assert parent["ANTHROPIC_API_KEY"] == "planted-parent-key"
    output = copilot.launch(repo, "local only", "requested-alias", parent, binary=str(gateway_child))
    [request] = fake_gateway["requests"]
    assert request["path"] == "/v1/messages"
    assert request["headers"]["Authorization"] == "Bearer fixture-session-key"
    assert "x-api-key" not in {key.lower() for key in request["headers"]}
    assert request["headers"]["X-Cpp-Copilot-Run-Id"] == output["run_id"]
    assert request["body"]["messages"][0]["content"] == "local only"
    assert output["records"][0]["message"]["model"] == "requested-alias"
    assert output["answer"] == "fixture answer"


def test_child_can_read_a_linked_worktree_snapshot(repo, tmp_path, fake_gateway, gateway_child):
    if shutil.which("git") is None:
        pytest.skip("linked-worktree snapshot requires git")
    linked = tmp_path / "linked"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "linked", str(linked)], check=True)
    assert (linked / ".git").is_file(), "fixture must be a linked worktree"
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    result = copilot.launch(linked, "question", "requested-alias", parent, binary=str(gateway_child))
    assert result["source"] == copilot.source_identity(repo)
    assert result["answer"] == "fixture answer"


def gateway_fixture():
    return json.loads((Path(__file__).parent / "fixtures/copilot/gateway-evidence.fixture").read_text())


def test_gateway_identity_uses_upstream_log_not_requested_alias():
    value = gateway_fixture()
    assert value["requested_model"] != value["gateway_evidence"]["requests"][0]["upstream_model"]
    assert copilot.gateway_identity(
        value["gateway_evidence"], value["run_id"], value["requested_model"], value["gateway_status_before"],
    ) == "claude/actual-upstream"


def plant(value, mutation):
    """Apply one case: a single {path, value}, or several under "mutations"; assert each."""
    for change in mutation.get("mutations", [mutation]):
        target = value
        for part in change["path"][:-1]:
            target = target[part]
        last = change["path"][-1]
        if change.get("delete"):
            del target[last]
            assert last not in target
        else:
            target[last] = change["value"]
            assert target[last] == change["value"]


BAD_CASES = json.loads((Path(__file__).parent / "fixtures/copilot/gateway-bad-cases.fixture").read_text())


@pytest.mark.parametrize("case", BAD_CASES)
def test_committed_gateway_bad_cases_refuse_identity(case):
    value = gateway_fixture()
    plant(value, BAD_CASES[case])
    with pytest.raises(copilot.CopilotUnavailable, match="upstream identity unavailable"):
        copilot.gateway_identity(
            value["gateway_evidence"], value["run_id"], value["requested_model"], value["gateway_status_before"],
        )


def test_gateway_identity_refuses_duplicate_request_id():
    value = gateway_fixture()
    packet = value["gateway_evidence"]
    packet["requests"].append(copy.deepcopy(packet["requests"][0]))
    assert packet["requests"][0]["request_id"] == packet["requests"][1]["request_id"]
    with pytest.raises(copilot.CopilotUnavailable, match="upstream identity unavailable"):
        copilot.gateway_identity(packet, value["run_id"], value["requested_model"], value["gateway_status_before"])


@pytest.fixture
def review_run(repo, tmp_path, fake_gateway, gateway_child):
    if shutil.which("git") is None:
        pytest.skip("review binding requires git")
    from lib.disposable_git import isolated_git_environment

    git_env = isolated_git_environment()
    subprocess.run(["git", "-C", str(repo), "checkout", "-qb", "fixture"], env=git_env, check=True)
    (repo / "source.py").write_text("answer = 43\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "change"], env=git_env, check=True)
    fake_gateway["answer"] = "## Findings\n\nNone - no defects found."
    parent = isolated_git_environment({
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(tmp_path),
        **fake_gateway["environment"],
    })
    parent["PATH"] = str(gateway_child.parent) + os.pathsep + parent.get("PATH", os.defpath)
    output = tmp_path / "review.packet"
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "code-review", "--model", "requested-alias",
         "--root", str(repo), "--base", "HEAD^", "--output", str(output)],
        input="Inspect the change", text=True, capture_output=True, env=parent,
    )
    assert result.returncode == 0, result.stderr
    return {"repo": repo, "output": output, "env": parent, "root": root, "gateway": fake_gateway, "tmp": tmp_path}


def writer_command(e):
    rollout = e["tmp"] / "implementer.jsonl"
    rollout.write_text("\n".join(json.dumps(record) for record in [
        {"type": "session_meta", "payload": {"id": "fixture-implementer"}},
        {"type": "turn_context", "payload": {"model": "implementer-model"}},
    ]) + "\n")
    return [sys.executable, str(e["root"] / "scripts/counter-model-receipt.py"),
         "write", "--dir", str(e["tmp"] / "receipts"), "--issue", "2036", "--branch", "fixture",
         "--status", "ran", "--scope", "full", "--review-base", "HEAD^",
         "--implementer-rollout", str(rollout), "--reviewer-gateway-log", str(e["output"]),
         "--review-limitation", "network-unprobed"]


def test_actual_launcher_output_feeds_receipt_writer_and_validator(review_run):
    if shutil.which("git") is None:
        pytest.skip("review binding requires git")
    e = review_run
    packet = json.loads(e["output"].read_text())
    assert packet["identity"] == "claude/actual-upstream"
    assert packet["records"][0]["message"]["model"] == "requested-alias"
    assert [request["path"] for request in e["gateway"]["requests"]] == [
        "/v1/status", "/v1/messages", f"/v1/receipts/{packet['run_id']}/seal", f"/v1/receipts/{packet['run_id']}",
    ]
    result = subprocess.run(
        writer_command(e),
        cwd=e["repo"], env=e["env"], text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    # #2038 review: the writer re-fetches THIS run's receipt with the session
    # bearer; the enforcing fake gateway would 401 anything else.
    final = e["gateway"]["requests"][-1]
    assert final["path"] == f"/v1/receipts/{packet['run_id']}" and "body" not in final
    assert final["headers"]["Authorization"] == "Bearer " + e["gateway"]["environment"]["ANTHROPIC_AUTH_TOKEN"]
    receipts = e["tmp"] / "receipts"
    [receipt_path] = receipts.glob("*.json")
    receipt = json.loads(receipt_path.read_text())
    assert receipt["reviewer"] == "claude/actual-upstream"
    assert receipt["reviewer_evidence"]["kind"] == "gateway_log"
    assert receipt["reviewed_artifact"]["method"] == "read-only-snapshot"
    assert receipt["reviewed_artifact"]["review_delta"] is False
    checked = subprocess.run(
        [sys.executable, str(e["root"] / "scripts/counter-model-receipt.py"),
         "validate", "--required", "--dir", str(receipts)],
        cwd=e["repo"], env=e["env"], text=True, capture_output=True,
    )
    assert checked.returncode == 0, checked.stderr + checked.stdout

    # Second commit on branch `fixture` reviewed against HEAD^ is a delta base and is refused for scope=full (#2137).
    (e["repo"] / "source.py").write_text("answer = 44\n")
    subprocess.run(["git", "-C", str(e["repo"]), "commit", "-qam", "delta change"], env=e["env"], check=True)
    delta_packet_path = e["tmp"] / "review-delta.packet"
    delta_launch = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "code-review", "--model", "requested-alias",
         "--root", str(e["repo"]), "--base", "HEAD^", "--output", str(delta_packet_path)],
        input="Inspect the delta change", text=True, capture_output=True, env=e["env"],
    )
    assert delta_launch.returncode == 0, delta_launch.stderr
    delta_packet = json.loads(delta_packet_path.read_text())
    assert delta_packet["reviewed_artifact"]["review_delta"] is True
    delta_receipts = e["tmp"] / "delta-receipts"
    delta_cmd = [
        arg if arg != str(e["output"]) else str(delta_packet_path)
        for arg in writer_command(e)
    ]
    delta_cmd[delta_cmd.index("--dir") + 1] = str(delta_receipts)
    delta_write = subprocess.run(
        delta_cmd, cwd=e["repo"], env=e["env"], text=True, capture_output=True,
    )
    assert delta_write.returncode != 0, delta_write.stdout
    assert "refuses scope=full on a delta" in delta_write.stderr
    assert not delta_receipts.exists() or list(delta_receipts.glob("*.json")) == []


@pytest.mark.parametrize("case", ["missing-evidence", "foreign-request", "response-mismatch", "forged-snapshot",
                                  "changed-source", "endpoint-unavailable", "same-model", "live-type-mismatch",
                                  "report-differs-from-answer"])
def test_writer_refuses_bad_gateway_output_without_emitting_receipt(review_run, case):
    if shutil.which("git") is None:
        pytest.skip("review binding requires git")
    e = review_run
    command = writer_command(e)
    packet = json.loads(e["output"].read_text())
    if case == "missing-evidence":
        packet["gateway_evidence"] = None
        assert packet["gateway_evidence"] is None
    elif case == "foreign-request":
        packet["gateway_evidence"]["requests"][0]["request_id"] = "99999999-9999-4999-8999-999999999999"
        assert packet["gateway_evidence"] != e["gateway"]["receipt"]
    elif case == "response-mismatch":
        packet["gateway_evidence"]["requests"][0]["response_model"] = "wrong-model"
        assert packet["gateway_evidence"]["requests"][0]["response_model"] != "actual-upstream"
    elif case == "forged-snapshot":
        packet["snapshot_sha256"] = packet["reviewed_artifact"]["snapshot_sha256"] = "0" * 64
        assert packet["snapshot_sha256"] == "0" * 64
    elif case == "changed-source":
        (e["repo"] / "source.py").write_text("unreviewed change\n")
        assert (e["repo"] / "source.py").read_text() == "unreviewed change\n"
    elif case == "endpoint-unavailable":
        e["gateway"]["status"] = 404
        assert e["gateway"]["status"] == 404
    elif case == "report-differs-from-answer":
        # #2038 review: an assistant report with a finding, while the relayed
        # answer (terminal result) says none - the receipt must not count the draft.
        [assistant] = [record for record in packet["records"] if record.get("type") == "assistant"]
        assistant["message"]["content"] = [{"type": "text", "text": "## Findings\n\n### [HIGH] planted defect\n"}]
        assert "None" in packet["answer"] and "planted defect" not in packet["answer"]
    elif case == "live-type-mismatch":
        # #2038 review: the authenticated record says `true` where the retained
        # packet says `1`; Python == calls those equal, the schema does not.
        live = e["gateway"]["receipts"][packet["run_id"]]
        live["requests"][0]["attempts"] = True
        assert live["requests"][0]["attempts"] == packet["gateway_evidence"]["requests"][0]["attempts"]
        assert live["requests"][0]["attempts"] is True
    else:
        rollout = e["tmp"] / "implementer.jsonl"
        rollout.write_text(rollout.read_text().replace("implementer-model", "actual-upstream"))
        assert '"model": "actual-upstream"' in rollout.read_text()
    e["output"].write_text(json.dumps(packet))
    result = subprocess.run(command, cwd=e["repo"], env=e["env"], text=True, capture_output=True)
    assert result.returncode != 0, result.stdout
    assert not (e["tmp"] / "receipts").exists(), "refusal emitted a receipt"


# --- #2036 review fixes (PR #2038 REQUEST_CHANGES at 0bd516cc) ---------------

def test_two_model_case_reaches_the_single_model_rule_only():
    # Precondition: the case's budget accounts for the second attempt, so ONLY
    # the single-model rule can refuse it (review ask 1).
    value = gateway_fixture()
    plant(value, BAD_CASES["two-models"])
    packet = value["gateway_evidence"]
    assert len({request["upstream_model"] for request in packet["requests"]}) == 2
    assert packet["allowance"]["used"] >= value["gateway_status_before"]["usedRequests"] + 2
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.gateway_identity(packet, value["run_id"], value["requested_model"], value["gateway_status_before"])


def test_refetch_that_differs_from_the_seal_is_refused(repo, fake_gateway, gateway_child):
    # The tampered refetch is itself a VALID gateway record (asserted), so only
    # the seal-equals-refetch guard can refuse it (review ask 2).
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    real_post = copilot.gateway_json

    def tamper(environment, path, *, seal=False):
        reply = real_post(environment, path, seal=seal)
        if seal:
            changed = copy.deepcopy(reply)
            changed["allowance"]["used"] += 1
            changed["allowance"]["remaining"] -= 1
            status = {key: fake_gateway["body"][key] for key in (
                "environment", "session_id", "generation", "registration_id", "remainingRequests", "usedRequests")}
            assert changed != reply
            assert copilot.gateway_identity(changed, reply["run_id"], "requested-alias", status)
            fake_gateway["refetch"] = changed
        return reply

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(copilot, "gateway_json", tamper)
        with pytest.raises(copilot.CopilotUnavailable, match="no receipt claimed"):
            copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert "refetch" in fake_gateway, "the refetch was never tampered"


def editing_child(tmp_path, action):
    fake = tmp_path / "claude-edit"
    fake.write_text(f"#!{sys.executable}\n" + '''
import json, os, pathlib, sys
args = sys.argv[1:]
sid = args[args.index('--session-id') + 1]
sys.stdin.read()
''' + action + '''
print(json.dumps({'type': 'result', 'session_id': sid, 'subtype': 'success', 'is_error': False, 'result': 'ok'}))
''')
    fake.chmod(0o755)
    return fake


@pytest.mark.parametrize("where", ["snapshot", "source"])
def test_child_that_changes_snapshot_or_source_is_refused(repo, tmp_path, where):
    # Review ask 4: the post-run recheck is the only thing that can see this.
    # Each edit is made CLEAN (mode restored; source change committed) so the
    # content/identity comparison is what refuses it, not a side check.
    if where == "snapshot":
        action = ("target = pathlib.Path('source.py'); mode = target.stat().st_mode; target.chmod(0o644); "
                  "target.write_text('tampered = 1\\n'); target.chmod(mode)")
    else:
        action = (f"import subprocess; pathlib.Path({str(repo / 'source.py')!r}).write_text('tampered = 1\\n'); "
                  f"subprocess.run(['git', '-C', {str(repo)!r}, 'commit', '-qam', 'tamper'], check=True)")
    parent = {"PATH": os.environ.get("PATH", os.defpath), "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
              "ANTHROPIC_AUTH_TOKEN": "fixture-auth"}
    before = (repo / "source.py").read_text()
    with pytest.raises(copilot.CopilotUnavailable, match="changed during child run"):
        copilot.launch(repo, "question", "requested-alias", parent, binary=str(editing_child(tmp_path, action)))
    if where == "source":
        assert (repo / "source.py").read_text() != before, "fixture never changed the source"


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_gateway_key_in_child_output_is_refused_with_no_packet(repo, tmp_path, fake_gateway, stream):
    # Review ask 5 (required by the wave gate): the child can read its key from
    # /proc/self/environ. Either stream carrying it refuses before any write.
    if stream == "stdout":
        leak = ("print(json.dumps({'type': 'result', 'session_id': sid, 'subtype': 'success', "
                "'is_error': False, 'result': 'key=' + os.environ['ANTHROPIC_AUTH_TOKEN']})); sys.exit(0)")
    else:
        leak = "print('debug ' + os.environ['ANTHROPIC_AUTH_TOKEN'], file=sys.stderr)"
    child = editing_child(tmp_path, leak)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "claude").symlink_to(child)
    parent = {"PATH": str(bindir) + os.pathsep + os.environ.get("PATH", os.defpath),
              "HOME": str(tmp_path), **fake_gateway["environment"]}
    output = tmp_path / "ask.packet"
    result = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "ask", "--model", "requested-alias",
         "--root", str(repo), "--output", str(output)],
        input="question", text=True, capture_output=True, env=parent,
    )
    assert result.returncode == 3, result.stderr
    assert not output.exists(), "a packet was written despite the leaked key"
    assert fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"] not in result.stdout + result.stderr
    # Precondition: the refusal came from the token check, not an earlier failure.
    with pytest.raises(copilot.CopilotUnavailable, match="carried the gateway credential"):
        copilot.launch(repo, "question", "requested-alias", parent, binary=str(child))


ERROR_CASES = json.loads((Path(__file__).parent / "fixtures/copilot/gateway-error-cases.fixture").read_text())


@pytest.mark.parametrize("case", ERROR_CASES)
def test_validate_reports_a_non_refusal_as_error_never_bad_or_good(case, tmp_path):
    # Review ask 3: only CopilotUnavailable is BAD (exit 3); anything else is
    # ERROR (exit 4), so a crash can no longer pass for a refusal.
    root = Path(__file__).resolve().parents[1]
    value = gateway_fixture()
    plant(value, ERROR_CASES[case])
    packet = tmp_path / "packet.fixture"
    packet.write_text(json.dumps(value))
    result = subprocess.run([sys.executable, str(COPILOT_RUN), "validate", "--input", str(packet)],
                            text=True, capture_output=True)
    assert result.returncode == 4
    assert "COPILOT_RUN: error" in result.stderr and "no receipt claimed" not in result.stderr
    (tmp_path / "case").mkdir()
    (tmp_path / "case" / "case.fixture").write_text(json.dumps({"case": case}))
    control = subprocess.run([sys.executable, str(root / "controls/copilot-run/run-case.py"), str(tmp_path / "case"),
                              str(COPILOT_RUN)], text=True, capture_output=True)
    assert control.stdout.strip() == "COPILOT_CONTROL: ERROR"


def test_private_temporary_is_0700_and_removed():
    with copilot.private_temporary("cpp-copilot-test-") as directory:
        assert directory.is_dir()
        assert directory.stat().st_mode & 0o777 == 0o700
    assert not directory.exists()


@pytest.mark.parametrize("where", ["plain", "worktree", "git-objects", "linked-worktree", "symlink-into-checkout"])
def test_private_temporary_refuses_any_location_inside_git(repo, tmp_path, monkeypatch, where):
    # #2038 review: a `git rev-parse` probe read ".git/objects" (non-zero exit)
    # as isolation. The walk resolves first, then refuses a `.git` component or
    # any ancestor holding a `.git` entry.
    if shutil.which("git") is None:
        pytest.skip("fixture checkouts require git")
    if where == "plain":
        base = tmp_path / "outside"
        base.mkdir()
    elif where == "worktree":
        base = repo / "scratch"
        base.mkdir()
    elif where == "git-objects":
        base = repo / ".git" / "objects"
        assert base.is_dir(), "fixture must have real Git metadata"
    elif where == "linked-worktree":
        linked = tmp_path / "linked"
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "scratch-wt", str(linked)], check=True)
        assert (linked / ".git").is_file(), "fixture must be a linked worktree (.git file)"
        base = linked / "tmp"
        base.mkdir()
    else:
        inside = repo / "scratch"
        inside.mkdir()
        base = tmp_path / "tmp-link"
        base.symlink_to(inside)
        assert base.is_symlink() and base.resolve() == inside.resolve()
    monkeypatch.setattr(copilot.tempfile, "tempdir", str(base))
    before = sorted(base.iterdir())
    if where == "plain":
        with copilot.private_temporary("cpp-copilot-test-") as directory:
            assert directory.parent == base.resolve()
            assert directory.stat().st_mode & 0o777 == 0o700
    else:
        with pytest.raises(copilot.CopilotUnavailable, match="inside a git worktree or its .git"):
            with copilot.private_temporary("cpp-copilot-test-"):
                pass
    assert sorted(base.iterdir()) == before, "refusal or cleanup left a directory behind"


# --- Producer-pair qualification harness (#2036; wave ruling b) --------------
# The REAL fixture is the Kyle #3009 PR3 producer output, committed byte-for-byte
# and pinned to the final PR3 commit (or the merged kyle main sha) - never a
# branch sha. Its provenance lives in a sidecar, and the git blob of the file is
# checked against it. Until it is committed only the real-producer test skips;
# the constructed synthetic fixture runs the same harness now, so the skip cannot
# hide a broken harness. The PR stays DRAFT while that skip exists.
FIXTURES = Path(__file__).parent / "fixtures/copilot"
PRODUCER_SYNTHETIC = FIXTURES / "producer-synthetic.fixture"
PRODUCER_REAL = FIXTURES / "producer-kyle.fixture"
AWAITING_REAL_PRODUCER = "awaiting the Kyle #3009 PR3 final producer fixture"


def provenance(path):
    return json.loads(path.with_suffix(".provenance").read_text())


def git_blob(path):
    content = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def qualify_producer(path):
    """Accept the producer's sealed receipt against its own before-run status,
    projected by the production gateway_status(); refuse the same receipt with a
    response-model mismatch. Returns the identity."""
    document = json.loads(path.read_text())
    assert set(document) == {"before_status", "receipt"}, "fixture is not the {before_status, receipt} shape"
    status = copilot.gateway_status(document["before_status"])
    receipt = document["receipt"]
    requested = receipt["requests"][0]["requested_model"]
    identity = copilot.gateway_identity(copy.deepcopy(receipt), receipt["run_id"], requested, status)
    mismatch = copy.deepcopy(receipt)
    mismatch["requests"][0]["response_model"] = requested + "-mismatch"
    assert mismatch["requests"][0]["response_model"] != mismatch["requests"][0]["upstream_model"]
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.gateway_identity(mismatch, receipt["run_id"], requested, status)
    return identity


def test_synthetic_producer_record_qualifies():
    assert provenance(PRODUCER_SYNTHETIC)["kind"] == "synthetic", "the runnable fixture must be labelled synthetic"
    assert qualify_producer(PRODUCER_SYNTHETIC) == "claude/synthetic-upstream-1"


#: The pin, set ONLY when the final Kyle #3009 PR3 commit (or the merged kyle
#: main sha) is known - never a branch sha. Independent of the fixture file:
#: a sidecar shipped beside the fixture could certify itself (#2038 review).
PINNED_PRODUCER = {
    "commit": "92fd7a0d0660a85f1a499cca1c775e6d0a5563b5",
    "path": "copilot_gateway/test/fixtures/cpp-receipt-producer.json",
    "blob": "7e6cac39ac916f5194578dd14569aa556f1249f0",
}
KYLE_PRODUCER_PATH = "copilot_gateway/test/fixtures/cpp-receipt-producer.json"


def real_producer_verdict(fixture, pinned):
    """Skip only when NEITHER half of the pin is present; a half-applied pin
    (constants without the file, or the file without constants) FAILS."""
    present = fixture.exists()
    is_pinned = all(pinned.get(key) for key in ("commit", "path", "blob"))
    if not present and not any(pinned.get(key) for key in ("commit", "path", "blob")):
        pytest.skip(AWAITING_REAL_PRODUCER)
    assert present and is_pinned, (
        f"half-applied producer pin: fixture present={present}, constants set={is_pinned} - "
        "the fixture file and all three pinned constants land together")
    assert re.fullmatch(r"[0-9a-f]{40}", pinned["commit"]), "pin a full commit sha"
    assert pinned["path"] == KYLE_PRODUCER_PATH
    assert git_blob(fixture) == pinned["blob"], "fixture bytes differ from the pinned producer blob"
    return qualify_producer(fixture)


def test_real_kyle_producer_fixture_qualifies():
    assert real_producer_verdict(PRODUCER_REAL, PINNED_PRODUCER).startswith("claude/")


@pytest.mark.parametrize("shape", ["neither", "file-only", "constants-only", "both", "both-wrong-bytes"])
def test_real_producer_pairing_rule(tmp_path, shape):
    # Negative control for the skip and for a half-applied post-PR3 delta.
    fixture = tmp_path / "producer-kyle.fixture"
    if shape in ("file-only", "both", "both-wrong-bytes"):
        fixture.write_bytes(PRODUCER_SYNTHETIC.read_bytes())
    pinned = {"commit": None, "path": None, "blob": None}
    if shape in ("constants-only", "both", "both-wrong-bytes"):
        blob = git_blob(PRODUCER_SYNTHETIC) if shape != "both-wrong-bytes" else "0" * 40
        pinned = {"commit": "c" * 40, "path": KYLE_PRODUCER_PATH, "blob": blob}
    assert fixture.exists() == (shape in ("file-only", "both", "both-wrong-bytes"))
    if shape == "neither":
        with pytest.raises(pytest.skip.Exception, match=AWAITING_REAL_PRODUCER):
            real_producer_verdict(fixture, pinned)
        return
    try:
        if shape == "both":
            assert real_producer_verdict(fixture, pinned) == "claude/synthetic-upstream-1"
            return
        with pytest.raises(AssertionError):
            real_producer_verdict(fixture, pinned)
    except pytest.skip.Exception:
        pytest.fail(f"{shape}: a half-applied or mismatched pin SKIPPED instead of failing")


def test_qualification_refuses_a_fixture_in_another_shape(tmp_path):
    document = json.loads(PRODUCER_SYNTHETIC.read_text())
    broken = tmp_path / "producer.fixture"
    broken.write_text(json.dumps(document["receipt"]))
    with pytest.raises(AssertionError, match="before_status, receipt"):
        qualify_producer(broken)


def test_qualification_refuses_a_before_status_without_budget(tmp_path):
    document = json.loads(PRODUCER_SYNTHETIC.read_text())
    del document["before_status"]["usedRequests"]
    broken = tmp_path / "producer.fixture"
    broken.write_text(json.dumps(document))
    with pytest.raises(copilot.CopilotUnavailable):
        qualify_producer(broken)


@pytest.mark.parametrize("change", [
    {"usedRequests": None}, {"usedRequests": "1"}, {"usedRequests": -1},
    {"registration_id": "not-a-registration-uuid"},
])
def test_malformed_preflight_status_spends_no_request(repo, fake_gateway, gateway_child, change):
    # #2038 review: anything gateway_identity() will refuse after dispatch is
    # refused BEFORE launch, so /v1/status is the only request made.
    fake_gateway["body"] = {**fake_gateway["body"], **change}
    for key, value in change.items():
        assert fake_gateway["body"][key] == value
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert [request["path"] for request in fake_gateway["requests"]] == ["/v1/status"]


def test_a_neighbouring_runs_requests_stay_out_of_this_runs_receipt(repo, fake_gateway, gateway_child):
    # #2038 review: audit records are per run; a concurrent run in the same
    # session is counted in the session allowance but never sealed here.
    neighbour = "deadbeef-0000-4000-8000-000000000000"
    fake_gateway["audit"][neighbour] = [{
        "request_id": "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee", "provider": "github-copilot",
        "requested_model": "requested-alias", "upstream_model": "neighbour-upstream",
        "response_model": "neighbour-upstream", "initiator": "user", "attempts": 1, "outcome": "ok",
    }]
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    result = copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    sealed = result["gateway_evidence"]
    assert sealed["run_id"] == result["run_id"] != neighbour
    assert [request["upstream_model"] for request in sealed["requests"]] == ["actual-upstream"]
    assert result["identity"] == "claude/actual-upstream"


def test_the_fake_gateway_refuses_a_missing_bearer(fake_gateway):
    # Precondition for every gateway test above: the fixture actually enforces
    # the bearer, so a launcher or writer that dropped it would go red.
    environment = dict(fake_gateway["environment"], ANTHROPIC_AUTH_TOKEN="wrong-session-key")
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.gateway_json(environment, "/v1/status")
    assert fake_gateway["requests"][-1]["headers"]["Authorization"] == "Bearer wrong-session-key"


@pytest.mark.parametrize("inside", [False, True])
def test_private_temporary_honours_tmpdir_from_the_environment(repo, tmp_path, inside):
    # #2038 review: placement comes from TMPDIR in a FRESH process, not from an
    # in-process tempfile.tempdir assignment.
    if shutil.which("git") is None:
        pytest.skip("fixture checkouts require git")
    base = (repo / "scratch") if inside else (tmp_path / "outside-tmp")
    base.mkdir()
    root = Path(__file__).resolve().parents[1]
    probe = (
        "import sys; sys.path.insert(0, sys.argv[1]); from lib import copilot\n"
        "try:\n"
        "    with copilot.private_temporary('cpp-copilot-env-') as d: print('PLACED', d.parent)\n"
        "except copilot.CopilotUnavailable as e: print('REFUSED', e)\n"
    )
    environment = {key: value for key, value in os.environ.items() if key not in ("TMPDIR", "TEMP", "TMP")}
    environment["TMPDIR"] = str(base)
    out = subprocess.run([sys.executable, "-c", probe, str(root)], env=environment,
                         capture_output=True, text=True, check=True).stdout
    if inside:
        assert out.startswith("REFUSED") and "inside a git worktree or its .git" in out
    else:
        assert out.strip() == f"PLACED {base.resolve()}"


def test_seal_and_refetch_must_agree_in_json_type_not_just_python_equality(repo, fake_gateway, gateway_child):
    # #2038 review: a seal reply carrying `attempts: true` and a refetch with
    # `attempts: 1` are == in Python; only the refetch was schema-checked.
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    real = copilot.gateway_json

    def seal_with_a_boolean(environment, path, *, seal=False):
        reply = real(environment, path, seal=seal)
        if seal:
            reply = copy.deepcopy(reply)
            reply["requests"][0]["attempts"] = True
            assert reply["requests"][0]["attempts"] == 1 and reply["requests"][0]["attempts"] is True
        return reply

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(copilot, "gateway_json", seal_with_a_boolean)
        with pytest.raises(copilot.CopilotUnavailable, match="no receipt claimed"):
            copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))


def test_same_json_is_type_sensitive():
    assert copilot.same_json({"a": 1, "b": [2]}, {"b": [2], "a": 1})
    assert not copilot.same_json({"a": 1}, {"a": True})
    assert not copilot.same_json({"a": 1}, {"a": 1.0})


@pytest.mark.parametrize("policy", [
    {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "touch marker"}]}]}},
    "not json", ["a list"],
], ids=["hooks", "unreadable", "not-an-object"])
def test_managed_policy_with_hooks_refuses_before_launch(repo, tmp_path, monkeypatch, policy):
    # #2038 review pass 2: managed hooks run regardless of the child's flags,
    # so the launcher refuses before any snapshot or child exists.
    managed = tmp_path / "managed-settings.json"
    managed.write_text(policy if isinstance(policy, str) else json.dumps(policy))
    assert managed.is_file()
    monkeypatch.setattr(copilot, "MANAGED_SETTINGS_PATHS", (managed,))
    marker = tmp_path / "child-ran"
    child = editing_child(tmp_path, f"pathlib.Path({str(marker)!r}).write_text('ran')")
    parent = {"PATH": os.environ.get("PATH", os.defpath), "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
              "ANTHROPIC_AUTH_TOKEN": "fixture-auth"}
    with pytest.raises(copilot.CopilotUnavailable, match="managed Claude policy"):
        copilot.launch(repo, "question", "requested-alias", parent, binary=str(child))
    assert not marker.exists(), "the child ran despite managed hooks"


def test_managed_policy_without_hooks_does_not_refuse(repo, tmp_path, monkeypatch):
    managed = tmp_path / "managed-settings.json"
    managed.write_text(json.dumps({"permissions": {"deny": ["Bash"]}}))
    monkeypatch.setattr(copilot, "MANAGED_SETTINGS_PATHS", (managed, tmp_path / "absent.json"))
    copilot.refuse_managed_hooks()


def test_allowance_check_is_a_session_total_claim_only():
    # #2038 review pass 2 (finding 5, documented, not fixed here): the sealed
    # allowance is SESSION-wide. A record where this run's attempt went
    # uncounted but a neighbouring run spent one request has the same totals,
    # so it is accepted. A per-run sealed charge count is a producer-contract
    # ask (Kyle #3009), not something CPP can derive from this record.
    value = gateway_fixture()
    packet, status = value["gateway_evidence"], value["gateway_status_before"]
    attempts = sum(request["attempts"] for request in packet["requests"])
    assert packet["allowance"]["used"] >= status["usedRequests"] + attempts
    assert copilot.gateway_identity(packet, value["run_id"], value["requested_model"], status)


def test_an_oversized_but_valid_status_is_refused_by_the_size_guard(repo, fake_gateway, gateway_child):
    # #2038 review pass 3: an all-'x' body fails JSON parsing anyway, so it
    # cannot show the transport size guard. A VALID status padded with JSON
    # whitespace to one byte over the limit can only be refused by size.
    document = json.dumps(fake_gateway["body"])
    padded = (document[:-1] + " " * (262145 - len(document)) + "}").encode()
    assert len(padded) == 262145 and json.loads(padded) == fake_gateway["body"]
    fake_gateway["body"] = padded
    parent = {"PATH": os.environ.get("PATH", os.defpath), **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.run_with_evidence(repo, "question", "requested-alias", parent, binary=str(gateway_child))
    assert statuses_only(fake_gateway) == ["/v1/status"]


def receipt_module():
    import importlib.util
    source = Path(__file__).resolve().parents[1] / "scripts/counter-model-receipt.py"
    spec = importlib.util.spec_from_file_location("cm_receipt_for_enrolment", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("claim", ["evidence-kind", "artifact-method"])
def test_finish_enrolment_applies_the_gateway_schema_guard(claim):
    # #2038 review pass 3: enrolment (what flow-finish-gate.sh calls) used its
    # own predicate, so a schema-1 receipt claiming gateway evidence ONLY via a
    # read-only-snapshot artifact passed enrolment while validate refused it.
    receipt = json.loads((Path(__file__).parent / "fixtures/copilot/receipt.fixture").read_text())
    module = receipt_module()
    assert module.gateway_claim(receipt) and receipt["schema"] == 5
    receipt["schema"] = 1
    receipt.pop("counts_by_kind", None)
    if claim == "evidence-kind":
        receipt["reviewer_evidence"]["thread_id"] = "legacy-thread"
        receipt["reviewer_evidence"]["rollout"] = "legacy-rollout"
        assert receipt["reviewer_evidence"]["kind"] == "gateway_log"
    else:
        del receipt["reviewer_evidence"]
        assert receipt["reviewed_artifact"]["method"] == "read-only-snapshot"
    assert module.gateway_claim(receipt), "precondition: the receipt still claims gateway evidence"
    problems = module.required_review_problems(receipt)
    assert any("gateway evidence requires schema 5" in problem for problem in problems), problems


def test_managed_policy_lookup_ignores_a_working_directory_decoy(tmp_path, monkeypatch):
    # #2038 review pass 3: the Windows path was RELATIVE on POSIX, so this decoy
    # under the cwd forced a refusal. Only the platform's absolute path counts.
    decoy = tmp_path / "C:" / "ProgramData" / "ClaudeCode" / "managed-settings.json"
    decoy.parent.mkdir(parents=True)
    decoy.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
    monkeypatch.chdir(tmp_path)
    assert Path("C:/ProgramData/ClaudeCode/managed-settings.json").is_file(), "decoy must resolve from the cwd"
    assert all(path.is_absolute() for path in copilot.managed_settings_paths())
    if any(path.exists() for path in copilot.managed_settings_paths()):
        pytest.skip("this host has real managed policy; the decoy check needs a clean host")
    copilot.refuse_managed_hooks()


@pytest.mark.parametrize("platform,expected", [
    ("linux", "/etc/claude-code/managed-settings.json"),
    ("darwin", "/Library/Application Support/ClaudeCode/managed-settings.json"),
])
def test_managed_policy_path_is_the_platforms_own(platform, expected):
    assert [str(path) for path in copilot.managed_settings_paths(platform)] == [expected]


def test_temp_refusal_names_the_git_marker_it_found(tmp_path, monkeypatch):
    # #2038 review pass 3: conservative by design - any .git entry counts, even
    # an unrelated plain file - so the diagnostic must say which one.
    base = tmp_path / "plain"
    base.mkdir()
    (tmp_path / ".git").write_text("not a git pointer\n")
    assert (tmp_path / ".git").is_file()
    monkeypatch.setattr(copilot.tempfile, "tempdir", str(base))
    with pytest.raises(copilot.CopilotUnavailable, match=re.escape(f"a .git entry at {(tmp_path / '.git').resolve()}")):
        with copilot.private_temporary("cpp-copilot-test-"):
            pass


# --------------------------------------------------------------------------- #
# #2065 - /copilot:status and /copilot:exec controls, stdin transport, pgid
# cleanup, strict JSON, and unified exit-3 --timeout validation
# --------------------------------------------------------------------------- #


def _make_exec_claude(tmp_path: Path, body: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "claude"
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(0o700)
    return script


def test_status_cli_ready_plain_and_json_without_credential_echo(fake_gateway, tmp_path):
    cli = _make_exec_claude(tmp_path, "raise SystemExit(0)")
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    plain = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert plain.returncode == 0, plain.stderr
    assert "COPILOT_STATUS: ready" in plain.stdout
    assert "remaining=3" in plain.stdout
    assert fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"] not in (plain.stdout + plain.stderr)

    as_json = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status", "--json"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert as_json.returncode == 0, as_json.stderr
    data = json.loads(as_json.stdout)
    assert data["schema"] == "copilot-status/1"
    assert data["ready"] is True
    assert data["remaining_requests"] == 3
    assert data["used_requests"] == 1
    assert data["limit_requests"] == 4
    assert fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"] not in (as_json.stdout + as_json.stderr)


@pytest.mark.parametrize(
    ("status_http", "payload", "expected_substr"),
    [
        (503, b"PLANTED_RAW_503_BODY", "HTTP 503"),
        (
            200,
            json.dumps({
                "enabled": False, "remainingRequests": 3, "usedRequests": 1,
                "environment": "dev", "session_id": 17, "generation": 3,
                "registration_id": "44444444-4444-4444-8444-444444444444",
                "detail": "PLANTED_DISABLED_SECRET",
            }).encode(),
            "copilot gateway disabled",
        ),
        (
            200,
            json.dumps({
                "remainingRequests": 0, "usedRequests": 4,
                "environment": "dev", "session_id": 17, "generation": 3,
                "registration_id": "44444444-4444-4444-8444-444444444444",
                "detail": "PLANTED_QUOTA_SECRET",
            }).encode(),
            "exhausted",
        ),
        (
            200,
            b'{"remainingRequests":3,"remainingRequests":9,"usedRequests":1,'
            b'"environment":"dev","session_id":17,"generation":3,'
            b'"registration_id":"44444444-4444-4444-8444-444444444444","s":"PLANTED_DUP_SECRET"}',
            "duplicate JSON keys",
        ),
        (
            200,
            b'{"remainingRequests":NaN,"usedRequests":1,"environment":"dev",'
            b'"session_id":17,"generation":3,"registration_id":"44444444-4444-4444-8444-444444444444"}',
            "nonstandard JSON constant",
        ),
        (
            200,
            json.dumps({
                "remainingRequests": 3, "usedRequests": 1, "environment": "dev",
                "session_id": 17, "generation": 3,
                "registration_id": "44444444-4444-4444-8444-444444444444",
                "premium": {"state": "exhausted", "detail": "PLANTED_PREM_SECRET"},
            }).encode(),
            "exhausted",
        ),
    ],
    ids=["http-503", "disabled", "quota-zero", "duplicate-key", "nan-constant", "premium-exhausted"],
)
def test_status_refuses_by_name_without_echoing_raw_body_or_token(
    fake_gateway, tmp_path, status_http, payload, expected_substr,
):
    cli = _make_exec_claude(tmp_path, "raise SystemExit(0)")
    fake_gateway["status"] = status_http
    fake_gateway["body"] = payload
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    res = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status", "--json"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "COPILOT_STATUS: refused;" in res.stderr
    assert expected_substr in res.stderr
    assert res.stdout == ""
    combined = res.stdout + res.stderr
    for secret in (
        fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"],
        "PLANTED_RAW_503_BODY",
        "PLANTED_DISABLED_SECRET",
        "PLANTED_QUOTA_SECRET",
        "PLANTED_DUP_SECRET",
        "PLANTED_PREM_SECRET",
    ):
        assert secret not in combined


def test_status_refuses_missing_env_and_missing_cli(tmp_path):
    res_env = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status"],
        cwd=tmp_path, env={"PATH": os.environ.get("PATH", os.defpath), "TMPDIR": str(tmp_path)},
        text=True, capture_output=True, check=False,
    )
    assert res_env.returncode == 3
    assert "COPILOT_STATUS: refused;" in res_env.stderr

    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    assert shutil.which("claude", path=str(empty_bin)) is None
    res_cli = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status"],
        cwd=tmp_path,
        env={
            "PATH": str(empty_bin),
            "TMPDIR": str(tmp_path),
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
            "ANTHROPIC_AUTH_TOKEN": "fixture-token",
        },
        text=True, capture_output=True, check=False,
    )
    assert res_cli.returncode == 3
    assert "Claude CLI unavailable" in res_cli.stderr


def test_exec_runs_in_greenfield_cwd_with_large_stdin_and_scrubbed_env(fake_gateway, tmp_path):
    """#2065: exec works in a non-repo cwd, delivers >185 KB prompt via stdin (never argv),
    scrubs parent secrets, modifies cwd, and verifies sealed gateway identity."""
    greenfield = tmp_path / "greenfield"
    greenfield.mkdir()
    out_pkt = tmp_path / "exec.packet"
    record_file = tmp_path / "child-record.json"
    cli = _make_exec_claude(
        tmp_path,
        "import json, os, pathlib, sys, urllib.request\n"
        "prompt = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        f"pathlib.Path({str(record_file)!r}).write_text(json.dumps({{\n"
        "    'prompt_len': len(prompt),\n"
        "    'argv': args,\n"
        "    'cwd': os.getcwd(),\n"
        "    'has_api_key': 'ANTHROPIC_API_KEY' in os.environ,\n"
        "    'has_gh_token': 'GITHUB_TOKEN' in os.environ,\n"
        "}))\n"
        "pathlib.Path('created.txt').write_text('from-exec\\n')\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "k, v = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(':', 1)\n"
        "req = urllib.request.Request(\n"
        "    base + '/v1/messages',\n"
        "    data=json.dumps({'model': model}).encode(),\n"
        "    headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN'],\n"
        "             'Content-Type': 'application/json', k.strip(): v.strip()},\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=10) as r: r.read()\n"
        "print(json.dumps({'type': 'assistant', 'session_id': sid, 'message': {\n"
        "    'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Write', 'input': {}}],\n"
        "}}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'Created created.txt'}))\n",
    )
    large_prompt = "Implement feature:\n" + ("# " + "x" * 98 + "\n") * 2000
    assert len(large_prompt.encode("utf-8")) > 185_000
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        "GITHUB_TOKEN": "planted-gh-secret",
        **fake_gateway["environment"],
    }
    res = subprocess.run(
        [
            sys.executable, str(COPILOT_RUN), "exec",
            "--model", "requested-alias",
            "--cwd", str(greenfield),
            "--output", str(out_pkt),
            "--timeout", "30",
        ],
        input=large_prompt, cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert (greenfield / "created.txt").read_text() == "from-exec\n"
    rec = json.loads(record_file.read_text())
    assert rec["prompt_len"] == len(large_prompt)
    assert all(len(a) < 1024 for a in rec["argv"])
    assert rec["cwd"] == str(greenfield.resolve())
    assert rec["has_api_key"] is False and rec["has_gh_token"] is False

    pkt = json.loads(out_pkt.read_text())
    assert pkt["schema"] == "copilot-exec/1"
    assert pkt["verb"] == "exec"
    assert pkt["identity"] == "claude/actual-upstream"
    assert pkt["tools"] == ["Write"]
    assert pkt["answer"] == "Created created.txt"
    val = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "validate", "--input", str(out_pkt)],
        cwd=tmp_path, text=True, capture_output=True, check=False,
    )
    assert val.returncode == 0, val.stdout + val.stderr


def test_exec_refuses_incomplete_stdin_delivery(fake_gateway, tmp_path):
    """#2065: if child exits 0 before reading a large stdin prompt, refuse rather than accepting partial input."""
    work = tmp_path / "work"
    work.mkdir()
    cli = _make_exec_claude(
        tmp_path,
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        "sys.stdin.close()\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'ignored stdin'}))\n",
    )
    huge_prompt = "P" * 300_000
    parent = {"PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}", **fake_gateway["environment"]}
    with pytest.raises(copilot.CopilotUnavailable, match="before receiving full stdin prompt"):
        copilot.run_exec(work, huge_prompt, "requested-alias", parent, binary=str(cli), timeout=15)


_PROC_ROOT = Path("/proc")
_GONE_PROC_STATES = frozenset({"Z", "X", "x"})


def _read_proc_stat(pid: int, *, proc_root: Path = _PROC_ROOT) -> tuple[str, str]:
    """Read `(state, starttime)` from `<proc_root>/<pid>/stat`, anchored after `comm`."""
    raw = (proc_root / str(pid) / "stat").read_text()
    fields = raw[raw.rindex(")") + 2 :].split()
    return fields[0], fields[19]


def _process_gone(
    pid: int,
    *,
    expected_starttime: str | None = None,
    proc_root: Path = _PROC_ROOT,
) -> tuple[bool, str]:
    """Return `(gone, detail)` for `pid`, validating identity before `waitpid` when
    `/proc` and `expected_starttime` are available, treating unreaped zombies as gone,
    and failing closed on unexpected `/proc` read errors (#2122)."""
    if pid <= 0:
        raise ValueError(f"pid must be positive, got {pid}")

    if proc_root.is_dir() and expected_starttime is not None:
        try:
            state, starttime = _read_proc_stat(pid, proc_root=proc_root)
        except (FileNotFoundError, ProcessLookupError):
            return True, "absent from /proc"
        except (OSError, ValueError, IndexError) as exc:
            return False, f"unreadable /proc/{pid}/stat ({type(exc).__name__})"
        if starttime != expected_starttime:
            return True, f"pid recycled (starttime {starttime} != {expected_starttime})"
        if state in _GONE_PROC_STATES:
            try:
                waited_pid, _status = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                return True, f"state={state}"
            if waited_pid == pid:
                return True, "reaped via waitpid"
            return True, f"state={state}"
        return False, f"state={state}"

    try:
        waited_pid, _status = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        if waited_pid == pid:
            return True, "reaped via waitpid"
        return False, "direct child running"

    if proc_root.is_dir():
        try:
            state, _starttime = _read_proc_stat(pid, proc_root=proc_root)
        except (FileNotFoundError, ProcessLookupError):
            return True, "absent from /proc"
        except (OSError, ValueError, IndexError) as exc:
            return False, f"unreadable /proc/{pid}/stat ({type(exc).__name__})"
        if state in _GONE_PROC_STATES:
            return True, f"state={state}"
        return False, f"state={state}"

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True, "ProcessLookupError"
    except PermissionError:
        return False, "PermissionError"
    return False, "alive (kill 0)"


def _wait_process_gone(
    pid: int,
    *,
    timeout: float = 5.0,
    interval: float = 0.02,
    expected_starttime: str | None = None,
    proc_root: Path = _PROC_ROOT,
) -> tuple[bool, str]:
    """Poll `_process_gone` until `pid` is confirmed gone or `timeout` elapses."""
    deadline = time.monotonic() + timeout
    gone, detail = _process_gone(pid, expected_starttime=expected_starttime, proc_root=proc_root)
    while not gone and time.monotonic() < deadline:
        time.sleep(min(interval, max(0.0, deadline - time.monotonic())))
        gone, detail = _process_gone(pid, expected_starttime=expected_starttime, proc_root=proc_root)
    return gone, detail


def _kill_if_same_process(
    pid: int,
    expected_starttime: str | None,
    *,
    proc_root: Path = _PROC_ROOT,
) -> None:
    """Best-effort SIGKILL cleanup only when `/proc` proves `pid` still has `expected_starttime`."""
    if pid <= 0 or expected_starttime is None or not proc_root.is_dir():
        return
    with contextlib.suppress(OSError, ValueError, IndexError):
        state, current_start = _read_proc_stat(pid, proc_root=proc_root)
        if current_start == expected_starttime and state not in _GONE_PROC_STATES:
            os.kill(pid, signal.SIGKILL)


def _read_pid_metadata(pid_file: Path) -> tuple[int, str | None]:
    if not pid_file.is_file():
        return 0, None
    try:
        gc_info = json.loads(pid_file.read_text())
        pid = int(gc_info["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0, None
    starttime = gc_info.get("starttime")
    return (pid if pid > 0 else 0), (starttime if isinstance(starttime, str) else None)


@contextlib.contextmanager
def _grandchild_fixture(tmp_path: Path, *, kill_grandchild: bool):
    """Spawn a parent subprocess that launches a SIGTERM-ignoring grandchild, waits for its
    handler-ready handshake, optionally SIGKILLs it without reaping yet, and tears down cleanly."""
    pid_file = tmp_path / "fixture-gc.json"
    err_file = tmp_path / "fixture.stderr"
    parent_code = (
        "import contextlib, json, os, pathlib, subprocess, sys\n"
        "gc_code = (\n"
        "    'import signal, sys, time; '\n"
        "    'signal.signal(signal.SIGTERM, signal.SIG_IGN); '\n"
        "    'print(\"ready\", flush=True); sys.stdout.close(); '\n"
        "    'time.sleep(60)'\n"
        ")\n"
        "gc = subprocess.Popen([sys.executable, '-c', gc_code],\n"
        "                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,\n"
        "                      stderr=subprocess.DEVNULL, text=True)\n"
        "try:\n"
        "    assert gc.stdout is not None and gc.stdout.readline().strip() == 'ready'\n"
        "    gc.stdout.close()\n"
        "    gc_start = None\n"
        "    if pathlib.Path('/proc').is_dir():\n"
        "        raw = pathlib.Path(f'/proc/{gc.pid}/stat').read_text()\n"
        "        gc_start = raw[raw.rindex(')') + 2:].split()[19]\n"
        f"    if {kill_grandchild!r}:\n"
        "        gc.kill()\n"
        f"    target = pathlib.Path({str(pid_file)!r})\n"
        "    tmp = target.with_suffix('.tmp')\n"
        "    tmp.write_text(json.dumps({'pid': gc.pid, 'starttime': gc_start}))\n"
        "    os.replace(tmp, target)\n"
        "    sys.stdin.read()\n"
        "finally:\n"
        "    with contextlib.suppress(OSError):\n"
        "        gc.kill()\n"
        "    with contextlib.suppress(OSError, subprocess.TimeoutExpired):\n"
        "        gc.wait(timeout=5)\n"
    )
    gc_pid = 0
    gc_starttime: str | None = None
    released = False
    with err_file.open("w", encoding="utf-8") as err_handle:
        parent = subprocess.Popen(
            [sys.executable, "-c", parent_code],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=err_handle,
            text=True,
        )

    def _release() -> None:
        nonlocal released
        if released:
            return
        released = True
        if parent.stdin is not None:
            with contextlib.suppress(OSError):
                parent.stdin.close()

    try:
        deadline = time.monotonic() + 5.0
        while not pid_file.is_file() and time.monotonic() < deadline:
            if parent.poll() is not None:
                raise AssertionError(
                    f"grandchild fixture exited early (rc={parent.returncode}): {err_file.read_text()}"
                )
            time.sleep(0.01)
        assert pid_file.is_file(), f"grandchild fixture timed out before handshake: {err_file.read_text()}"
        gc_pid, gc_starttime = _read_pid_metadata(pid_file)
        assert gc_pid > 0
        yield gc_pid, gc_starttime, _release
    finally:
        _release()
        try:
            parent.wait(timeout=5)
        except subprocess.TimeoutExpired:
            parent.kill()
            parent.wait(timeout=5)
        if gc_pid > 0:
            gone, _ = _process_gone(gc_pid, expected_starttime=gc_starttime)
            if not gone:
                _kill_if_same_process(gc_pid, gc_starttime)


def test_exec_kills_entire_process_group_independent_of_leader_liveness(fake_gateway, tmp_path):
    """#2065/#2122: orphaned grandchild spawned before leader exits is killed by process-group cleanup."""
    work = tmp_path / "work"
    work.mkdir()
    pid_file = tmp_path / "grandchild.pid"
    cli = _make_exec_claude(
        tmp_path,
        "import json, os, pathlib, subprocess, sys, urllib.request\n"
        "_ = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        "gc_code = (\n"
        "    'import signal, sys, time; '\n"
        "    'signal.signal(signal.SIGTERM, signal.SIG_IGN); '\n"
        "    'print(\"ready\", flush=True); sys.stdout.close(); '\n"
        "    'time.sleep(60)'\n"
        ")\n"
        "gc = subprocess.Popen([sys.executable, '-c', gc_code],\n"
        "                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,\n"
        "                      stderr=subprocess.DEVNULL, text=True)\n"
        "assert gc.stdout is not None and gc.stdout.readline().strip() == 'ready'\n"
        "gc.stdout.close()\n"
        "gc_start = None\n"
        "if pathlib.Path('/proc').is_dir():\n"
        "    raw = pathlib.Path(f'/proc/{gc.pid}/stat').read_text()\n"
        "    gc_start = raw[raw.rindex(')') + 2:].split()[19]\n"
        f"target = pathlib.Path({str(pid_file)!r})\n"
        "tmp = target.with_suffix('.tmp')\n"
        "tmp.write_text(json.dumps({'pid': gc.pid, 'starttime': gc_start}))\n"
        "os.replace(tmp, target)\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "k, v = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(':', 1)\n"
        "req = urllib.request.Request(\n"
        "    base + '/v1/messages',\n"
        "    data=json.dumps({'model': model}).encode(),\n"
        "    headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN'],\n"
        "             'Content-Type': 'application/json', k.strip(): v.strip()},\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=10) as r: r.read()\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'done'}))\n",
    )
    parent = {"PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}", **fake_gateway["environment"]}
    gone = False
    try:
        res = copilot.run_exec(work, "spawn orphan", "requested-alias", parent, binary=str(cli), timeout=15)
        assert res["answer"] == "done"
        gc_pid, gc_starttime = _read_pid_metadata(pid_file)
        assert gc_pid > 0
        if _PROC_ROOT.is_dir():
            assert isinstance(gc_starttime, str) and gc_starttime.isdigit()
        gone, detail = _wait_process_gone(gc_pid, expected_starttime=gc_starttime, timeout=5.0)
        assert gone, f"grandchild pid {gc_pid} still alive after process-group kill ({detail})"
    finally:
        if not gone:
            gc_pid, gc_starttime = _read_pid_metadata(pid_file)
            _kill_if_same_process(gc_pid, gc_starttime)


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="requires Linux /proc/<pid>/stat")
def test_wait_process_gone_handles_unreaped_zombie_under_slow_reaper(tmp_path: Path) -> None:
    """#2122 red case: an artificially slow reaper holds a SIGKILLed grandchild in state Z;
    the old single-probe os.kill(pid, 0) fails while polling _wait_process_gone passes."""
    with _grandchild_fixture(tmp_path, kill_grandchild=True) as (gc_pid, gc_starttime, _release):
        assert gc_starttime is not None
        deadline = time.monotonic() + 2.0
        state = ""
        while time.monotonic() < deadline:
            state, current_start = _read_proc_stat(gc_pid)
            assert current_start == gc_starttime
            if state == "Z":
                break
            time.sleep(0.01)
        assert state == "Z", f"precondition: grandchild {gc_pid} should be an unreaped zombie, got {state!r}"

        with pytest.raises(ChildProcessError):
            os.waitpid(gc_pid, os.WNOHANG)

        # Red-case precondition: the old single-probe assertion fails on this unreaped zombie
        # because os.kill(gc_pid, 0) succeeds without raising ProcessLookupError.
        os.kill(gc_pid, 0)

        gone, detail = _wait_process_gone(gc_pid, expected_starttime=gc_starttime, timeout=1.0)
        assert gone is True and detail == "state=Z"


def test_wait_process_gone_reaps_direct_child_via_waitpid() -> None:
    """#2122: direct children are reaped via os.waitpid(..., os.WNOHANG) and recycled PIDs
    belonging to another direct child are not consumed when expected_starttime mismatches."""
    child = subprocess.Popen(
        [sys.executable, "-c", "pass"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        gone, detail = _wait_process_gone(child.pid, timeout=5.0)
        assert gone is True and detail == "reaped via waitpid"
    finally:
        if child.poll() is None:
            with contextlib.suppress(OSError):
                child.kill()
        with contextlib.suppress(OSError):
            child.wait(timeout=5)

    if _PROC_ROOT.is_dir():
        other = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _state, actual_start = _read_proc_stat(other.pid)
            wrong_start = "0" if actual_start != "0" else "1"
            gone, detail = _process_gone(other.pid, expected_starttime=wrong_start)
            assert gone is True and "pid recycled" in detail
            assert other.poll() is None
        finally:
            with contextlib.suppress(OSError):
                other.kill()
            with contextlib.suppress(OSError):
                other.wait(timeout=5)


def test_wait_process_gone_fails_for_live_non_zombie_grandchild_and_retries_until_exit(
    tmp_path: Path,
) -> None:
    """#2122 negative control + polling retry: a live grandchild fails after the full deadline,
    and transitioning from running to exited during polling succeeds."""
    with _grandchild_fixture(tmp_path, kill_grandchild=False) as (gc_pid, gc_starttime, release):
        with pytest.raises(ChildProcessError):
            os.waitpid(gc_pid, os.WNOHANG)

        timeout = 0.15
        started = time.monotonic()
        gone, detail = _wait_process_gone(
            gc_pid, expected_starttime=gc_starttime, timeout=timeout, interval=0.02,
        )
        elapsed = time.monotonic() - started
        assert gone is False, f"live grandchild {gc_pid} must not read as gone ({detail})"
        assert elapsed >= timeout, f"polling returned early ({elapsed:.4f}s < {timeout:.2f}s)"
        if _PROC_ROOT.is_dir():
            assert detail.startswith("state=") and detail.split("=", 1)[1] not in _GONE_PROC_STATES
        else:
            assert detail == "alive (kill 0)"

        # Controlled transition: release the fixture mid-poll and confirm polling retries until exit.
        timer = threading.Timer(0.06, release)
        timer.start()
        try:
            retry_gone, retry_detail = _wait_process_gone(
                gc_pid, expected_starttime=gc_starttime, timeout=3.0, interval=0.02,
            )
            assert retry_gone is True, f"polling did not observe grandchild exit ({retry_detail})"
        finally:
            timer.cancel()


def test_process_gone_proc_edge_cases_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2122: verify PID validation, /proc fail-closed read errors, dead X state, PID recycle,
    cleanup guard, and non-/proc fallback."""
    with pytest.raises(ValueError, match="positive"):
        _process_gone(0)

    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    pid = 999_999_999

    assert _process_gone(pid, proc_root=proc_root) == (True, "absent from /proc")

    stat_file = proc_root / str(pid) / "stat"
    stat_file.parent.mkdir()
    middle = " ".join(str(i) for i in range(4, 22))
    stat_file.write_text(f"{pid} (my ) cmd) X {middle} 424242 0\n")
    assert _process_gone(pid, expected_starttime="424242", proc_root=proc_root) == (True, "state=X")

    stat_file.write_text(f"{pid} (my ) cmd) S {middle} 424242 0\n")
    assert _process_gone(pid, expected_starttime="424242", proc_root=proc_root) == (False, "state=S")
    recycled, recycled_detail = _process_gone(pid, expected_starttime="111111", proc_root=proc_root)
    assert recycled is True and "pid recycled" in recycled_detail

    # Cleanup guard must never signal when starttime mismatches or when /proc is absent.
    kill_called: list[tuple[int, int]] = []

    def _record_kill(target_pid: int, sig: int) -> None:
        kill_called.append((target_pid, sig))

    monkeypatch.setattr(os, "kill", _record_kill)
    _kill_if_same_process(pid, "111111", proc_root=proc_root)
    assert kill_called == []
    _kill_if_same_process(pid, "424242", proc_root=tmp_path / "no-proc")
    assert kill_called == []
    _kill_if_same_process(pid, "424242", proc_root=proc_root)
    assert kill_called == [(pid, signal.SIGKILL)]
    kill_called.clear()

    # Unexpected read error must fail closed (unproven/alive), never falling back to os.kill.
    monkeypatch.setattr(
        sys.modules[__name__],
        "_read_proc_stat",
        lambda _p, *, proc_root=_PROC_ROOT: (_ for _ in ()).throw(PermissionError("denied")),
    )
    unreadable_gone, unreadable_detail = _process_gone(pid, expected_starttime="424242", proc_root=proc_root)
    assert unreadable_gone is False and "PermissionError" in unreadable_detail
    assert kill_called == []

    # Fallback to os.kill(pid, 0) applies ONLY when /proc does not exist.
    missing_proc = tmp_path / "no-proc"
    monkeypatch.setattr(os, "kill", lambda _p, _s: (_ for _ in ()).throw(ProcessLookupError()))
    assert _process_gone(pid, proc_root=missing_proc) == (True, "ProcessLookupError")
    monkeypatch.setattr(os, "kill", lambda _p, _s: (_ for _ in ()).throw(PermissionError()))
    assert _process_gone(pid, proc_root=missing_proc) == (False, "PermissionError")
    monkeypatch.setattr(os, "kill", lambda _p, _s: None)
    assert _process_gone(pid, proc_root=missing_proc) == (False, "alive (kill 0)")


@pytest.mark.parametrize(
    "bad_args",
    [
        ["--timeout", "-5"],
        ["--timeout=-1"],
        ["--timeout", "0"],
        ["--timeout", "nan"],
        ["--timeout", "inf"],
        ["--timeout", "3601"],
        ["--timeout", "10", "--timeout", "20"],
        ["--timeout", "--model", "requested-alias"],
    ],
    ids=["neg", "neg-eq", "zero", "nan", "inf", "too-big", "duplicate", "flag-swallow"],
)
def test_exec_cli_timeout_validation_exits_3_before_launch(fake_gateway, tmp_path, bad_args):
    marker = tmp_path / "launched"
    cli = _make_exec_claude(tmp_path, f"import pathlib; pathlib.Path({str(marker)!r}).write_text('ran')")
    out_pkt = tmp_path / "out.packet"
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    argv = [sys.executable, str(COPILOT_RUN), "exec", "--cwd", str(tmp_path), "--output", str(out_pkt)]
    if "--model" not in bad_args:
        argv.extend(["--model", "requested-alias"])
    argv.extend(bad_args)
    res = subprocess.run(argv, input="do work\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False)
    assert res.returncode == 3, res.stdout + res.stderr
    assert "COPILOT_RUN: refused;" in res.stderr
    assert "Traceback" not in res.stderr
    assert not marker.exists()
    assert not out_pkt.exists()


@pytest.mark.parametrize("bad_tool", ["WebFetch", "WebSearch"])
def test_exec_refuses_disallowed_web_tools_and_server_tool_use(bad_tool):
    sid = "11111111-2222-3333-4444-555555555555"
    stream = "\n".join([
        json.dumps({
            "type": "assistant", "session_id": sid,
            "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": bad_tool}]},
        }),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": "ok"}),
    ])
    with pytest.raises(copilot.CopilotUnavailable, match="disallowed web tool"):
        copilot.parse_exec_stream(stream, sid)

    srv_stream = "\n".join([
        json.dumps({
            "type": "assistant", "session_id": sid,
            "message": {
                "role": "assistant",
                "content": [{"type": "server_tool_use", "id": "s1", "name": "web_search"}],
            },
        }),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": "ok"}),
    ])
    with pytest.raises(copilot.CopilotUnavailable, match="disallowed web tool"):
        copilot.parse_exec_stream(srv_stream, sid)


# --------------------------------------------------------------------------- #
# #2065 Pass 2 regression tests (P1-F1..P1-F9)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "bad_premium_state",
    [
        "fixture-session-key",
        " exhausted ",
        "EXHAUSTED",
        "unexpected-state",
        "",
    ],
    ids=["token-echo", "whitespace-exhausted", "uppercase", "unknown-word", "empty"],
)
def test_status_rejects_unrecognised_premium_state_and_never_echoes_token(
    fake_gateway, tmp_path, bad_premium_state,
):
    """P1-F1 (#2065): premium.state must belong to the closed vocabulary; never echo credentials."""
    cli = _make_exec_claude(tmp_path, "raise SystemExit(0)")
    fake_gateway["body"] = {
        **fake_gateway["body"],
        "premium": {"state": bad_premium_state},
    }
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    res = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status", "--json"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "unrecognised premium state" in res.stderr
    assert fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"] not in (res.stdout + res.stderr)


@pytest.mark.parametrize(
    "bad_block",
    [
        {"type": "web_search_tool_result", "content": []},
        {"type": "web_fetch_tool_result", "content": []},
        {"type": {"nested": "object"}},
        {"type": "unknown_block_kind"},
    ],
    ids=["web-search-result", "web-fetch-result", "object-type", "unknown-block"],
)
def test_exec_stream_rejects_web_result_and_unrecognised_blocks(bad_block):
    """P1-F2 (#2065): parse_exec_stream rejects web-result blocks and non-allowlisted types."""
    sid = "11111111-2222-3333-4444-555555555555"
    stream = "\n".join([
        json.dumps({
            "type": "assistant", "session_id": sid,
            "message": {"role": "assistant", "content": [bad_block]},
        }),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": "ok"}),
    ])
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.parse_exec_stream(stream, sid)


def test_copilot_auto_documented_plan_approval_sequence_succeeds(tmp_path):
    """P1-F3 (#2065): /copilot:auto documents the full reconcile -> begin-run -> approve sequence."""
    root = Path(__file__).resolve().parents[1]
    auto_doc = (root / ".claude/commands/copilot/auto.md").read_text(encoding="utf-8")
    for verb in ("reconcile", "read-issue", "begin-run", "approve", "compliance"):
        assert f"flow-plan-record.py {verb}" in auto_doc, f"missing {verb} in copilot/auto.md"
    if shutil.which("git") is None:
        pytest.skip("requires git")
    repo_dir = tmp_path / "plan-repo"
    repo_dir.mkdir()
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.name", "Fixture"),
        ("config", "user.email", "fixture@example.invalid"),
    ):
        subprocess.run(["git", "-C", str(repo_dir), *args], check=True, capture_output=True)
    (repo_dir / "README.md").write_text("# fixture\n")
    subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", "init"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "checkout", "-qb", "issue-99-test"], check=True)

    fake_bin = tmp_path / "fake-gh-bin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        f"#!{sys.executable}\n"
        "import json\n"
        "print(json.dumps({'number': 99, 'title': 'Fixture issue', 'body': 'Fixture body.',\n"
        "                  'state': 'OPEN', 'updatedAt': '2026-12-14T00:00:00Z', 'comments': []}))\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o700)
    plan_script = root / "scripts/flow-plan-record.py"
    env = dict(
        os.environ,
        CLAUDE_CODE_SESSION_ID="copilot-auto-lifecycle-test",
        PATH=f"{fake_bin}:{os.environ.get('PATH', os.defpath)}",
    )
    r_rec = subprocess.run(
        [sys.executable, str(plan_script), "reconcile", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_rec.returncode == 0, r_rec.stdout + r_rec.stderr
    r_read = subprocess.run(
        [sys.executable, str(plan_script), "read-issue", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_read.returncode == 0, r_read.stdout + r_read.stderr
    r_beg = subprocess.run(
        [sys.executable, str(plan_script), "begin-run", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_beg.returncode == 0, r_beg.stdout + r_beg.stderr
    plan_file = repo_dir / "docs/flow-runs/issue-99.md"
    assert plan_file.is_file()
    base_text = plan_file.read_text(encoding="utf-8")
    plan_file.write_text(
        base_text
        + "\n### Section B evidence\nInspected README.md.\n\n"
        + "### Section C - the approved plan\n1. `README.md` - update.\n",
        encoding="utf-8",
    )
    r_app = subprocess.run(
        [sys.executable, str(plan_script), "approve", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_app.returncode == 0, r_app.stdout + r_app.stderr

    # P2-F5: compliance reports agreement on planned edit and divergence on unplanned file.
    (repo_dir / "README.md").write_text("# fixture updated\n")
    r_agree = subprocess.run(
        [sys.executable, str(plan_script), "compliance", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_agree.returncode == 0, r_agree.stdout + r_agree.stderr
    assert "PLAN_COMPLIANCE: agreement" in r_agree.stdout

    (repo_dir / "unplanned.txt").write_text("extra\n")
    r_div = subprocess.run(
        [sys.executable, str(plan_script), "compliance", "99"],
        cwd=repo_dir, env=env, text=True, capture_output=True, check=False,
    )
    assert r_div.returncode == 3, r_div.stdout + r_div.stderr
    assert "PLAN_COMPLIANCE: divergence" in r_div.stdout
    assert "unplanned.txt" in r_div.stdout


def test_timeout_no_abbrev_help_swallow_and_overflow(fake_gateway, tmp_path):
    """P1-F4 (#2065): reject abbreviated --time, --timeout --help (exit 3), and 10**400 overflow."""
    with pytest.raises(copilot.CopilotUnavailable, match="timeout"):
        copilot.validate_timeout(10**400)

    marker = tmp_path / "launched"
    cli = _make_exec_claude(tmp_path, f"import pathlib; pathlib.Path({str(marker)!r}).write_text('ran')")
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    r_abbrev = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "exec", "--model", "requested-alias", "--time", "nan"],
        input="hi\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_abbrev.returncode == 2, r_abbrev.stdout + r_abbrev.stderr
    assert not marker.exists()

    r_abbrev_dup = subprocess.run(
        [
            sys.executable, str(COPILOT_RUN), "exec",
            "--model", "requested-alias", "--time", "-1", "--timeout", "2",
        ],
        input="hi\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_abbrev_dup.returncode == 2, r_abbrev_dup.stdout + r_abbrev_dup.stderr
    assert not marker.exists()

    r_help = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "exec", "--model", "requested-alias", "--timeout", "--help"],
        input="hi\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_help.returncode == 3, r_help.stdout + r_help.stderr
    assert "COPILOT_RUN: refused;" in r_help.stderr
    assert not marker.exists()


def test_private_temporary_never_probes_or_mutates_protected_git_tmpdir(repo, tmp_path):
    """P1-F5 (#2065): TMPDIR inside checkout or .git is refused without changing st_mtime_ns."""
    root = Path(__file__).resolve().parents[1]
    probe_code = (
        "import sys; sys.path.insert(0, sys.argv[1]); from lib import copilot\n"
        "try:\n"
        "    with copilot.private_temporary('cpp-zero-probe-'): pass\n"
        "    sys.exit(0)\n"
        "except copilot.CopilotUnavailable:\n"
        "    sys.exit(3)\n"
    )
    for target in (repo / "scratch", repo / ".git" / "objects"):
        target.mkdir(exist_ok=True)
        before_mtime = target.stat().st_mtime_ns
        env = {k: v for k, v in os.environ.items() if k not in ("TMPDIR", "TEMP", "TMP")}
        env["TMPDIR"] = str(target)
        res = subprocess.run(
            [sys.executable, "-c", probe_code, str(root)],
            env=env, capture_output=True, text=True, check=False,
        )
        assert res.returncode == 3, res.stdout + res.stderr
        assert target.stat().st_mtime_ns == before_mtime


def test_control_good_rejects_bool_as_int_and_empty_exec_records_under_pythonoptimize(tmp_path):
    """P1-F6 (#2065): GOOD controls reject bool-as-int status and version=99/empty-records exec."""
    root = Path(__file__).resolve().parents[1]
    run_case = root / "controls/copilot-run/run-case.py"
    status_gate = tmp_path / "bool-status-gate.py"
    status_gate.write_text(
        "import json\n"
        "print(json.dumps({'schema': 'copilot-status/1', 'ready': True, 'environment': 'dev',\n"
        "                  'session_id': 17, 'generation': 3,\n"
        "                  'registration_id': '44444444-4444-4444-8444-444444444444',\n"
        "                  'used_requests': True, 'remaining_requests': 3, 'limit_requests': 4,\n"
        "                  'premium_state': None, 'cli_available': True}))\n"
    )
    r_stat = subprocess.run(
        [sys.executable, "-O", str(run_case), str(root / "controls/copilot-run/cases/good-status"), str(status_gate)],
        cwd=root, text=True, capture_output=True, env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert r_stat.returncode == 3 and "COPILOT_CONTROL: ERROR" in r_stat.stdout

    exec_gate = tmp_path / "empty-rec-exec-gate.py"
    exec_gate.write_text(
        "import json, sys\nfrom pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "out = Path(args[args.index('--output') + 1])\n"
        "cwd = str(Path(args[args.index('--cwd') + 1]).resolve())\n"
        "run_id = '11111111-1111-4111-8111-111111111111'\n"
        "reg_id = '44444444-4444-4444-8444-444444444444'\n"
        "out.write_text(json.dumps({\n"
        "    'schema': 'copilot-exec/1', 'version': 99, 'verb': 'exec', 'run_id': run_id,\n"
        "    'requested_model': 'requested-alias', 'identity': 'claude/actual-upstream',\n"
        "    'cwd': cwd, 'answer': 'control exec ok', 'tools': ['Edit'], 'records': [],\n"
        "    'gateway_status_before': {'environment': 'dev', 'session_id': 17, 'generation': 3,\n"
        "                              'registration_id': reg_id, 'usedRequests': 1, 'remainingRequests': 3},\n"
        "    'gateway_evidence': {'schema_version': 1, 'run_id': run_id, 'environment': 'dev',\n"
        "                         'session_id': 17, 'generation': 3, 'registration_id': reg_id,\n"
        "                         'state': 'sealed', 'pending_requests': 0,\n"
        "                         'requests': [{'request_id': '22222222-2222-4222-8222-222222222222',\n"
        "                                       'provider': 'github-copilot', 'requested_model': 'requested-alias',\n"
        "                                       'upstream_model': 'actual-upstream',\n"
        "                                       'response_model': 'actual-upstream',\n"
        "                                       'initiator': 'user', 'attempts': 1, 'outcome': 'ok'}],\n"
        "                         'allowance': {'used': 2, 'limit': 4, 'remaining': 2}},\n"
        "}))\n"
    )
    r_exec = subprocess.run(
        [sys.executable, "-O", str(run_case), str(root / "controls/copilot-run/cases/good-exec"), str(exec_gate)],
        cwd=root, text=True, capture_output=True, env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert r_exec.returncode == 3 and "COPILOT_CONTROL: ERROR" in r_exec.stdout


def test_status_refuses_oversized_4300_digit_quota_integers_without_traceback(fake_gateway, tmp_path):
    """P1-F8 (#2065): huge quota integers refuse with exit 3 and zero int-to-str traceback."""
    cli = _make_exec_claude(tmp_path, "raise SystemExit(0)")
    huge = "9" * 4300
    raw_body = (
        f'{{"remainingRequests":{huge},"usedRequests":{huge},"environment":"dev",'
        f'"session_id":17,"generation":3,"registration_id":"44444444-4444-4444-8444-444444444444"}}'
    ).encode("utf-8")
    fake_gateway["body"] = raw_body
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    res = subprocess.run(
        [sys.executable, str(COPILOT_RUN), "status", "--json"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "COPILOT_STATUS: refused;" in res.stderr
    assert "Traceback" not in res.stderr


# --------------------------------------------------------------------------- #
# #2065 Pass 3 regression tests (P2-F1..P2-F5)
# --------------------------------------------------------------------------- #


def test_step5_copilot_implementer_gateway_log_writes_and_validates_counter_model_receipt(
    repo, fake_gateway, tmp_path,
):
    """P2-F1, P3-F1, P4-F1, P4-F2 & P4-F3 (#2065): separate fresh shells run documented Step 4,
    Step 5 pre-review review-tree, and Step 5 post-review write/validate in a repo carrying
    pre-existing historical receipts."""
    if shutil.which("git") is None or shutil.which("bash") is None:
        pytest.skip("requires git and bash")
    root = Path(__file__).resolve().parents[1]
    auto_doc = (root / ".claude/commands/copilot/auto.md").read_text(encoding="utf-8")

    # Verify pre-review capture appears BEFORE review findings and post-review appears AFTER.
    pre_marker = 'python3 "$CM_RECEIPT" review-tree --output "${COPILOT_STATE_DIR}/review-before.json"'
    findings_marker = "3. **Report review findings:**"
    post_marker = 'python3 "$CM_RECEIPT" review-tree --before "$REVIEW_TREE_BEFORE"'
    assert auto_doc.index(pre_marker) < auto_doc.index(findings_marker) < auto_doc.index(post_marker)
    assert 'validate --file "$NEW_RECEIPT" --required' in auto_doc
    assert "validate --dir docs/measurements/counter-model\n" in auto_doc

    def _extract_bash_block_containing(needle: str) -> str:
        pos = auto_doc.index(needle)
        fence_start = auto_doc.rindex("```bash\n", 0, pos) + len("```bash\n")
        fence_end = auto_doc.index("```", pos)
        lines = auto_doc[fence_start:fence_end].splitlines()
        return "\n".join(line.lstrip() if line.startswith("   ") else line for line in lines) + "\n"

    step4_script = _extract_bash_block_containing(
        'printf \'%s\\n\' "$COPILOT_OUTPUT" > "${COPILOT_STATE_DIR}/latest-exec.path"'
    )
    step5_pre_script = _extract_bash_block_containing(pre_marker)
    step5_post_script = _extract_bash_block_containing('validate --file "$NEW_RECEIPT" --required')

    # Enrol repo BEFORE Step 4 with a pre-existing historical receipt (no tree_observation / network),
    # matching CPP's 567 real historical receipts where --dir --required would fail.
    receipt_dir = repo / "docs" / "measurements" / "counter-model"
    receipt_dir.mkdir(parents=True)
    historical_receipt = {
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
        json.dumps(historical_receipt, indent=2) + "\n", encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", "docs/measurements/counter-model"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "enrol historical receipt"], check=True)
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    subprocess.run(["git", "-C", str(repo), "checkout", "-qb", "issue-2065-step5"], check=True, capture_output=True)
    pre_exec_head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    cli = _make_exec_claude(
        tmp_path,
        "import json, os, pathlib, sys, urllib.request\n"
        "_ = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        "pathlib.Path('source.py').write_text('answer = 43\\n')\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "k, v = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(':', 1)\n"
        "req = urllib.request.Request(\n"
        "    base + '/v1/messages',\n"
        "    data=json.dumps({'model': model}).encode(),\n"
        "    headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN'],\n"
        "             'Content-Type': 'application/json', k.strip(): v.strip()},\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=10) as r: r.read()\n"
        "print(json.dumps({'type': 'assistant', 'session_id': sid, 'message': {\n"
        "    'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Edit', 'input': {}}],\n"
        "}}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'Updated answer'}))\n",
    )
    fake_home = tmp_path / "fake-home"
    proj = fake_home / ".claude" / "projects" / "repo"
    proj.mkdir(parents=True)
    home_scripts = fake_home / ".claude" / "scripts"
    home_scripts.mkdir(parents=True)
    (home_scripts / "copilot-run.py").symlink_to(COPILOT_RUN)
    prompt_file = tmp_path / "copilot-prompt.md"
    prompt_file.write_text("Update answer to 43.\n", encoding="utf-8")

    # Separate fresh shell base env: NO COPILOT_OUTPUT, NO RUN_TAG, NO ISSUE_NUM pre-set!
    shell_env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "HOME": str(fake_home),
        "TMPDIR": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(root),
        **fake_gateway["environment"],
    }

    # Fresh Shell 1: documented Step 4 exec + validate + latest-exec.path handoff.
    s4 = (
        step4_script
        .replace("ISSUE_NUM=42", "ISSUE_NUM=2065")
        .replace("--model MODEL", "--model requested-alias")
        .replace("--cwd WORKTREE", f"--cwd {repo}")
        .replace("/tmp/copilot-prompt-UNIQUE.md", str(prompt_file))
    )
    r_s4 = subprocess.run(
        ["bash", "-c", s4], cwd=tmp_path, env=shell_env, text=True, capture_output=True, check=False,
    )
    assert r_s4.returncode == 0, r_s4.stdout + r_s4.stderr
    handoff_file = tmp_path / "copilot-auto-issue-2065" / "latest-exec.path"
    assert handoff_file.is_file()
    exec_pkt = Path(handoff_file.read_text(encoding="utf-8").strip())
    assert exec_pkt.is_file()

    # Commit Copilot's implementation checkpoint (exact committed tree == tree_after).
    subprocess.run(["git", "-C", str(repo), "add", "source.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "copilot change"], check=True, capture_output=True)
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    head_tree = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip()

    # Fresh Shell 2: documented Step 5 pre-review review-tree capture (BEFORE review starts).
    s5_pre = step5_pre_script.replace("ISSUE_NUM=42", "ISSUE_NUM=2065")
    r_s5_pre = subprocess.run(
        ["bash", "-c", s5_pre], cwd=repo, env=shell_env, text=True, capture_output=True, check=False,
    )
    assert r_s5_pre.returncode == 0, r_s5_pre.stdout + r_s5_pre.stderr
    assert (tmp_path / "copilot-auto-issue-2065" / "review-before.json").is_file()

    # Simulate Claude review in between pre-review and post-review tree captures.
    rev_sid = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    transcript = [
        {"type": "user", "message": {"role": "user", "content": "Review the branch."}},
        {
            "type": "assistant",
            "message": {
                "role": "assistant", "model": "claude-opus-4-6",
                "content": [{
                    "type": "tool_use", "id": "p1", "name": "Bash",
                    "input": {"command": "git rev-parse HEAD"},
                }],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "p1", "content": head + "\n"}],
            },
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant", "model": "claude-opus-4-6",
                "content": [{"type": "text", "text": "## Findings\n\nNone - no defects found.\n"}],
            },
        },
    ]
    (proj / f"{rev_sid}.jsonl").write_text("\n".join(json.dumps(r) for r in transcript) + "\n")

    # Fresh Shell 3: documented Step 5 post-review write --required + validate --file --required + validate --dir.
    s5_post = (
        step5_post_script
        .replace("ISSUE_NUM=42", "ISSUE_NUM=2065")
        .replace("<findings fixed>", "0")
        .replace("<n>", "0")
    )
    post_env = {**shell_env, "CLAUDE_CODE_SESSION_ID": rev_sid}
    r_s5_post = subprocess.run(
        ["bash", "-c", s5_post], cwd=repo, env=post_env, text=True, capture_output=True, check=False,
    )
    assert r_s5_post.returncode == 0, r_s5_post.stdout + r_s5_post.stderr
    new_receipts = [p for p in receipt_dir.glob("*.json") if "issue-2065" in p.name]
    assert len(new_receipts) == 1
    receipt_data = json.loads(new_receipts[0].read_text(encoding="utf-8"))
    assert receipt_data["implementer_evidence"]["cwd_rel"] == "."
    assert receipt_data["implementer_evidence"]["head_before"] == pre_exec_head
    assert receipt_data["implementer_evidence"]["tree_after"] == head_tree
    assert receipt_data["review_limitations"] == ["network-unprobed"]

    # Confirm the pre-existing historical receipt would have failed --dir --required, proving P4-F2 fix!
    cm_script = root / "scripts" / "counter-model-receipt.py"
    r_dir_req = subprocess.run(
        [sys.executable, str(cm_script), "validate", "--dir", str(receipt_dir), "--required"],
        cwd=repo, env=post_env, text=True, capture_output=True, check=False,
    )
    assert r_dir_req.returncode != 0, "historical receipt should fail --dir --required"

    # P5-F1 & P6-F1: tampering tree_after (with OR without tree_observation stripped) fails validate!
    bad_tree_receipt = tmp_path / "tampered-tree-after.json"
    tampered_tree = json.loads(new_receipts[0].read_text(encoding="utf-8"))
    tampered_tree["implementer_evidence"]["tree_after"] = ("0" if head_tree[0] != "0" else "1") * 40
    bad_tree_receipt.write_text(json.dumps(tampered_tree), encoding="utf-8")
    r_bad_tree = subprocess.run(
        [sys.executable, str(cm_script), "validate", "--file", str(bad_tree_receipt), "--required"],
        cwd=repo, env=post_env, text=True, capture_output=True, check=False,
    )
    assert r_bad_tree.returncode != 0, "tampered unrelated 40-hex tree_after must fail validate --required"

    stripped_obs_receipt = tmp_path / "stripped-tree-obs.json"
    stripped = json.loads(new_receipts[0].read_text(encoding="utf-8"))
    stripped["reviewed_artifact"].pop("tree_observation", None)
    stripped.pop("review_limitations", None)
    stripped["implementer_evidence"]["tree_after"] = ("0" if head_tree[0] != "0" else "1") * 40
    stripped_obs_receipt.write_text(json.dumps(stripped), encoding="utf-8")
    r_stripped = subprocess.run(
        [sys.executable, str(cm_script), "validate", "--file", str(stripped_obs_receipt)],
        cwd=repo, env=post_env, text=True, capture_output=True, check=False,
    )
    assert r_stripped.returncode != 0, "stripped tree_observation + tampered tree_after must fail ordinary validate"

    # P5-F3: both Step 5 blocks must fail nonzero in an enrolled repo when counter-model-receipt.py is missing.
    missing_home = tmp_path / "empty-home"
    missing_home.mkdir()
    missing_env = {**post_env, "HOME": str(missing_home), "CLAUDE_PLUGIN_ROOT": str(tmp_path / "no-plugin")}
    r_pre_miss = subprocess.run(
        ["bash", "-c", s5_pre], cwd=repo, env=missing_env, text=True, capture_output=True, check=False,
    )
    assert r_pre_miss.returncode != 0 and "counter-model-receipt.py missing" in r_pre_miss.stderr
    r_post_miss = subprocess.run(
        ["bash", "-c", s5_post], cwd=repo, env=missing_env, text=True, capture_output=True, check=False,
    )
    assert r_post_miss.returncode != 0 and "counter-model-receipt.py missing" in r_post_miss.stderr

    # Exec packets must still be refused as --reviewer-gateway-log.
    rt_obs = tmp_path / "copilot-auto-issue-2065" / "review-tree.json"
    r_wrong = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(tmp_path / "wrong-role"),
            "--issue", "2065",
            "--branch", "issue-2065-step5",
            "--status", "ran",
            "--head", head,
            "--implementer-session-id", rev_sid,
            "--reviewer-gateway-log", str(exec_pkt),
            "--claude-projects-dir", str(fake_home / ".claude" / "projects"),
            "--review-tree", str(rt_obs),
            "--scope", "full",
            "--review-base", "origin/main",
            "--network", "unverified",
            "--review-limitation", "network-unprobed",
            "--local-credentials", "unknown",
        ],
        cwd=repo, env=post_env, text=True, capture_output=True, check=False,
    )
    assert r_wrong.returncode != 0, "exec packet must not be accepted as --reviewer-gateway-log"


def test_gateway_implementer_refuses_cross_checkout_identity_mismatch_and_malformed_packets(
    repo, fake_gateway, tmp_path,
):
    """P3-F2 & P3-F3 (#2065): cross-checkout exec reuse, contradictory identity, unrelated HEAD,
    duplicate verb keys, and 1500-level nesting all fail closed without RecursionError."""
    if shutil.which("git") is None:
        pytest.skip("requires git")
    root = Path(__file__).resolve().parents[1]
    cm_script = root / "scripts" / "counter-model-receipt.py"

    # Prepare checkout A and run a genuine authenticated copilot-run.py exec inside it.
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    subprocess.run(["git", "-C", str(repo), "checkout", "-qb", "issue-2065-a"], check=True, capture_output=True)
    exec_pkt = tmp_path / "checkout-a.packet"
    cli = _make_exec_claude(
        tmp_path,
        "import json, os, pathlib, sys, urllib.request\n"
        "_ = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        "pathlib.Path('source.py').write_text('answer = 99\\n')\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "k, v = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(':', 1)\n"
        "req = urllib.request.Request(\n"
        "    base + '/v1/messages',\n"
        "    data=json.dumps({'model': model}).encode(),\n"
        "    headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN'],\n"
        "             'Content-Type': 'application/json', k.strip(): v.strip()},\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=10) as r: r.read()\n"
        "print(json.dumps({'type': 'assistant', 'session_id': sid, 'message': {\n"
        "    'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Edit', 'input': {}}],\n"
        "}}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'Updated answer'}))\n",
    )
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    r_exec = subprocess.run(
        [
            sys.executable, str(COPILOT_RUN), "exec",
            "--model", "requested-alias", "--cwd", str(repo), "--output", str(exec_pkt),
        ],
        input="Update answer to 99.\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_exec.returncode == 0, r_exec.stdout + r_exec.stderr
    subprocess.run(["git", "-C", str(repo), "add", "source.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "checkout A change"], check=True, capture_output=True)
    head_a = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    def _write_transcript(proj_dir: Path, sid: str, head_sha: str) -> None:
        proj_dir.mkdir(parents=True, exist_ok=True)
        lines = [
            {"type": "user", "message": {"role": "user", "content": "Review."}},
            {"type": "assistant", "message": {
                "role": "assistant", "model": "claude-opus-4-6",
                "content": [{
                    "type": "tool_use", "id": "p1", "name": "Bash",
                    "input": {"command": "git rev-parse HEAD"},
                }],
            }},
            {"type": "user", "message": {
                "role": "user", "content": [{"type": "tool_result", "tool_use_id": "p1", "content": head_sha + "\n"}],
            }},
            {"type": "assistant", "message": {
                "role": "assistant", "model": "claude-opus-4-6",
                "content": [{"type": "text", "text": "## Findings\n\nNone - no defects found.\n"}],
            }},
        ]
        (proj_dir / f"{sid}.jsonl").write_text("\n".join(json.dumps(r) for r in lines) + "\n")

    def _review_tree(work: Path, tag: str) -> Path:
        b = tmp_path / f"rt-b-{tag}.json"
        o = tmp_path / f"rt-o-{tag}.json"
        subprocess.run(
            [sys.executable, str(cm_script), "review-tree", "--output", str(b)],
            cwd=work, env=env, check=True,
        )
        subprocess.run(
            [sys.executable, str(cm_script), "review-tree", "--before", str(b), "--output", str(o),
             "--scope", "full", "--network", "unverified"],
            cwd=work, env=env, check=True,
        )
        return o

    # 1. Cross-checkout reuse: checkout B tries to claim checkout A's exec packet.
    repo_b = tmp_path / "checkout-b"
    repo_b.mkdir()
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.name", "Fixture"),
        ("config", "user.email", "fixture@example.invalid"),
    ):
        subprocess.run(["git", "-C", str(repo_b), *args], check=True, capture_output=True)
    (repo_b / "other.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo_b), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo_b), "commit", "-qm", "init b"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo_b), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    subprocess.run(["git", "-C", str(repo_b), "checkout", "-qb", "issue-2065-b"], check=True, capture_output=True)
    (repo_b / "other.py").write_text("x = 2\n")
    subprocess.run(["git", "-C", str(repo_b), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo_b), "commit", "-qm", "change b"], check=True, capture_output=True)
    head_b = subprocess.check_output(["git", "-C", str(repo_b), "rev-parse", "HEAD"], text=True).strip()
    proj_b = tmp_path / "proj-b"
    sid_b = "bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    _write_transcript(proj_b / "repo", sid_b, head_b)
    rt_b = _review_tree(repo_b, "b")
    r_cross = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo_b / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "issue-2065-b", "--status", "ran", "--head", head_b,
            "--implementer-gateway-log", str(exec_pkt),
            "--reviewer-session-id", sid_b, "--claude-projects-dir", str(proj_b),
            "--review-tree", str(rt_b), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo_b, env=env, text=True, capture_output=True, check=False,
    )
    assert r_cross.returncode != 0, "cross-checkout exec packet reuse must be refused"

    # 2. Contradictory packet-level identity inside checkout A must be refused.
    proj_a = tmp_path / "proj-a"
    sid_a = "cccccccc-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    _write_transcript(proj_a / "repo", sid_a, head_a)
    rt_a = _review_tree(repo, "a")
    bad_id_pkt = tmp_path / "bad-id.packet"
    pkt_obj = json.loads(exec_pkt.read_text(encoding="utf-8"))
    pkt_obj["identity"] = "github-copilot/contradictory-model"
    bad_id_pkt.write_text(json.dumps(pkt_obj), encoding="utf-8")
    r_id = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "issue-2065-a", "--status", "ran", "--head", head_a,
            "--implementer-gateway-log", str(bad_id_pkt),
            "--reviewer-session-id", sid_a, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_a), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_id.returncode != 0, "contradictory packet-level identity must be refused"

    # 3. Duplicate verb key and 1500-level nesting must fail closed without RecursionError.
    dup_pkt = tmp_path / "dup-verb.packet"
    raw_valid = exec_pkt.read_text(encoding="utf-8")
    dup_pkt.write_text('{"verb": "code-review", ' + raw_valid.lstrip("{"), encoding="utf-8")
    r_dup = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "issue-2065-a", "--status", "ran", "--head", head_a,
            "--implementer-gateway-log", str(dup_pkt),
            "--reviewer-session-id", sid_a, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_a), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_dup.returncode != 0 and "Traceback" not in r_dup.stderr

    deep_pkt = tmp_path / "deep-1500.packet"
    deep_pkt.write_text('{"nested": ' + "[" * 1500 + "0" + "]" * 1500 + "}", encoding="utf-8")
    r_deep = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "issue-2065-a", "--status", "ran", "--head", head_a,
            "--implementer-gateway-log", str(deep_pkt),
            "--reviewer-session-id", sid_a, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_a), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_deep.returncode != 0
    assert "RecursionError" not in r_deep.stderr
    assert "Traceback" not in r_deep.stderr

    # 4. Unrelated orphan branch in the same worktree (head_before not an ancestor) must be refused.
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "--orphan", "unrelated-branch"],
        check=True, capture_output=True,
    )
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "orphan commit"], check=True, capture_output=True)
    head_orphan = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    sid_orphan = "dddddddd-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    _write_transcript(proj_a / "repo", sid_orphan, head_orphan)
    rt_orphan = _review_tree(repo, "orphan")
    r_orphan = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "unrelated-branch", "--status", "ran", "--head", head_orphan,
            "--implementer-gateway-log", str(exec_pkt),
            "--reviewer-session-id", sid_orphan, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_orphan), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_orphan.returncode != 0, "exec packet from unrelated history must be refused"

    # 5. P4-F4: same checkout, new branch from SAME base (head_before IS an ancestor) with unrelated code -> refused!
    subprocess.run(["git", "-C", str(repo), "checkout", "-qb", "same-base-other", "origin/main"],
                   check=True, capture_output=True)
    (repo / "unrelated.py").write_text("other = 123\n")
    subprocess.run(["git", "-C", str(repo), "add", "unrelated.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "unrelated change"], check=True, capture_output=True)
    head_other = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    sid_other = "eeeeeeee-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    _write_transcript(proj_a / "repo", sid_other, head_other)
    rt_other = _review_tree(repo, "same-base-other")
    r_branch = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(repo / "docs/measurements/counter-model"),
            "--issue", "2065", "--branch", "same-base-other", "--status", "ran", "--head", head_other,
            "--implementer-gateway-log", str(exec_pkt),
            "--reviewer-session-id", sid_other, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_other), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_branch.returncode != 0, "branch-switched unrelated commit from same base must be refused"

    # 6. P4-F5: invalid cwd values (regular file, nonexistent dir, .git descendant) and Windows cwd_rel -> refused!
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "issue-2065-a"], check=True, capture_output=True)
    for bad_tag, bad_cwd in (
        ("file-cwd", str(repo / "source.py")),
        ("missing-cwd", str(repo / "does-not-exist")),
        ("gitdir-cwd", str(repo / ".git")),
        ("githooks-cwd", str(repo / ".git" / "hooks")),
    ):
        bad_pkt = tmp_path / f"{bad_tag}.packet"
        p_obj = json.loads(exec_pkt.read_text(encoding="utf-8"))
        p_obj["cwd"] = bad_cwd
        bad_pkt.write_text(json.dumps(p_obj), encoding="utf-8")
        r_bad_cwd = subprocess.run(
            [
                sys.executable, str(cm_script), "write",
                "--dir", str(repo / "docs/measurements/counter-model"),
                "--issue", "2065", "--branch", "issue-2065-a", "--status", "ran", "--head", head_a,
                "--implementer-gateway-log", str(bad_pkt),
                "--reviewer-session-id", sid_a, "--claude-projects-dir", str(proj_a),
                "--review-tree", str(rt_a), "--scope", "full", "--review-base", "origin/main",
                "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
            ],
            cwd=repo, env=env, text=True, capture_output=True, check=False,
        )
        assert r_bad_cwd.returncode != 0, f"invalid cwd {bad_tag} must be refused"

    # Structural validation must reject Windows drive/backslash paths as cwd_rel.
    win_receipt = tmp_path / "win-cwd.json"
    r_good_dir = repo / "docs/measurements/counter-model"
    r_good_dir.mkdir(parents=True, exist_ok=True)
    r_ok = subprocess.run(
        [
            sys.executable, str(cm_script), "write",
            "--dir", str(r_good_dir),
            "--issue", "2065", "--branch", "issue-2065-a", "--status", "ran", "--head", head_a,
            "--implementer-gateway-log", str(exec_pkt),
            "--reviewer-session-id", sid_a, "--claude-projects-dir", str(proj_a),
            "--review-tree", str(rt_a), "--scope", "full", "--review-base", "origin/main",
            "--network", "unverified", "--review-limitation", "network-unprobed", "--local-credentials", "unknown",
        ],
        cwd=repo, env=env, text=True, capture_output=True, check=False,
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    valid_path = next(r_good_dir.glob("*.json"))
    for bad_rel in ("C:\\repo", "C:/repo", "../escape", "/abs"):
        tampered = json.loads(valid_path.read_text(encoding="utf-8"))
        tampered["implementer_evidence"]["cwd_rel"] = bad_rel
        win_receipt.write_text(json.dumps(tampered), encoding="utf-8")
        r_bad_rel = subprocess.run(
            [sys.executable, str(cm_script), "validate", "--file", str(win_receipt), "--required"],
            cwd=repo, env=env, text=True, capture_output=True, check=False,
        )
        assert r_bad_rel.returncode != 0, f"bad cwd_rel {bad_rel!r} must fail validate"


def test_private_temporary_physical_before_lexical_and_symlink_loop_refuses(repo, tmp_path, monkeypatch):
    """P2-F2 (#2065): symlink/../scratch inside checkout refuses, looping symlink refuses cleanly,
    and unset env vars never call tempfile.gettempdir()."""
    inside_dir = repo / "sub" / "deep"
    inside_dir.mkdir(parents=True)
    link_outside = tmp_path / "link-into-repo"
    link_outside.symlink_to(inside_dir)
    # Physical resolution of <link_outside>/.. lands at repo/sub (inside checkout!).
    monkeypatch.setattr(copilot.tempfile, "tempdir", str(link_outside / ".."))
    with pytest.raises(copilot.CopilotUnavailable, match="inside a git worktree"):
        with copilot.private_temporary("cpp-phys-"):
            pass

    # P3-F4: checkout-local <repo>/alias/../scratch resolves physically outside the checkout
    # but lexically normalizes inside <repo>/scratch -> MUST still be refused!
    outside_target = tmp_path / "outside-target"
    (outside_target / "deep").mkdir(parents=True)
    (outside_target / "scratch").mkdir()
    checkout_alias = repo / "alias"
    checkout_alias.symlink_to(outside_target / "deep")
    monkeypatch.setattr(copilot.tempfile, "tempdir", str(checkout_alias / ".." / "scratch"))
    with pytest.raises(copilot.CopilotUnavailable, match="inside a git worktree"):
        with copilot.private_temporary("cpp-lex-"):
            pass

    # Looping symlink must raise CopilotUnavailable, never uncaught RuntimeError.
    loop_a = tmp_path / "loop-a"
    loop_b = tmp_path / "loop-b"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    monkeypatch.setattr(copilot.tempfile, "tempdir", str(loop_a))
    with pytest.raises(copilot.CopilotUnavailable, match="could not be resolved"):
        with copilot.private_temporary("cpp-loop-"):
            pass

    # Fallback selection with env unset must NOT call tempfile.gettempdir().
    monkeypatch.setattr(copilot.tempfile, "tempdir", None)
    for var in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(
        copilot.tempfile,
        "gettempdir",
        lambda: (_ for _ in ()).throw(AssertionError("gettempdir must not be called")),
    )
    with copilot.private_temporary("cpp-fb-") as created:
        assert created.is_dir()


@pytest.mark.parametrize(
    "nested_item",
    [
        {"type": "server_tool_use", "id": "s1", "name": "web_search"},
        {"type": "web_search_tool_result", "content": []},
        {"type": "web_fetch_tool_result", "content": []},
        {"type": {"nested": "bad"}},
        {"type": "unknown_nested"},
        {"type": "image", "source": {}},
        {"type": "image", "source": {"type": ["base64"]}},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA", "extra": 1}},
        {
            "type": "document",
            "source": {
                "type": "content",
                "content": [{"type": "server_tool_use", "id": "s1", "name": "web_search"}],
            },
        },
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": "ok", "unexpected": "x"},
        },
        {"type": "text", "text": "ok", "extra": 1},
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": "AA"},
            "extra_outer": "bad",
        },
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": "ok"},
            "extra_outer": "bad",
        },
        {
            "type": "document",
            "source": {
                "type": "content",
                "content": [{"type": "text", "text": "ok", "extra_nested": 1}],
            },
        },
        {
            "type": "document",
            "source": {
                "type": "content",
                "content": [{
                    "type": "image",
                    "source": {"type": "url", "url": "https://example.invalid/a.png"},
                    "extra_nested": 1,
                }],
            },
        },
    ],
    ids=[
        "server-tool-use",
        "web-search-result",
        "web-fetch-result",
        "object-type",
        "unknown-nested",
        "empty-image-source",
        "list-image-source-type",
        "extra-key-image-source",
        "document-content-server-tool-use",
        "extra-key-document-source",
        "extra-key-outer-text",
        "extra-key-outer-image",
        "extra-key-outer-document",
        "extra-key-nested-document-text",
        "extra-key-nested-document-image",
    ],
)
def test_tool_result_content_list_rejects_prohibited_and_malformed_blocks(nested_item):
    """P2-F3 & P3-F5 (#2065): nested prohibited/malformed blocks and invalid media sources are refused."""
    sid = "11111111-2222-3333-4444-555555555555"
    stream = "\n".join([
        json.dumps({
            "type": "user", "session_id": sid,
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [nested_item]}],
            },
        }),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": "ok"}),
    ])
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.parse_exec_stream(stream, sid)
    with pytest.raises(copilot.CopilotUnavailable):
        copilot.parse_child_stream(stream, sid)


def test_tool_result_content_list_accepts_valid_image_and_document_sources():
    """P3-F5 (#2065): well-formed image and document source blocks inside tool_result.content pass."""
    sid = "11111111-2222-3333-4444-555555555555"
    valid_items = [
        {"type": "text", "text": "summary"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
        {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "hello"}},
        {
            "type": "document",
            "source": {
                "type": "content",
                "content": [
                    {"type": "text", "text": "nested text"},
                    {"type": "image", "source": {"type": "url", "url": "https://example.invalid/a.png"}},
                ],
            },
        },
    ]
    stream = "\n".join([
        json.dumps({
            "type": "user", "session_id": sid,
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "t1", "content": valid_items}],
            },
        }),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": "ok"}),
    ])
    answer, _records, _tools = copilot.parse_exec_stream(stream, sid)
    assert answer == "ok"
    answer_ro, _records_ro = copilot.parse_child_stream(stream, sid)
    assert answer_ro == "ok"


@pytest.mark.parametrize(
    "override",
    [
        {"premium_state": "exhausted"},
        {"session_id": 1000000000001},
        {"premium_state": ["known"]},
    ],
    ids=["ready-exhausted", "oversized-session-id", "list-premium-state"],
)
def test_control_good_status_rejects_exhausted_oversized_scope_and_list_premium_state(tmp_path, override):
    """P2-F4 (#2065): GOOD status control refuses exhausted-while-ready, oversized IDs, and list premium_state."""
    root = Path(__file__).resolve().parents[1]
    run_case = root / "controls/copilot-run/run-case.py"
    payload = {
        "schema": "copilot-status/1", "ready": True, "environment": "dev",
        "session_id": 17, "generation": 3,
        "registration_id": "44444444-4444-4444-8444-444444444444",
        "used_requests": 1, "remaining_requests": 3, "limit_requests": 4,
        "premium_state": "known", "cli_available": True,
        **override,
    }
    gate = tmp_path / "bad-status-gate.py"
    gate.write_text(f"import json\nprint(json.dumps({payload!r}))\n")
    res = subprocess.run(
        [sys.executable, "-O", str(run_case), str(root / "controls/copilot-run/cases/good-status"), str(gate)],
        cwd=root, text=True, capture_output=True, env=dict(os.environ, PYTHONOPTIMIZE="1"), check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "COPILOT_CONTROL: ERROR" in res.stdout
    assert "Traceback" not in res.stderr


def test_exec_refuses_failed_git_tree_snapshot_while_preserving_greenfield_non_repo(
    repo, fake_gateway, tmp_path,
):
    """P5-F2 (#2065): git tree snapshot failure in an established Git checkout exits 3 with no packet,
    while greenfield non-repo exec still succeeds without a git source block."""
    if shutil.which("git") is None:
        pytest.skip("requires git")
    cli = _make_exec_claude(
        tmp_path,
        "import json, os, pathlib, subprocess, sys, urllib.request\n"
        "_ = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1]\n"
        "sid = args[args.index('--session-id') + 1]\n"
        "if pathlib.Path('.git').exists():\n"
        "    nested = pathlib.Path('uninitialized-nested')\n"
        "    nested.mkdir(exist_ok=True)\n"
        "    subprocess.run(['git', '-C', str(nested), 'init', '-q', '-b', 'main'], check=True)\n"
        "else:\n"
        "    pathlib.Path('greenfield.txt').write_text('ok\\n')\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "k, v = os.environ['ANTHROPIC_CUSTOM_HEADERS'].split(':', 1)\n"
        "req = urllib.request.Request(\n"
        "    base + '/v1/messages',\n"
        "    data=json.dumps({'model': model}).encode(),\n"
        "    headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN'],\n"
        "             'Content-Type': 'application/json', k.strip(): v.strip()},\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=10) as r: r.read()\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "                  'session_id': sid, 'result': 'done'}))\n",
    )
    env = {
        "PATH": f"{cli.parent}:{os.environ.get('PATH', os.defpath)}",
        "TMPDIR": str(tmp_path),
        **fake_gateway["environment"],
    }
    git_pkt = tmp_path / "git-failed-snapshot.packet"
    r_git = subprocess.run(
        [
            sys.executable, str(COPILOT_RUN), "exec",
            "--model", "requested-alias", "--cwd", str(repo), "--output", str(git_pkt),
        ],
        input="Break nested git snapshot.\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_git.returncode == 3, r_git.stdout + r_git.stderr
    assert "COPILOT_RUN: refused" in r_git.stderr
    assert not git_pkt.exists()

    greenfield = tmp_path / "greenfield-dir"
    greenfield.mkdir()
    gf_pkt = tmp_path / "greenfield.packet"
    r_gf = subprocess.run(
        [
            sys.executable, str(COPILOT_RUN), "exec",
            "--model", "requested-alias", "--cwd", str(greenfield), "--output", str(gf_pkt),
        ],
        input="Create greenfield file.\n", cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    assert r_gf.returncode == 0, r_gf.stdout + r_gf.stderr
    assert gf_pkt.is_file()
    gf_data = json.loads(gf_pkt.read_text(encoding="utf-8"))
    assert "source" not in gf_data
