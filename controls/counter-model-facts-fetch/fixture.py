"""Owned Git/reviewer/service fixtures, never a production authority claim.

The supplied core capture is localized to the owned Git SHA. The HTTP service
and session credential are explicit stand-ins for exercising the CPP client;
the original byte-identical core/ORM corpus is tested separately.
"""
import copy
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
REAL_GATE = ROOT / "scripts/counter-model-receipt.py"
AUTH_ID = "301"
AUTH_TOKEN = "fixture-only-session-token"


def seal(packet):
    packet["envelope_sha256"] = hashlib.sha256(json.dumps(
        packet["envelope"], sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    return packet


@contextmanager
def writer_case(tmp, gate, source_packet, behavior="matching"):
    tmp = Path(tmp)
    repo = tmp / "repo"
    repo.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith(("KYLE_", "GIT_"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        return subprocess.check_output([
            "git", "-c", "core.hooksPath=" + os.devnull, "-c", "gc.auto=0",
            "-c", "gc.autoDetach=false", "-c", "maintenance.auto=false", *args,
        ], cwd=repo, env=env, stderr=subprocess.PIPE, text=True).strip()

    git("init", "-q", "-b", "case-review")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "commit.gpgsign", "false")
    (repo / "file").write_text("before\n")
    git("add", "file")
    git("commit", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "file").write_text("after\n")
    git("commit", "-qam", "change")
    head = git("rev-parse", "HEAD")
    packet = copy.deepcopy(source_packet)
    packet["envelope"]["observation"]["sha"] = head
    packet["envelope"]["observation"]["facts"]["sha"] = head
    seal(packet)
    record = {key: copy.deepcopy(packet[key]) for key in ("evidence_id", "envelope", "envelope_sha256")}
    known_id = record["evidence_id"]
    if behavior == "forged-uuid":
        packet["evidence_id"] = "00000000-0000-4000-8000-000000000003"
        packet["envelope"]["evidence_id"] = packet["evidence_id"]
        seal(packet)
        assert packet["evidence_id"] != known_id
    if behavior == "forged-digest":
        packet["envelope"]["observation"]["facts"]["source"]["sha256"] = "0" * 64
        seal(packet)
        assert packet["envelope_sha256"] != record["envelope_sha256"]
    if behavior == "wrong-response-id":
        record["evidence_id"] = "00000000-0000-4000-8000-000000000004"
    if behavior == "wrong-response-digest":
        record["envelope_sha256"] = "0" * 64
    if behavior in ("boolean-response", "float-response"):
        record["envelope"]["generation"] = True if behavior == "boolean-response" else 1.0
    if behavior == "extra-response-field":
        record["server_verified"] = True

    projects = tmp / "reviewers"
    projects.mkdir()
    records = [
        {"type": "user", "message": {"role": "user", "content": "Review the owned change"}},
        {"type": "assistant", "message": {"model": "claude-opus-5-5", "content": [
            {"type": "tool_use", "id": "probe", "name": "Bash", "input": {"command": "git rev-parse HEAD"}},
        ]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "probe", "content": head + "\n", "is_error": False},
        ]}},
        {"type": "assistant", "message": {"model": "claude-opus-5-5", "content": [
            {"type": "text", "text": "## Findings\n\nNone - no defects found."},
        ]}},
    ]
    (projects / "fixture-reviewer.jsonl").write_text("".join(json.dumps(row) + "\n" for row in records))
    before, after = tmp / "before.json", tmp / "after.json"
    for args in (("--output", str(before)), ("--before", str(before), "--output", str(after), "--scope", "full")):
        subprocess.run([sys.executable, str(REAL_GATE), "review-tree", *args], cwd=repo,
                       env=env, capture_output=True, text=True, check=True)
    source = tmp / "facts.json"
    source.write_text(json.dumps(packet))
    if behavior == "missing-source":
        source.unlink()
        assert not source.exists()
    receipts = repo / "docs/measurements/counter-model"
    events = []
    traps = []

    class Trap(BaseHTTPRequestHandler):
        def do_GET(self):
            traps.append(self.path)
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            authenticated = (self.headers.get("Authorization") == "Bearer " + AUTH_TOKEN
                             and self.headers.get("X-Kyle-Session-Id") == AUTH_ID)
            events.append({"path": self.path, "authenticated": authenticated,
                           "session_id": self.headers.get("X-Kyle-Session-Id"),
                           "internal_header": self.headers.get("X-Kyle-Internal-Token")})
            status = 200
            if not authenticated:
                status = 401
            elif self.path != f"/api/rollout-facts-evidence/{known_id}/":
                status = 404
            elif behavior.startswith("status-"):
                status = int(behavior.split("-", 1)[1])
            elif behavior == "redirect":
                status = 302
            value = record if status == 200 else {"error": "PRIVATE_SERVER_ERROR_MUST_NOT_ESCAPE", "code": "refused"}
            raw = json.dumps(value).encode()
            if behavior == "duplicate-response" and status == 200:
                text = raw.decode()
                needle = '"evidence_id": ' + json.dumps(record["evidence_id"])
                raw = text.replace(needle, needle + ", " + needle, 1).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.send_header("Content-Length", str(256 * 1024 + 1 if behavior == "oversize-response" else len(raw)))
            if status == 302:
                self.send_header("Location", f"http://127.0.0.1:{trap.server_port}/credential-trap")
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    servers = [ThreadingHTTPServer(("127.0.0.1", 0), cls) for cls in (Handler, Trap)]
    server, trap = servers
    threads = []
    for item in servers:
        item.daemon_threads = True
        thread = threading.Thread(target=item.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        threads.append(thread)
    unavailable = None
    port = server.server_port
    if behavior == "connection-refused":
        unavailable = socket.socket()
        unavailable.bind(("127.0.0.1", 0))
        assert unavailable.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 0
        port = unavailable.getsockname()[1]
    env.update(KYLE_SUBSTRATE=f"http://127.0.0.1:{port}", KYLE_SESSION_ID=AUTH_ID, KYLE_MCP_TOKEN=AUTH_TOKEN)
    if behavior == "missing-auth":
        del env["KYLE_MCP_TOKEN"]
        assert "KYLE_MCP_TOKEN" not in env
    args = [sys.executable, str(Path(gate).resolve()), "write", "--dir", str(receipts), "--issue", "2863",
            "--branch", "case-review", "--status", "ran", "--head", head,
            "--implementer-facts", str(source), "--reviewer-session-id", "fixture-reviewer",
            "--claude-projects-dir", str(projects), "--review-base", "origin/main", "--scope", "full",
            "--review-tree", str(after), "--review-limitation", "network-unprobed", "--required"]
    try:
        yield SimpleNamespace(args=args, env=env, repo=repo, head=head, receipts=receipts,
                              events=events, traps=traps, packet=packet, git=git)
    finally:
        if unavailable is not None:
            unavailable.close()
        for item in servers:
            item.shutdown()
            item.server_close()
        for thread in threads:
            thread.join(timeout=5)
