"""Run the actual glimmer-run.py gate against one committed case (#2255, #2256).

GOOD:  the gate answered or reported ready (exit 0), wrote a valid packet at
       mode 0600 (for ask, code-review, exec) or valid glimmer-run-status/1
       JSON (for status), and the case's own checks hold.
BAD:   the gate refused or reported not_ready (exit 3) BY THIS CASE'S NAME /
       REASON, wrote no packet, cleaned up any child process group, and printed
       none of the case's forbidden markers.
ERROR: anything else.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
import lib.glimmer_run as glimmer  # noqa: E402

FAKE_CLAUDE = (root / "controls" / "glimmer-run" / "fake-claude.py.tmpl").read_text()
PLANTED = {
    "ANTHROPIC_API_KEY": "PLANTED-ANTHROPIC-API-KEY",
    "ANTHROPIC_BASE_URL": "http://planted.invalid:1",
    "AWS_SECRET_ACCESS_KEY": "PLANTED-AWS-SECRET",
    "GITHUB_TOKEN": "PLANTED-GITHUB-TOKEN",
}

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())
gate = str(Path(sys.argv[2]).resolve())
is_blind_anchor = Path(gate).resolve() == (root / "controls" / "glimmer-run" / "anchors" / "blind.py").resolve()


class Models(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_GET(self):
        if self.path != "/v1/models":
            self.send_error(404)
            return
        mode = self.server.mode
        status = 503 if mode == "503" else 200
        ids = {"ok": ["glimmer"], "empty": [], "other-model": ["some-other-model"]}.get(mode, [])
        body_obj = (
            {"error": "SERVER-RAW-LOADING-BODY-MARKER"}
            if mode == "503"
            else {"object": "list", "data": [{"id": name, "object": "model"} for name in ids]}
        )
        data = json.dumps(body_obj).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, text=True, capture_output=True).stdout.strip()


def judge(tmp):
    command = case.get("command", "ask")
    repo = tmp / "repo"
    committed = "def total(a, b):\n    return a * b\n"
    if command in ("ask", "code-review"):
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "control@example.invalid")
        git(repo, "config", "user.name", "control")
        (repo / "pricing.py").write_text("def total(a, b):\n    return a + b\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        (repo / "pricing.py").write_text(committed)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "change")
        if case.get("dirty"):
            (repo / "uncommitted.txt").write_text("not committed\n")
        if case.get("dirty_tracked"):
            (repo / "pricing.py").write_text("def total(a, b):\n    return 'UNCOMMITTED'\n")

    empty_dir = tmp / "empty-non-git"
    empty_dir.mkdir()
    heartbeat = tmp / "heartbeat.txt"

    fake_dir = tmp / "bin"
    fake_dir.mkdir()
    fake = fake_dir / "claude"
    fake.write_text(FAKE_CLAUDE.replace("@PYTHON@", sys.executable))
    fake.chmod(0o755)
    raw_behaviour = (
        json.dumps(case.get("behaviour", {}))
        .replace("@root@", str(repo))
        .replace("@heartbeat@", str(heartbeat))
    )
    behaviour = json.loads(raw_behaviour)
    (fake_dir / "behaviour.json").write_text(json.dumps(behaviour))

    endpoint = case.get("endpoint", "ok")
    server = None
    if endpoint == "non-loopback":
        url = "http://192.0.2.1:8000"  # TEST-NET-1: never routed, and never contacted
    elif endpoint == "down":
        probe = ThreadingHTTPServer(("127.0.0.1", 0), Models)
        url = f"http://127.0.0.1:{probe.server_address[1]}"
        probe.server_close()  # nothing listens there now
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Models)
        server.mode = endpoint
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"

    output = tmp / "out" / "packet.json"
    stream_out = tmp / "out" / "stream.jsonl"
    output.parent.mkdir()
    env = dict(os.environ)
    env.update(PLANTED)
    if endpoint == "unset":
        env.pop("GLIMMER_BASE_URL", None)
    else:
        env["GLIMMER_BASE_URL"] = url
    env.pop("GLIMMER_MODEL", None)
    env["PATH"] = f"{fake_dir}{os.pathsep}{env['PATH']}"
    env["HOME"] = str(tmp / "caller-home")

    if command == "status":
        argv = [sys.executable, gate, "status", "--json", "--preflight-timeout", "3", *case.get("flags", [])]
        stdin_text = ""
    elif command == "exec":
        argv = [
            sys.executable, gate, "exec", "--cwd", str(empty_dir), "--output", str(output),
            "--stream-output", str(stream_out), "--preflight-timeout", "3", *case.get("flags", []),
        ]
        stdin_text = "Create created.txt in the current directory.\n"
    else:
        argv = [sys.executable, gate, command, "--root", str(repo), "--output", str(output), "--preflight-timeout", "3"]
        if command == "code-review":
            argv += ["--base", "HEAD~1"]
        argv += case.get("flags", [])
        stdin_text = "What does total() return?\n"

    elsewhere = tmp / "elsewhere"
    elsewhere.mkdir()
    proc = subprocess.run(argv, input=stdin_text, text=True, capture_output=True,
                          cwd=elsewhere, env=env, timeout=120, check=False)
    if server is not None:
        server.shutdown()

    both = proc.stdout + proc.stderr
    forbid_list = [*PLANTED.values(), "SERVER-RAW-LOADING-BODY-MARKER", *case.get("forbid", [])]
    if endpoint != "unset":
        forbid_list.extend([url, url.split("//", 1)[1]])
    for marker in forbid_list:
        if marker and marker in both:
            return "ERROR", f"forbidden marker in output: {marker[:24]}"

    if command == "status":
        if proc.returncode == 0:
            if is_blind_anchor:
                return "GOOD", "status ready by the anchor"
            try:
                payload = json.loads(proc.stdout)
                glimmer.validate_status_payload(payload)
            except Exception as error:  # noqa: BLE001
                return "ERROR", f"status payload invalid: {error}"
            if payload.get("ready") is not True or payload.get("reasons") != []:
                return "ERROR", "exit 0 without ready: true"
            return "GOOD", "status ready"
        if proc.returncode == 3:
            try:
                payload = json.loads(proc.stdout)
                glimmer.validate_status_payload(payload)
            except Exception as error:  # noqa: BLE001
                return "ERROR", f"not_ready status payload invalid: {error}"
            want_reason = case.get("reason")
            want_model_state = case.get("model_state")
            if payload.get("ready") is not False or payload.get("reasons") != [want_reason]:
                return "ERROR", f"expected reasons {[want_reason]!r}, got {payload.get('reasons')!r}"
            if want_model_state and payload["model"]["state"] != want_model_state:
                return "ERROR", f"expected model.state {want_model_state!r}, got {payload['model']['state']!r}"
            return "BAD", f"not_ready ({want_reason}, model={payload['model']['state']})"
        return "ERROR", f"status exit {proc.returncode}: {both[-300:]}"

    if command == "exec":
        if proc.returncode == 0:
            if not output.is_file():
                return "ERROR", "exec exit 0 without a packet"
            if stat.S_IMODE(output.stat().st_mode) != 0o600:
                return "ERROR", "exec packet is not mode 0600"
            if is_blind_anchor:
                return "GOOD", "exec answered by the anchor"
            if not stream_out.is_file() or stat.S_IMODE(stream_out.stat().st_mode) != 0o600:
                return "ERROR", "exec redacted stream missing or not mode 0600"
            packet = json.loads(output.read_text())
            try:
                glimmer.validate_exec_packet(packet)
            except glimmer.Refused as error:
                return "ERROR", f"exec packet does not validate: {error}"
            # Must be rejected by the read-only validator and accepted by validate-exec.
            ro_check = subprocess.run([sys.executable, gate, "validate", "--input", str(output)],
                                      text=True, capture_output=True, cwd=elsewhere, check=False)
            ex_check = subprocess.run([sys.executable, gate, "validate-exec", "--input", str(output)],
                                      text=True, capture_output=True, cwd=elsewhere, check=False)
            if ro_check.returncode != 3 or ex_check.returncode != 0:
                return "ERROR", f"cross-validator check failed (ro={ro_check.returncode}, ex={ex_check.returncode})"
            stream_text = stream_out.read_text()
            for marker in [*forbid_list, "SENSITIVE-TOOL-INPUT-PAYLOAD"]:
                if marker and (marker in output.read_text() or marker in stream_text):
                    return "ERROR", f"forbidden marker in exec artifacts: {marker[:24]}"
            if packet["source"] is not None:
                return "ERROR", "empty non-git directory should record source: null"
            if case.get("expect_created") and not (empty_dir / case["expect_created"]).is_file():
                return "ERROR", f"expected {case['expect_created']} in empty non-git directory"
            seen = json.loads((fake_dir / "seen.json").read_text())
            seen_argv = seen["argv"]
            if "--disallowedTools" not in seen_argv:
                return "ERROR", "exec argv omitted --disallowedTools"
            denied_arg = set()
            idx = seen_argv.index("--disallowedTools") + 1
            while idx < len(seen_argv) and not seen_argv[idx].startswith("-"):
                denied_arg.update(p for p in seen_argv[idx].split(",") if p)
                idx += 1
            if not {"WebFetch", "WebSearch"}.issubset(denied_arg):
                return "ERROR", f"exec --disallowedTools omitted web tools: {sorted(denied_arg)}"
            child_env = seen["env"]
            for name, value in PLANTED.items():
                if name == "ANTHROPIC_BASE_URL":
                    if child_env.get(name) != url:
                        return "ERROR", "the child's endpoint is not GLIMMER_BASE_URL"
                elif name in child_env or value in json.dumps(child_env):
                    return "ERROR", f"planted {name} reached the child"
            if (
                child_env.get("HOME") == env["HOME"]
                or seen["home_mode"] != "0o700"
                or seen.get("claude_config_mode") != "0o700"
            ):
                return "ERROR", "the child did not get a private 0700 HOME and CLAUDE_CONFIG_DIR"
            return "GOOD", "exec completed"
        if proc.returncode == 3:
            if output.exists() or stream_out.exists():
                return "ERROR", "exec refused but left an artifact behind"
            first = proc.stdout.splitlines()[0] if proc.stdout else ""
            if not first.startswith(f"GLIMMER_RUN: refused ({case.get('refusal', '<none declared>')}:"):
                return "ERROR", f"exec refused for another reason: {first[:160]}"
            if case.get("check_heartbeat_stopped"):
                if not heartbeat.is_file():
                    return "ERROR", "precondition failed: stubborn grandchild never wrote heartbeat before timeout"
                time.sleep(0.15)
                snap = heartbeat.read_text()
                time.sleep(0.25)
                if heartbeat.read_text() != snap:
                    return "ERROR", "stubborn grandchild in process group survived timeout"
            return "BAD", first
        return "ERROR", f"exec exit {proc.returncode}: {both[-300:]}"

    if proc.returncode == 0:
        if not output.is_file():
            return "ERROR", "exit 0 without a packet"
        if stat.S_IMODE(output.stat().st_mode) != 0o600:
            return "ERROR", "packet is not mode 0600"
        packet = json.loads(output.read_text())
        if is_blind_anchor:
            return "GOOD", "answered by the anchor"
        try:
            glimmer.validate_packet(packet)
        except glimmer.Refused as error:
            return "ERROR", f"packet does not validate: {error}"
        if url in output.read_text():
            return "ERROR", "the endpoint address is in the packet"
        for key, want in case.get("packet", {}).items():
            if packet.get(key) != want:
                return "ERROR", f"packet[{key!r}] is {packet.get(key)!r}, expected {want!r}"
        seen = json.loads((fake_dir / "seen.json").read_text())
        child_env = seen["env"]
        for name, value in PLANTED.items():
            if name == "ANTHROPIC_BASE_URL":
                if child_env.get(name) != url:
                    return "ERROR", "the child's endpoint is not GLIMMER_BASE_URL"
            elif name in child_env or value in json.dumps(child_env):
                return "ERROR", f"planted {name} reached the child"
        if child_env.get("HOME") == env["HOME"] or seen["home_mode"] != "0o700":
            return "ERROR", "the child did not get a private 0700 HOME"
        if Path(seen["cwd"]).resolve() == repo.resolve():
            return "ERROR", "the child ran in the checkout, not the snapshot"
        if seen["pricing_py"] != committed:
            return "ERROR", "the child was not given the committed bytes of pricing.py"
        if seen["pricing_py_mode"] != "0o444" or seen["cwd_mode"] != "0o500":
            return "ERROR", "the snapshot the child was given is not read-only"
        return "GOOD", "answered"
    if proc.returncode == 3:
        if output.exists():
            return "ERROR", "refused but wrote a packet"
        first = proc.stdout.splitlines()[0] if proc.stdout else ""
        if not first.startswith(f"GLIMMER_RUN: refused ({case.get('refusal', '<none declared>')}:"):
            return "ERROR", f"refused for another reason: {first[:160]}"
        return "BAD", first
    return "ERROR", f"exit {proc.returncode}: {both[-300:]}"


with tempfile.TemporaryDirectory(prefix="glimmer-run-control-") as scratch:
    verdict, detail = judge(Path(scratch))
print(f"GLIMMER_RUN_CONTROL_DETAIL: {detail}")
print("GLIMMER_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
