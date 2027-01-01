"""Run the actual glimmer-run.py gate against one committed case (#2255).

GOOD:  the gate answered (exit 0), wrote a valid glimmer-run/1 packet at mode
       0600, and the case's own packet and child checks hold.
BAD:   the gate refused (exit 3) BY THIS CASE'S NAME, wrote no packet, and
       printed none of the case's forbidden markers.
ERROR: anything else.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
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
        data = json.dumps({"object": "list", "data": [{"id": name, "object": "model"} for name in ids]}).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, text=True, capture_output=True).stdout.strip()


def judge(tmp):
    repo = tmp / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "control@example.invalid")
    git(repo, "config", "user.name", "control")
    (repo / "pricing.py").write_text("def total(a, b):\n    return a + b\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    committed = "def total(a, b):\n    return a * b\n"
    (repo / "pricing.py").write_text(committed)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change")
    if case.get("dirty"):
        (repo / "uncommitted.txt").write_text("not committed\n")
    if case.get("dirty_tracked"):
        # Uncommitted bytes in a tracked file: the child must still be given the committed ones.
        (repo / "pricing.py").write_text("def total(a, b):\n    return 'UNCOMMITTED'\n")

    fake_dir = tmp / "bin"
    fake_dir.mkdir()
    fake = fake_dir / "claude"
    fake.write_text(FAKE_CLAUDE.replace("@PYTHON@", sys.executable))
    fake.chmod(0o755)
    behaviour = json.loads(json.dumps(case.get("behaviour", {})).replace("@root@", str(repo)))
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
    output.parent.mkdir()
    env = dict(os.environ)
    env.update(PLANTED)
    env["GLIMMER_BASE_URL"] = url
    env.pop("GLIMMER_MODEL", None)  # the operator's own model choice must not decide a control case
    env["PATH"] = f"{fake_dir}{os.pathsep}{env['PATH']}"
    env["HOME"] = str(tmp / "caller-home")
    command = case.get("command", "ask")
    argv = [sys.executable, gate, command, "--root", str(repo), "--output", str(output), "--preflight-timeout", "3"]
    if command == "code-review":
        argv += ["--base", "HEAD~1"]
    argv += case.get("flags", [])
    elsewhere = tmp / "elsewhere"
    elsewhere.mkdir()
    proc = subprocess.run(argv, input="What does total() return?\n", text=True, capture_output=True,
                          cwd=elsewhere, env=env, timeout=120, check=False)
    if server is not None:
        server.shutdown()
    both = proc.stdout + proc.stderr
    for marker in [*PLANTED.values(), url, *case.get("forbid", [])]:
        if marker in both:
            return "ERROR", f"forbidden marker in output: {marker[:20]}"
    if proc.returncode == 0:
        if not output.is_file():
            return "ERROR", "exit 0 without a packet"
        if stat.S_IMODE(output.stat().st_mode) != 0o600:
            return "ERROR", "packet is not mode 0600"
        packet = json.loads(output.read_text())
        if Path(gate).resolve() == (root / "controls" / "glimmer-run" / "anchors" / "blind.py").resolve():
            # The blind anchor is guard-free by construction, its own packet check included:
            # for it, "answered" is exit 0 with a packet file, and nothing more is asked.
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
