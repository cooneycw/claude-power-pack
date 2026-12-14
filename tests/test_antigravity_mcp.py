"""Comprehensive tests for Antigravity (AGY 1.5.30) MCP merge, drift, and health (#1891)."""
from __future__ import annotations

import fcntl
import http.client
import http.server
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from lib.antigravity_mcp import (
    EXIT_CURRENT,
    EXIT_DRIFT,
    EXIT_NOT_APPLICABLE,
    EXIT_UNKNOWN,
    check_agy_mcp,
    classify_transport,
    default_desired_servers,
    merge_agy_mcp,
    redact_server_entry,
    verify_stdio_nonce,
    verify_streamable_http_nonce,
)

ROOT = Path(__file__).resolve().parents[1]
MCP_DRIFT = ROOT / "scripts/mcp-drift.py"
MCP_STATE = ROOT / "scripts/cpp-mcp-state.py"


def test_default_catalog_uses_measured_agy_transports_and_respects_second_opinion_url():
    desired = default_desired_servers(env={"SECOND_OPINION_URL": "http://127.0.0.1:18080"})
    assert desired["second-opinion"] == {"disabled": False, "serverUrl": "http://127.0.0.1:18080/mcp"}
    assert desired["playwright"] == {"args": ["-y", "@playwright/mcp@latest"], "command": "npx", "disabled": False}
    assert classify_transport(desired["second-opinion"]) == ("streamable-http", "")
    assert classify_transport(desired["playwright"]) == ("stdio", "")

    already_mcp = default_desired_servers(("second-opinion",), env={"SECOND_OPINION_URL": "https://example.test/mcp"})
    assert already_mcp["second-opinion"]["serverUrl"] == "https://example.test/mcp"


@pytest.mark.parametrize(
    "entry,fragment",
    [
        ({"serverUrl": "http://127.0.0.1:8080/sse"}, "legacy SSE (/sse)"),
        ({"url": "http://127.0.0.1:8080/sse"}, "legacy SSE (/sse)"),
        ({"url": "http://127.0.0.1:8080/mcp"}, "legacy 'url' key"),
        ({"type": "sse", "serverUrl": "http://127.0.0.1:8080/mcp"}, "type: sse"),
        ({"command": "npx", "serverUrl": "http://127.0.0.1:8080/mcp"}, "ambiguous"),
        ({"serverUrl": "ftp://127.0.0.1:8080/mcp"}, "http(s) scheme"),
        ({"command": ""}, "non-empty string"),
        ({}, "missing valid"),
    ],
)
def test_transport_policy_rejects_legacy_sse_and_malformed_entries(entry: dict, fragment: str):
    kind, reason = classify_transport(entry)
    assert kind == "unsupported-transport"
    assert fragment in reason


def test_redaction_never_exposes_tokens_env_values_or_headers():
    secret = "tok-super-secret-value-999"
    entry_http = {
        "serverUrl": f"https://admin:{secret}@example.test:8443/private/secret-path/mcp?api_key={secret}",
        "headers": {"Authorization": f"Bearer {secret}"},
    }
    entry_stdio = {
        "command": "npx",
        "args": ["-y", "@pkg/server", "--token", secret],
        "env": {"API_KEY": secret},
    }
    assert secret not in redact_server_entry(entry_http)
    assert secret not in redact_server_entry(entry_stdio)
    assert redact_server_entry(entry_http) == "http https://<redacted>@example.test:8443/<redacted>/<redacted>/mcp?<redacted>"
    assert redact_server_entry(entry_stdio) == "stdio npx -y <redacted> --token <redacted>"


def test_absent_unselected_is_not_applicable_and_selected_is_absent(tmp_path: Path):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    r_unselected = check_agy_mcp(home, desired, selected=False)
    assert r_unselected.exit_code == EXIT_NOT_APPLICABLE and r_unselected.verdict == "not-applicable"
    assert not home.exists()
    r_selected = check_agy_mcp(home, desired, selected=True)
    assert r_selected.exit_code == EXIT_DRIFT and r_selected.verdict == "absent"
    assert not home.exists()


def test_key_scoped_merge_preserves_foreign_entries_extra_keys_and_0600_mode(tmp_path: Path):
    home = tmp_path / "home"
    cfg_dir = home / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "mcp_config.json"
    foreign_entry = {"command": "python3", "args": ["my_mcp.py"], "env": {"USER_VAR": "keep"}, "disabled": False}
    cfg.write_text(json.dumps({
        "foreignSection": {"enabled": True},
        "mcpServers": {"my-custom-server": foreign_entry},
    }, indent=2) + "\n", encoding="utf-8")
    cfg.chmod(0o600)

    desired = default_desired_servers(env={})
    merged = merge_agy_mcp(home, desired)
    assert merged.exit_code == EXIT_CURRENT and merged.verdict == "current"
    assert merged.foreign_entries_preserved == 1
    assert merged.foreign_top_level_keys == ("foreignSection",)
    assert "unknown" in merged.health.lower()
    assert (cfg.stat().st_mode & 0o777) == 0o600

    on_disk = json.loads(cfg.read_text(encoding="utf-8"))
    assert on_disk["foreignSection"] == {"enabled": True}
    assert on_disk["mcpServers"]["my-custom-server"] == foreign_entry
    assert on_disk["mcpServers"]["second-opinion"] == desired["second-opinion"]
    assert on_disk["mcpServers"]["playwright"] == desired["playwright"]

    # Re-checking is current and read-only
    checked = check_agy_mcp(home, desired)
    assert checked.exit_code == EXIT_CURRENT and checked.verdict == "current"


def test_collision_and_hand_edit_preserved_until_explicit_adopt_with_0600_backup(tmp_path: Path):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    assert merge_agy_mcp(home, {"playwright": desired["playwright"]}).exit_code == EXIT_CURRENT

    cfg = home / ".gemini/config/mcp_config.json"
    doc = json.loads(cfg.read_text(encoding="utf-8"))
    # Plant unowned collision on second-opinion and hand edit on owned playwright
    custom_so = {"serverUrl": "http://127.0.0.1:9999/mcp", "disabled": False}
    edited_pw = {"command": "npx", "args": ["-y", "@playwright/mcp@pinned"], "disabled": False}
    doc["mcpServers"]["second-opinion"] = custom_so
    doc["mcpServers"]["playwright"] = edited_pw
    cfg.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    # Merge without adopt refuses both without overwriting either
    refused = merge_agy_mcp(home, desired)
    assert refused.exit_code == EXIT_DRIFT
    by_name = {s.name: s.state for s in refused.servers}
    assert by_name["second-opinion"] == "unmanaged"
    assert by_name["playwright"] == "hand-edited"
    after_refuse = json.loads(cfg.read_text(encoding="utf-8"))
    assert after_refuse["mcpServers"]["second-opinion"] == custom_so
    assert after_refuse["mcpServers"]["playwright"] == edited_pw

    # Explicit adopt writes 0600 backup and reconciles both
    adopted = merge_agy_mcp(home, desired, adopt=frozenset({"second-opinion", "playwright"}))
    assert adopted.exit_code == EXIT_CURRENT and adopted.verdict == "current"
    assert adopted.backup_path is not None
    backup_file = home / ".gemini/config" / adopted.backup_path
    assert backup_file.is_file() and (backup_file.stat().st_mode & 0o777) == 0o600
    backup_doc = json.loads(backup_file.read_text(encoding="utf-8"))
    assert backup_doc["mcpServers"]["second-opinion"] == custom_so


@pytest.mark.parametrize(
    "defect", ["symlink-prefix", "symlink-config", "corrupt-json", "dup-keys", "fifo", "lock-busy"]
)
def test_unexaminable_surfaces_return_unknown_exit_4_without_hanging(tmp_path: Path, defect: str):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    if defect == "symlink-prefix":
        outside = tmp_path / "outside"
        outside.mkdir()
        home.mkdir()
        (home / ".gemini").symlink_to(outside, target_is_directory=True)
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "symlink-config":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        outside = tmp_path / "outside.json"
        outside.write_text('{"mcpServers":{}}\n', encoding="utf-8")
        (cfg_dir / "mcp_config.json").symlink_to(outside)
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "corrupt-json":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "mcp_config.json").write_text('{"mcpServers": {', encoding="utf-8")
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "dup-keys":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "mcp_config.json").write_text(
            '{"mcpServers": {"second-opinion": {"serverUrl": "http://127.0.0.1:8080/mcp"}, '
            '"second-opinion": {"serverUrl": "http://127.0.0.1:8081/mcp"}}}\n',
            encoding="utf-8",
        )
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "fifo":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        os.mkfifo(cfg_dir / "mcp_config.json")
        res = check_agy_mcp(home, desired, selected=True)
    else:
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        lock = cfg_dir / ".cpp-skill-install.lock"
        lock.write_bytes(b"")
        with lock.open("r+b") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            res = check_agy_mcp(home, desired, selected=True, lock_timeout=0.05)
    assert res.exit_code == EXIT_UNKNOWN and res.verdict == "unknown"


@pytest.mark.parametrize("kind", ["lexical", "symlink"])
def test_equivalent_deferred_paths_refuse_merge_and_preserve_config(tmp_path: Path, kind: str):
    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    if kind == "lexical":
        deferred = ("~/.gemini/../.gemini/config/mcp_config.json",)
    else:
        (home / "shortcut").symlink_to(home / ".gemini/config", target_is_directory=True)
        deferred = ("~/shortcut/../config/mcp_config.json",)
    res = merge_agy_mcp(home, default_desired_servers(env={}), deferred=deferred)
    assert res.exit_code == EXIT_DRIFT and "deferred" in res.reason.lower()
    assert not (home / ".gemini/config/mcp_config.json").exists()


def test_live_stdio_http_nonce_dead_server_and_compatible_sse_contrast(tmp_path: Path):
    """End-to-end local loopback proof:
    - stdio & Streamable HTTP pass real JSON-RPC initialize + tools/call nonce check.
    - dead loopback port reports static current (health: unknown) but fails live health.
    - live legacy SSE server succeeds for a compatible GET /sse client while POST /sse
      returns 405 and AGY transport policy rejects /sse as unsupported-transport.
    """
    stdio_nonce = secrets.token_hex(8)
    stub = tmp_path / "stdio_srv.py"
    stub.write_text(
        "import json, sys\n"
        f"NONCE = {stdio_nonce!r}\n"
        "for line in sys.stdin:\n"
        "    line = line.strip()\n"
        "    if not line: continue\n"
        "    msg = json.loads(line)\n"
        "    mid = msg.get('id')\n"
        "    if msg.get('method') == 'initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':{'protocolVersion':'2025-11-25'}}), flush=True)\n"
        "    elif msg.get('method') == 'tools/call':\n"
        "        reply = {'jsonrpc':'2.0','id':mid,'result':{'content':[{'type':'text','text':'nonce=' + NONCE}]}}\n"
        "        print(json.dumps(reply), flush=True)\n",
        encoding="utf-8",
    )

    http_nonce = secrets.token_hex(8)

    class StreamableHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            mid = msg.get("id")
            if msg.get("method") == "initialize":
                body = json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-11-25"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "s-test")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif msg.get("method") == "tools/call":
                body = json.dumps({
                    "jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": f"nonce={http_nonce}"}]},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    sse_nonce = secrets.token_hex(8)

    class LegacySseHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            body = f"event: endpoint\ndata: /messages?nonce={sse_nonce}\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.send_response(405)
            self.send_header("Allow", "GET")
            self.end_headers()

    http_srv = http.server.HTTPServer(("127.0.0.1", 0), StreamableHandler)
    sse_srv = http.server.HTTPServer(("127.0.0.1", 0), LegacySseHandler)
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()
    threading.Thread(target=sse_srv.serve_forever, daemon=True).start()
    dead_sock = socket.socket()
    dead_sock.bind(("127.0.0.1", 0))
    dead_port = dead_sock.getsockname()[1]
    dead_sock.close()

    try:
        home = tmp_path / "home"
        desired = {
            "live-stdio": {"command": sys.executable, "args": [str(stub)], "disabled": False},
            "live-http": {"serverUrl": f"http://127.0.0.1:{http_srv.server_address[1]}/mcp", "disabled": False},
            "dead-http": {"serverUrl": f"http://127.0.0.1:{dead_port}/mcp", "disabled": False},
        }
        merged = merge_agy_mcp(home, desired)
        assert merged.exit_code == EXIT_CURRENT and "unknown" in merged.health.lower()

        emitted = json.loads((home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]
        r_stdio = verify_stdio_nonce("live-stdio", emitted["live-stdio"], tool_name="ping", expected_nonce=stdio_nonce)
        r_http = verify_streamable_http_nonce(
            "live-http", emitted["live-http"], tool_name="ping", expected_nonce=http_nonce
        )
        r_dead = verify_streamable_http_nonce(
            "dead-http", emitted["dead-http"], tool_name="ping", expected_nonce="nope"
        )
        r_wrong = verify_stdio_nonce(
            "live-stdio", emitted["live-stdio"], tool_name="ping", expected_nonce="wrong-nonce"
        )
        assert r_stdio.healthy and r_stdio.observed_nonce == stdio_nonce
        assert r_http.healthy and r_http.observed_nonce == http_nonce
        assert not r_dead.healthy and r_dead.observed_nonce is None
        assert not r_wrong.healthy

        # Compatible SSE client succeeds while AGY policy rejects /sse
        conn = http.client.HTTPConnection("127.0.0.1", sse_srv.server_address[1], timeout=5)
        conn.request("GET", "/sse")
        resp = conn.getresponse()
        assert resp.status == 200 and sse_nonce in resp.read().decode("utf-8")
        conn.close()

        sse_home = tmp_path / "sse-home"
        (sse_home / ".gemini/config").mkdir(parents=True)
        (sse_home / ".gemini/config/mcp_config.json").write_text(json.dumps({
            "mcpServers": {"live-http": {"serverUrl": f"http://127.0.0.1:{sse_srv.server_address[1]}/sse"}}
        }), encoding="utf-8")
        sse_check = check_agy_mcp(sse_home, {"live-http": desired["live-http"]})
        assert sse_check.exit_code == EXIT_DRIFT and sse_check.verdict == "unsupported-transport"
    finally:
        http_srv.shutdown()
        http_srv.server_close()
        sse_srv.shutdown()
        sse_srv.server_close()


def test_mcp_drift_cli_antigravity_and_cpp_mcp_state_steps(tmp_path: Path):
    home = tmp_path / "home"
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
    env["PYTHONOPTIMIZE"] = "1"
    merge_res = subprocess.run(
        [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-merge", "--agy-home", str(home), "--json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert merge_res.returncode == 0, merge_res.stdout + merge_res.stderr
    assert "AGY_MCP: current" in merge_res.stderr
    payload = json.loads(merge_res.stdout)
    assert payload["verdict"] == "current" and payload["schema"] == 1

    # Verify cpp-mcp-state.py accepts agy-second-opinion and agy-playwright
    doc = tmp_path / "init.md"
    doc.write_text("# CPP_MCP_ROUTINES_BEGIN\necho ok\n# CPP_MCP_ROUTINES_END\n", encoding="utf-8")
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(doc)],
        env=dict(env, TMPDIR=str(tmp_path)), text=True,
    ).strip()
    save_res = subprocess.run(
        [
            sys.executable, str(MCP_STATE), "save", "--run-dir", run_dir,
            json.dumps({"step": "agy-second-opinion", "outcome": "installed", "exit_code": 0}),
            json.dumps({"step": "agy-playwright", "outcome": "already", "exit_code": 0}),
        ],
        env=env, capture_output=True, text=True,
    )
    assert save_res.returncode == 0, save_res.stderr
    loaded = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "load", "--run-dir", run_dir], env=env, text=True,
    )
    assert "agy-second-opinion" in loaded and "agy-playwright" in loaded
    assert subprocess.run([sys.executable, str(MCP_STATE), "cleanup", "--run-dir", run_dir], env=env).returncode == 0
