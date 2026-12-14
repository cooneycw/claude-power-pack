"""Run the actual copilot-run.py CLI against committed validate, status, and exec controls."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import lib.copilot as copilot  # noqa: E402

SECRET_TOKEN = "fixture-control-secret-token"
DEFAULT_STATUS = {
    "remainingRequests": 3,
    "usedRequests": 1,
    "environment": "dev",
    "session_id": 17,
    "generation": 3,
    "registration_id": "44444444-4444-4444-8444-444444444444",
}


def _emit(verdict: str) -> int:
    print("COPILOT_CONTROL: " + verdict)
    return {"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict]


def _apply_validate_mutation(value: dict, mutation: dict) -> None:
    for change in mutation.get("mutations", [mutation]):
        target = value
        for key in change["path"][:-1]:
            target = target[key]
        last = change["path"][-1]
        if change.get("delete"):
            del target[last]
            if last in target:
                raise RuntimeError("error precondition not planted")
        else:
            target[last] = change["value"]
            if target[last] != change["value"]:
                raise RuntimeError("bad precondition not planted")


def _run_validate_case(case_name: str, gate: str) -> int:
    value = json.loads((ROOT / "tests/fixtures/copilot/gateway-evidence.fixture").read_text())
    if case_name != "good":
        fixtures = ROOT / "tests/fixtures/copilot"
        cases = json.loads((fixtures / "gateway-bad-cases.fixture").read_text())
        cases.update(json.loads((fixtures / "gateway-error-cases.fixture").read_text()))
        _apply_validate_mutation(value, cases[case_name])
    with tempfile.TemporaryDirectory(prefix="copilot-control-") as tmp:
        packet = Path(tmp) / "packet.fixture"
        packet.write_text(json.dumps(value))
        result = subprocess.run(
            [sys.executable, gate, "validate", "--input", str(packet)],
            text=True, capture_output=True, check=False,
        )
        if result.returncode == 0 and "structurally valid; not reauthenticated" in result.stdout:
            return _emit("GOOD")
        if result.returncode == 3 and "no receipt claimed" in result.stderr:
            return _emit("BAD")
        return _emit("ERROR")


def _start_fake_gateway(status_http: int, status_payload: bytes | dict):
    state: dict = {
        "status_http": status_http,
        "status_payload": status_payload,
        "audit": {},
        "receipts": {},
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _authed(self) -> bool:
            if self.headers.get("Authorization") == "Bearer " + SECRET_TOKEN:
                return True
            self.send_response(401)
            self.end_headers()
            return False

        def do_GET(self):
            if not self._authed():
                return
            if self.path.startswith("/v1/receipts/"):
                run_id = self.path.split("/")[3]
                if run_id not in state["receipts"]:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(state["receipts"][run_id]).encode())
                return
            self.send_response(state["status_http"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            payload = state["status_payload"]
            self.wfile.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw)
            if not self._authed():
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.endswith("/seal"):
                run_id = self.path.split("/")[-2]
                scope = state["status_payload"] if isinstance(state["status_payload"], dict) else DEFAULT_STATUS
                mine = state["audit"].get(run_id, [])
                spent = sum(item["attempts"] for items in state["audit"].values() for item in items)
                receipt = {
                    "schema_version": 1,
                    "run_id": run_id,
                    "environment": scope["environment"],
                    "session_id": scope["session_id"],
                    "generation": scope["generation"],
                    "registration_id": scope["registration_id"],
                    "state": "sealed",
                    "pending_requests": 0,
                    "requests": sorted(mine, key=lambda item: item["request_id"]),
                    "allowance": {
                        "used": scope["usedRequests"] + spent,
                        "remaining": scope["remainingRequests"] - spent,
                        "limit": scope["usedRequests"] + scope["remainingRequests"],
                    },
                }
                state["receipts"][run_id] = receipt
                self.wfile.write(json.dumps(receipt).encode())
                return
            run_id = self.headers.get("X-CPP-Copilot-Run-Id")
            state["audit"].setdefault(run_id, []).append({
                "request_id": str(uuid.uuid4()),
                "provider": "github-copilot",
                "requested_model": body["model"],
                "upstream_model": "actual-upstream",
                "response_model": "actual-upstream",
                "initiator": "user",
                "attempts": 1,
                "outcome": "ok",
            })
            self.wfile.write(json.dumps({
                "id": "msg_control",
                "type": "message",
                "role": "assistant",
                "model": "actual-upstream",
                "content": [{"type": "text", "text": "control exec ok"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 2},
            }).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    return server, worker


def _write_fake_claude(bin_dir: Path, behavior: dict, launch_marker: Path) -> Path:
    script = bin_dir / "claude"
    cfg_json = json.dumps(behavior)
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, urllib.request\n"
        f"CFG = json.loads({cfg_json!r})\n"
        f"open({str(launch_marker)!r}, 'w').write('ran')\n"
        "_prompt = sys.stdin.read()\n"
        "args = sys.argv[1:]\n"
        "model = args[args.index('--model') + 1] if '--model' in args else 'requested-alias'\n"
        "default_sid = '00000000-0000-0000-0000-000000000000'\n"
        "sid = args[args.index('--session-id') + 1] if '--session-id' in args else default_sid\n"
        "if CFG.get('leak_token'):\n"
        "    sys.stderr.write('leaked=' + os.environ.get('ANTHROPIC_AUTH_TOKEN', '') + '\\n')\n"
        "if CFG.get('raw_stderr'):\n"
        "    sys.stderr.write(CFG['raw_stderr'] + '\\n')\n"
        "if CFG.get('exit_code', 0) != 0:\n"
        "    raise SystemExit(int(CFG['exit_code']))\n"
        "base = os.environ['ANTHROPIC_BASE_URL'].rstrip('/')\n"
        "token = os.environ['ANTHROPIC_AUTH_TOKEN']\n"
        "hdr = os.environ.get('ANTHROPIC_CUSTOM_HEADERS', '')\n"
        "headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}\n"
        "if ':' in hdr:\n"
        "    k, v = hdr.split(':', 1)\n"
        "    headers[k.strip()] = v.strip()\n"
        "body = json.dumps({'model': model}).encode()\n"
        "req = urllib.request.Request(base + '/v1/messages', data=body, headers=headers)\n"
        "with urllib.request.urlopen(req, timeout=10) as resp:\n"
        "    resp.read()\n"
        "tool_name = CFG.get('tool_use')\n"
        "content = (\n"
        "    [{'type': 'tool_use', 'id': 't1', 'name': tool_name, 'input': {}}]\n"
        "    if tool_name else [{'type': 'text', 'text': 'control exec ok'}]\n"
        ")\n"
        "asst = {'type': 'assistant', 'session_id': sid, 'message': {'role': 'assistant', 'content': content}}\n"
        "res = {'type': 'result', 'subtype': 'success', 'is_error': False,\n"
        "       'session_id': sid, 'result': 'control exec ok'}\n"
        "print(json.dumps(asst))\n"
        "print(json.dumps(res))\n",
        encoding="utf-8",
    )
    script.chmod(stat.S_IRWXU)
    return script


def _run_status_case(fixture: dict, gate: str) -> int:
    status_http = int(fixture.get("status_http", 200))
    if "status_raw" in fixture:
        payload: bytes | dict = fixture["status_raw"].encode("utf-8")
    else:
        payload = fixture.get("status_body", dict(DEFAULT_STATUS))
    server, worker = _start_fake_gateway(status_http, payload)
    try:
        with tempfile.TemporaryDirectory(prefix="copilot-status-ctrl-") as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            marker = tmp_path / "launched"
            if not fixture.get("missing_cli"):
                _write_fake_claude(bin_dir, {}, marker)
            env = {
                "PATH": f"{bin_dir}:{os.environ.get('PATH', os.defpath)}",
                "TMPDIR": str(tmp_path),
            }
            if not fixture.get("missing_env"):
                env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
                env["ANTHROPIC_AUTH_TOKEN"] = SECRET_TOKEN
            result = subprocess.run(
                [sys.executable, gate, "status", "--json"],
                cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
            )
            combined = result.stdout + "\n" + result.stderr
            forbidden = [SECRET_TOKEN, *fixture.get("forbid_refusal", [])]
            if any(tok in combined for tok in forbidden):
                return _emit("ERROR")
            if result.returncode == 0:
                try:
                    data = copilot.strict_json_loads(result.stdout, context="status stdout")
                except copilot.CopilotUnavailable:
                    return _emit("ERROR")
                expected_keys = {
                    "schema", "ready", "environment", "session_id", "generation",
                    "registration_id", "used_requests", "remaining_requests",
                    "limit_requests", "premium_state", "cli_available",
                }
                premium_state = data.get("premium_state") if isinstance(data, dict) else None
                valid_premium_state = (
                    premium_state is None
                    or (
                        isinstance(premium_state, str)
                        and premium_state in copilot.PREMIUM_STATES
                        and premium_state != "exhausted"
                    )
                )
                if (
                    not isinstance(data, dict)
                    or set(data) != expected_keys
                    or data.get("schema") != "copilot-status/1"
                    or data.get("ready") is not True
                    or data.get("cli_available") is not True
                    or data.get("environment") not in ("dev", "prod")
                    or type(data.get("session_id")) is not int
                    or not (1 <= data["session_id"] <= copilot.MAX_SCOPE_INT)
                    or type(data.get("generation")) is not int
                    or not (1 <= data["generation"] <= copilot.MAX_SCOPE_INT)
                    or not isinstance(data.get("registration_id"), str)
                    or not copilot.UUID_RE.fullmatch(data["registration_id"])
                    or type(data.get("used_requests")) is not int
                    or type(data.get("remaining_requests")) is not int
                    or type(data.get("limit_requests")) is not int
                    or not (0 <= data["used_requests"] <= copilot.MAX_QUOTA_INT)
                    or not (1 <= data["remaining_requests"] <= copilot.MAX_QUOTA_INT)
                    or not (1 <= data["limit_requests"] <= copilot.MAX_QUOTA_INT)
                    or data["limit_requests"] != data["used_requests"] + data["remaining_requests"]
                    or not valid_premium_state
                ):
                    return _emit("ERROR")
                expect = fixture.get("expect_status")
                if isinstance(expect, dict):
                    for k, v in expect.items():
                        if type(data.get(k)) is not type(v) or data.get(k) != v:
                            return _emit("ERROR")
                return _emit("GOOD")
            if result.returncode == 3 and "COPILOT_STATUS: refused" in result.stderr:
                need = fixture.get("expect_stderr")
                if need and need not in result.stderr:
                    return _emit("ERROR")
                return _emit("BAD")
            return _emit("ERROR")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def _run_exec_case(fixture: dict, gate: str) -> int:
    server, worker = _start_fake_gateway(200, fixture.get("status_body", dict(DEFAULT_STATUS)))
    try:
        with tempfile.TemporaryDirectory(prefix="copilot-exec-ctrl-") as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            work_dir = tmp_path / "work"
            out_dir = tmp_path / "out"
            tmp_dir = tmp_path / "tmp"
            for d in (bin_dir, work_dir, out_dir, tmp_dir):
                d.mkdir()
            marker = tmp_path / "launched"
            _write_fake_claude(bin_dir, fixture.get("child", {}), marker)
            out_pkt = out_dir / "exec.packet"
            env = {
                "PATH": f"{bin_dir}:{os.environ.get('PATH', os.defpath)}",
                "TMPDIR": str(tmp_dir),
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                "ANTHROPIC_AUTH_TOKEN": SECRET_TOKEN,
            }
            argv = [
                sys.executable, gate, "exec",
                "--model", "requested-alias",
                "--cwd", str(work_dir),
                "--output", str(out_pkt),
                *fixture.get("extra_args", []),
            ]
            result = subprocess.run(
                argv, input="Implement fixture change.\n", cwd=work_dir,
                env=env, text=True, capture_output=True, check=False,
            )
            combined = result.stdout + "\n" + result.stderr
            forbidden = [SECRET_TOKEN, *fixture.get("forbid_refusal", [])]
            if any(tok in combined for tok in forbidden):
                return _emit("ERROR")
            if result.returncode == 0 and out_pkt.is_file():
                expect = fixture.get("expect_packet")
                if isinstance(expect, dict):
                    try:
                        pkt = copilot.strict_json_loads(out_pkt.read_text(), context="exec packet")
                        if not isinstance(pkt, dict):
                            return _emit("ERROR")
                        identity = copilot.gateway_identity(
                            pkt["gateway_evidence"], pkt["run_id"], pkt["requested_model"],
                            pkt["gateway_status_before"],
                        )
                        records = pkt.get("records")
                        if (
                            type(pkt.get("version")) is not int
                            or pkt["version"] != 1
                            or not isinstance(records, list)
                            or not records
                            or not all(isinstance(r, dict) for r in records)
                        ):
                            return _emit("ERROR")
                        stream_text = "\n".join(json.dumps(r) for r in records)
                        stream_answer, _parsed_recs, stream_tools = copilot.parse_exec_stream(
                            stream_text, pkt["run_id"],
                        )
                        if (
                            pkt.get("schema") != "copilot-exec/1"
                            or pkt.get("verb") != "exec"
                            or pkt.get("identity") != identity
                            or pkt.get("identity") != expect.get("identity")
                            or pkt.get("answer") != stream_answer
                            or pkt.get("answer") != expect.get("answer")
                            or pkt.get("tools") != stream_tools
                            or pkt.get("tools") != expect.get("tools")
                            or pkt.get("cwd") != str(work_dir.resolve())
                        ):
                            return _emit("ERROR")
                    except Exception:
                        return _emit("ERROR")
                return _emit("GOOD")
            if result.returncode == 3 and "COPILOT_RUN: refused" in result.stderr:
                if out_pkt.exists():
                    return _emit("ERROR")
                if fixture.get("forbid_child_launch") and marker.exists():
                    return _emit("ERROR")
                need = fixture.get("expect_stderr")
                if need and need not in result.stderr:
                    return _emit("ERROR")
                return _emit("BAD")
            return _emit("ERROR")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def main() -> int:
    fixture = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())
    gate = sys.argv[2]
    mode = fixture.get("mode", "validate")
    if mode == "validate":
        return _run_validate_case(fixture["case"], gate)
    if mode == "status":
        return _run_status_case(fixture, gate)
    if mode == "exec":
        return _run_exec_case(fixture, gate)
    return _emit("ERROR")


if __name__ == "__main__":
    raise SystemExit(main())
