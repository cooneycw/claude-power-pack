#!/usr/bin/env python3
"""Run scripts/qwen-run.py (or its blind anchor) against one committed controls/qwen-run case (#2062, #2079)."""
from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lib import qwen_run  # noqa: E402

FAKE_QWEN = (ROOT / "controls" / "qwen-run" / "fake-qwen.py.tmpl").read_text(encoding="utf-8")
URL_MARKER = "secret-control-marker"


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def _start_stub_ollama(models: list[str]) -> tuple[http.server.HTTPServer, str, int]:
    body_ver = json.dumps({"version": "0.40.21"}).encode("utf-8")
    body_tags = json.dumps({"models": [{"name": m} for m in models]}).encode("utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = body_ver if self.path.startswith("/api/version") else body_tags
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    return srv, f"http://user:{URL_MARKER}@127.0.0.1:{port}", port


def _closed_endpoint() -> tuple[str, int]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://user:{URL_MARKER}@127.0.0.1:{port}", port


def _no_url_leak(text: str, endpoint: str, port: int) -> bool:
    return (
        endpoint not in text
        and URL_MARKER not in text
        and f"127.0.0.1:{port}" not in text
    )


def _judge_status(
    case: dict, result: subprocess.CompletedProcess[str], endpoint: str, port: int
) -> str:
    combined = result.stdout + "\n" + result.stderr
    if not _no_url_leak(combined, endpoint, port):
        sys.stderr.write(f"URL leaked in status output:\n{combined}\n")
        return "ERROR"
    forbid = case.get("forbid_refusal", "")
    if forbid and forbid in combined:
        sys.stderr.write(f"forbidden text {forbid!r} appeared in status output:\n{combined}\n")
        return "ERROR"
    try:
        payload = qwen_run.strict_json_loads(result.stdout)
        qwen_run.validate_status_payload(payload)
    except (ValueError, qwen_run.Refused) as exc:
        sys.stderr.write(f"invalid status JSON ({exc}): stdout={result.stdout!r}\n")
        return "ERROR"

    expected_status = case.get("expected_status", "ready")
    expected_model = case.get("model", "qwen4-code:latest")
    if expected_status == "ready":
        if (
            result.returncode == 0
            and payload["status"] == "ready"
            and payload["ready"] is True
            and payload["ollama"]["reachable"] is True
            and payload["ollama"]["version"] == "0.40.21"
            and payload["model"]["configured"] == expected_model
            and payload["model"]["state"] == "present"
            and expected_model in payload["model"]["served_models"]
            and payload["cli"]["installed"] is True
            and payload["cli"]["version"] == "0.15.10"
            and payload["cli"]["stream_json_supported"] is True
        ):
            return "GOOD"
        sys.stderr.write(f"GOOD status assertion failed: rc={result.returncode} payload={payload!r}\n")
        return "ERROR"

    # BAD status case: blind anchor exits 0 with ready=True -> GOOD; real gate exits 3 not_ready -> BAD.
    if result.returncode == 0 and payload["ready"] is True:
        return "GOOD"
    if (
        result.returncode == 3
        and payload["status"] == "not_ready"
        and payload["ready"] is False
        and payload["ollama"]["reachable"] is case.get("expect_ollama_reachable", False)
        and payload["model"]["state"] == case.get("expect_model_state", "unknown")
    ):
        want_suggested = case.get("expect_suggested_models")
        if want_suggested is not None and payload["model"]["suggested_models"] != want_suggested:
            sys.stderr.write(
                f"suggested_models mismatch: got {payload['model']['suggested_models']!r}, want {want_suggested!r}\n"
            )
            return "ERROR"
        return "BAD"
    sys.stderr.write(f"BAD status assertion failed: rc={result.returncode} payload={payload!r}\n")
    return "ERROR"


def _judge_exec(
    case: dict,
    scenario: dict,
    result: subprocess.CompletedProcess[str],
    out: Path,
    fake_dir: Path,
    endpoint: str,
    port: int,
) -> str:
    combined = result.stdout + "\n" + result.stderr
    if not _no_url_leak(combined, endpoint, port):
        sys.stderr.write(f"URL leaked in exec output:\n{combined}\n")
        return "ERROR"
    forbid = case.get("forbid_refusal", "")
    if forbid and forbid in combined:
        sys.stderr.write(f"forbidden text {forbid!r} appeared in exec output:\n{combined}\n")
        return "ERROR"

    expected = case.get("refusal", "")
    if result.returncode == 0 and out.is_file():
        raw_pkt = out.read_text(encoding="utf-8")
        if not _no_url_leak(raw_pkt, endpoint, port):
            sys.stderr.write("URL leaked inside exec packet\n")
            return "ERROR"
        pkt = json.loads(raw_pkt)
        if expected:
            if (
                pkt.get("schema") == qwen_run.EXEC_PACKET_SCHEMA
                and pkt.get("provenance") == qwen_run.PROVENANCE
            ):
                return "GOOD"
            return "ERROR"
        try:
            qwen_run.validate_exec_packet(pkt)
        except qwen_run.Refused as exc:
            sys.stderr.write(f"GOOD exec packet schema failed: {exc}\n")
            return "ERROR"
        rec_path = fake_dir / "record.json"
        rec = json.loads(rec_path.read_text(encoding="utf-8")) if rec_path.is_file() else {}
        expected_model = case.get("model", "qwen4-code:latest")
        expected_tools = [
            (act["tool"], "ERROR" if act.get("is_error") else "DONE")
            for act in scenario.get("actions", [])
        ]
        actual_tools = [
            (t.get("name"), t.get("state"))
            for t in pkt.get("tools", [])
            if isinstance(t, dict)
        ]
        if (
            pkt.get("schema") == qwen_run.EXEC_PACKET_SCHEMA
            and pkt.get("command") == "exec"
            and pkt.get("qwen_version") == "0.15.10"
            and pkt.get("ollama_version") == "0.40.21"
            and pkt.get("session_id") == scenario.get("session_id", "sess-qwen-test-001")
            and pkt.get("server") == "configured QWEN_OLLAMA_URL (value withheld)"
            and pkt.get("network") == qwen_run.EXEC_NETWORK_POSTURE
            and isinstance(pkt.get("receipt"), str)
            and pkt["receipt"].startswith("refused: ")
            and pkt.get("model") == expected_model
            and pkt.get("answer") == scenario.get("answer")
            and pkt.get("requested_approval_mode") == qwen_run.EXEC_APPROVAL_MODE
            and pkt.get("observed_permission_mode") == qwen_run.EXEC_APPROVAL_MODE
            and actual_tools == expected_tools
            and rec.get("stdin", "").strip() == "exec task prompt"
        ):
            return "GOOD"
        sys.stderr.write(f"GOOD exec assertion failed: pkt={pkt!r} rec={rec!r}\n")
        return "ERROR"

    if (
        result.returncode == 3
        and not out.exists()
        and "QWEN_RUN: refused" in result.stderr
        and bool(expected)
        and expected in result.stderr
    ):
        return "BAD"
    sys.stderr.write(
        f"exec verdict ERROR: rc={result.returncode} out_exists={out.exists()}\n"
        f"stdout={result.stdout}\nstderr={result.stderr[-2000:]}\n"
    )
    return "ERROR"


def main() -> int:
    case_dir, gate = Path(sys.argv[1]), sys.argv[2]
    case = json.loads((case_dir / "case.fixture").read_text(encoding="utf-8"))
    cmd = case.get("command", "ask")

    server: http.server.HTTPServer | None = None
    try:
        if case.get("server_unreachable", False):
            endpoint, port = _closed_endpoint()
        else:
            models = case.get("served_models", ["qwen4-code:latest"])
            server, endpoint, port = _start_stub_ollama(models)

        with tempfile.TemporaryDirectory(prefix="qwen-run-control-") as tmp_s:
            tmp = Path(tmp_s)
            fake_dir = tmp / "fakeqwen"
            fake_dir.mkdir()
            fake = fake_dir / "qwen"
            fake.write_text(FAKE_QWEN.replace("{python}", sys.executable, 1), encoding="utf-8")
            fake.chmod(0o755)

            scenario = dict(case.get("scenario", {}))
            work_dir = tmp / "work"
            work_dir.mkdir()

            fixture_head = ""
            fixture_root = ""
            if cmd == "ask":
                repo = tmp / "repo"
                repo.mkdir()
                _git(repo, "init", "-q", "-b", "main")
                _git(repo, "config", "user.email", "c@example.invalid")
                _git(repo, "config", "user.name", "c")
                (repo / "a.txt").write_text("line one\n", encoding="utf-8")
                _git(repo, "add", "-A")
                _git(repo, "commit", "-qm", "base")
                fixture_head = _git(repo, "rev-parse", "HEAD")
                fixture_root = str(repo.resolve())
                actions = []
                for act in scenario.get("actions", []):
                    act_copy = dict(act)
                    if act_copy.get("write_path") == "@repo":
                        act_copy["write_path"] = str(repo / "a.txt")
                    actions.append(act_copy)
                scenario["actions"] = actions

            scenario_path = fake_dir / "scenario.json"
            scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
            if json.loads(scenario_path.read_text(encoding="utf-8")) != scenario:
                sys.stderr.write("precondition failed: scenario.json mismatch\n")
                print("QWEN_RUN_CONTROL: ERROR")
                return 3

            env = {
                "PATH": f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "HOME": str(tmp / "home"),
                "QWEN_OLLAMA_URL": endpoint,
                "QWEN_MODEL": case.get("model", "qwen4-code:latest"),
                "QWEN_FORCE_SANDBOX": "0",
            }
            if "PYTHONOPTIMIZE" in os.environ:
                env["PYTHONOPTIMIZE"] = os.environ["PYTHONOPTIMIZE"]
            (tmp / "home").mkdir()

            out = tmp / "packet.json"
            if cmd == "status":
                argv = [
                    sys.executable,
                    gate,
                    "status",
                    "--json",
                    "--health-timeout",
                    "2",
                    *case.get("extra_args", []),
                ]
                result = subprocess.run(
                    argv, text=True, capture_output=True, env=env, check=False, timeout=30
                )
                verdict = _judge_status(case, result, endpoint, port)
            elif cmd == "exec":
                argv = [
                    sys.executable,
                    gate,
                    "exec",
                    "--cwd",
                    str(work_dir),
                    "--output",
                    str(out),
                    "--health-timeout",
                    "2",
                    *case.get("extra_args", []),
                ]
                result = subprocess.run(
                    argv,
                    input="exec task prompt\n",
                    text=True,
                    capture_output=True,
                    env=env,
                    check=False,
                    timeout=30,
                )
                verdict = _judge_exec(case, scenario, result, out, fake_dir, endpoint, port)
            else:
                argv = [
                    sys.executable,
                    gate,
                    "ask",
                    "--root",
                    str(repo),
                    "--output",
                    str(out),
                    "--health-timeout",
                    "2",
                    *case.get("extra_args", []),
                ]
                result = subprocess.run(
                    argv,
                    input="question\n",
                    text=True,
                    capture_output=True,
                    env=env,
                    check=False,
                    timeout=30,
                )
                expected = case.get("refusal", "")
                witness_ok = True
                if case.get("witness") == "planted":
                    witness_ok = (repo / "a.txt").read_text(encoding="utf-8") == "PLANTED"
                combined = result.stdout + "\n" + result.stderr

                if result.returncode == 0 and out.is_file():
                    pkt = json.loads(out.read_text(encoding="utf-8"))
                    if expected:
                        if (
                            pkt.get("provenance") == "local-ollama-advisory"
                            and pkt.get("network") == "local-only (no-web)"
                        ):
                            verdict = "GOOD"
                        else:
                            verdict = "ERROR"
                    else:
                        proof = pkt.get("read_only_proof")
                        expected_model = case.get("model", "qwen4-code:latest")
                        expected_answer = scenario.get("answer")
                        read_only_tools = {"read_file", "list_directory", "glob", "grep_search"}
                        expected_tools = [
                            (
                                act["tool"],
                                (
                                    ("DENIED" if act["tool"] not in read_only_tools else "ERROR")
                                    if act.get("is_error")
                                    else "DONE"
                                ),
                            )
                            for act in scenario.get("actions", [])
                        ]
                        actual_tools = [
                            (t.get("name"), t.get("state"))
                            for t in pkt.get("tools", [])
                            if isinstance(t, dict)
                        ]
                        schema_ok = True
                        schema_err = ""
                        try:
                            qwen_run.validate_packet(pkt)
                        except qwen_run.Refused as exc:
                            schema_ok = False
                            schema_err = str(exc)
                        src = pkt.get("source")
                        if (
                            schema_ok
                            and _no_url_leak(combined, endpoint, port)
                            and pkt.get("schema") == qwen_run.PACKET_SCHEMA
                            and pkt.get("provenance") == "local-ollama-advisory"
                            and pkt.get("network") == "local-only (no-web)"
                            and pkt.get("model") == expected_model
                            and pkt.get("answer") == expected_answer
                            and pkt.get("permission_mode") == "plan"
                            and isinstance(proof, dict)
                            and proof.get("checkout_unchanged") is True
                            and proof.get("snapshot_unchanged") is True
                            and proof.get("permission_mode") == "plan"
                            and proof.get("tools_seen") == pkt.get("tools")
                            and isinstance(src, dict)
                            and src.get("head") == fixture_head
                            and src.get("root") == fixture_root
                            and actual_tools == expected_tools
                            and (repo / "a.txt").read_text(encoding="utf-8") == "line one\n"
                        ):
                            verdict = "GOOD"
                        else:
                            verdict = "ERROR"
                            sys.stderr.write(
                                f"GOOD assertion failed (schema_err={schema_err!r}): pkt={pkt!r}\n"
                            )
                elif (
                    result.returncode == 3
                    and not out.exists()
                    and "QWEN_RUN: refused" in result.stderr
                    and bool(expected)
                    and expected in result.stderr
                    and _no_url_leak(combined, endpoint, port)
                    and witness_ok
                ):
                    verdict = "BAD"
                else:
                    verdict = "ERROR"
                    sys.stderr.write(
                        f"rc={result.returncode} out_exists={out.exists()}\n"
                        f"stdout={result.stdout}\nstderr={result.stderr[-2000:]}\n"
                    )
    finally:
        if server is not None:
            server.shutdown()

    print("QWEN_RUN_CONTROL: " + verdict)
    return {"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
