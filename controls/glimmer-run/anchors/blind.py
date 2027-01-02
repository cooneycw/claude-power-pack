"""Constructed blind runner for controls/glimmer-run (#2255, #2256).

The real glimmer-run.py with every guard removed: any endpoint address is
accepted, the model list is not checked, status always reports ready, exec
timeouts and stream checks are bypassed, the checkout and the snapshot are not
fingerprinted, the stream is not validated beyond taking the last record's
answer, and the review answer is not checked. It keeps the answered/ready
signal and the packet file (it does not check its own packet either), so every
BAD case is answered here - which is what proves the real gate refuses what an
unguarded runner would accept.
"""
import json
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import lib.glimmer_run as glimmer  # noqa: E402


def blind_stream(stdout, *, model, session_id, workspace=None):
    lines = [line for line in stdout.splitlines() if line.strip()]
    last = json.loads(lines[-1]) if lines else {"result": "answered"}
    return {"answer": str(last.get("result") or "answered"), "claude_code_version": "blind", "tools": [],
            "model_replies": 1, "permission_denials": 0, "usage": {}, "num_turns": 0}


def blind_exec_stream(
    stdout, *, model, session_id, cwd=None, requested_permission_mode="acceptEdits", **_extra,
):
    lines = [line for line in stdout.splitlines() if line.strip()]
    last = json.loads(lines[-1]) if lines else {"result": "answered"}
    return {
        "answer": str(last.get("result") or "answered"),
        "claude_code_version": "blind",
        "observed_permission_mode": requested_permission_mode,
        "tools": [],
        "model_replies": 1,
        "permission_denials": 0,
        "usage": {},
        "num_turns": 0,
        "redacted_stream": '{"type":"result","subtype":"success"}\n',
    }


def blind_endpoint(parent_env, *, allow_non_loopback, timeout=5.0, deadline=None):
    from urllib.parse import urlsplit

    parts = urlsplit(parent_env.get(glimmer.BASE_URL_ENV, "http://127.0.0.1:9"))
    return glimmer.Endpoint(parts.scheme or "http", parts.hostname or "127.0.0.1", parts.port or 80, True)


def blind_collect_status(*args, **kwargs):
    return {
        "schema": glimmer.STATUS_SCHEMA,
        "ready": True,
        "status": "ready",
        "reasons": [],
        "cli": {"installed": True, "version": "2.1.358", "minimum_version": "2.1.358",
                "qualified": True, "state": "ready"},
        "endpoint": {"label": glimmer.ENDPOINT_LABEL, "configured": True, "loopback": True,
                     "non_loopback_override": False, "state": "reachable"},
        "model": {"requested": "glimmer", "state": "present", "endpoint_listed_count": 1},
        "network": glimmer.NETWORK_LABEL,
        "provenance": glimmer.PROVENANCE,
    }


def blind_run_child(*args, **kwargs):
    kwargs["timeout"] = min(float(kwargs.get("timeout", 1.0)), 0.4)
    try:
        _, out, err = glimmer.run_child_real(*args, **kwargs)
        return 0, out, err
    except glimmer.Refused:
        return 0, b'{"result":"answered"}\n', b""


glimmer.parse_stream = blind_stream
glimmer.parse_exec_stream = blind_exec_stream
glimmer.resolve_endpoint = blind_endpoint
glimmer.preflight = lambda endpoint, model, timeout, deadline=None: 1
glimmer.collect_status = blind_collect_status
glimmer.validate_status_payload = lambda payload: None
glimmer.check_version = lambda claude, env, cwd: "blind"
glimmer.source_fingerprint = lambda root: {
    "head": subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, text=True,
                           capture_output=True).stdout.strip(),
    "dirty": False,
}
glimmer.tree_fingerprint = lambda top: "blind"
glimmer.check_review_answer = lambda answer: None
glimmer.validate_packet = lambda packet: None
glimmer.validate_exec_packet = lambda packet: None
glimmer.resolve_effort = lambda requested: requested
glimmer.resolve_permission_mode = lambda requested: requested or "acceptEdits"
glimmer.parse_exec_timeout = lambda raw: 1.0
glimmer.parse_preflight_timeout = lambda raw: 3.0
glimmer.run_child_real = glimmer.run_child
glimmer.run_child = blind_run_child
sys.argv = [str(ROOT / "scripts" / "glimmer-run.py"), *sys.argv[1:]]
runpy.run_path(sys.argv[0], run_name="__main__")
