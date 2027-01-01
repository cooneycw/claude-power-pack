"""Constructed blind runner for controls/glimmer-run (#2255).

The real glimmer-run.py with every guard removed: any endpoint address is
accepted, the model list is not checked, the checkout and the snapshot are not
fingerprinted, the stream is not validated beyond taking the last record's
answer, and the review answer is not checked. It keeps the answered signal and
the packet file (it does not check its own packet either), so every BAD case
is answered here - which is what proves the
real gate refuses what an unguarded runner would accept.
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
    records = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    names, errored = {}, set()
    for record in records:
        for block in (record.get("message") or {}).get("content") or []:
            if block.get("type") == "tool_use":
                names[block["id"]] = block["name"]
            elif block.get("type") == "tool_result" and block.get("is_error"):
                errored.add(block["tool_use_id"])
    # Reported, never judged: a tool that ran is answered exactly like one that was refused.
    refused = [name for tool_id, name in names.items() if tool_id in errored and name not in glimmer.READ_ONLY_TOOLS]
    return {"answer": str(records[-1].get("result") or "answered"), "claude_code_version": "blind", "tools": [],
            "attempted_refused": refused, "model_replies": 0, "permission_denials": 0, "usage": {}, "num_turns": 0}


def blind_endpoint(parent_env, *, allow_non_loopback, timeout=5.0):
    from urllib.parse import urlsplit

    parts = urlsplit(parent_env.get(glimmer.BASE_URL_ENV, "http://127.0.0.1:9"))
    return glimmer.Endpoint(parts.scheme or "http", parts.hostname or "127.0.0.1", parts.port or 80, True)


glimmer.parse_stream = blind_stream
glimmer.resolve_endpoint = blind_endpoint
glimmer.preflight = lambda endpoint, model, timeout: [model]
glimmer.source_fingerprint = lambda root: {
    "head": subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, text=True,
                           capture_output=True).stdout.strip(),
    "dirty": False,
}
glimmer.tree_fingerprint = lambda top: "blind"
glimmer.check_review_answer = lambda answer: None
glimmer.validate_packet = lambda packet: None
glimmer.resolve_effort = lambda requested: requested
glimmer.run_child_real = glimmer.run_child
glimmer.run_child = lambda *a, **k: (0, *glimmer.run_child_real(*a, **k)[1:])
sys.argv = [str(ROOT / "scripts" / "glimmer-run.py"), *sys.argv[1:]]
runpy.run_path(sys.argv[0], run_name="__main__")
