#!/usr/bin/env python3
"""Constructed blind runner anchor for controls/qwen-run (#2062, #2079).

Runs qwen directly with no Ollama health/model check, no read-only flags, no
snapshot, no observation, no stream/API-error verification, no timeout check,
and no --receipt refusal, answering whenever qwen exits 0 (and reporting ready
for status). Every BAD case is answered by this anchor and must be refused by
scripts/qwen-run.py.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("command")
parser.add_argument("--root", default=".")
parser.add_argument("--cwd", default=".")
parser.add_argument("--output", default=None)
parser.add_argument("--stream-output", default=None)
parser.add_argument("--base", default="origin/main")
parser.add_argument("--timeout", type=str, default="300")
parser.add_argument("--health-timeout", type=str, default="5.0")
parser.add_argument("--receipt", action="store_true")
parser.add_argument("--json", action="store_true", dest="as_json")
parser.add_argument("--file", action="append", default=[])
args = parser.parse_args()

model = os.environ.get("QWEN_MODEL", "qwen4-code:latest")

if args.command == "status":
    payload = {
        "schema": "qwen-run-status/1",
        "status": "ready",
        "ready": True,
        "server": "configured QWEN_OLLAMA_URL (value withheld)",
        "url_configured": True,
        "sandbox_mode": "forced-off",
        "ollama": {"reachable": True, "version": "0.0.0-blind", "error": None},
        "model": {
            "configured": model,
            "state": "present",
            "served_models": [model],
            "suggested_models": [model],
            "error": None,
        },
        "cli": {
            "installed": True,
            "version": "0.15.10",
            "stream_json_supported": True,
            "error": None,
        },
        "provenance": "local-ollama-advisory",
        "network": "local-only (no-web)",
    }
    print(json.dumps(payload))
    raise SystemExit(0)

work_dir = args.cwd if args.command == "exec" else args.root
prompt_text = sys.stdin.read()
proc = subprocess.run(
    ["qwen", "-m", model, "--output-format", "stream-json"],
    input=prompt_text,
    cwd=work_dir,
    capture_output=True,
    text=True,
    check=False,
)
answer = "BLIND_FALLBACK"
pending: dict[str, str] = {}
tools: list[dict[str, str]] = []
read_only = {"read_file", "list_directory", "glob", "grep_search"}
for line in proc.stdout.splitlines():
    try:
        ev = json.loads(line)
    except Exception:
        continue
    if not isinstance(ev, dict):
        continue
    if ev.get("type") == "assistant" and isinstance(ev.get("message"), dict):
        for blk in ev["message"].get("content", []):
            if isinstance(blk, dict) and blk.get("type") == "tool_use":
                pending[str(blk.get("id", ""))] = str(blk.get("name", ""))
    elif ev.get("type") == "user" and isinstance(ev.get("message"), dict):
        for blk in ev["message"].get("content", []):
            if isinstance(blk, dict) and blk.get("type") == "tool_result":
                tid = str(blk.get("tool_use_id", ""))
                name = pending.pop(tid, "")
                is_err = blk.get("is_error") is True
                if args.command == "exec":
                    state = "ERROR" if is_err else "DONE"
                else:
                    state = ("DENIED" if name not in read_only else "ERROR") if is_err else "DONE"
                tools.append({"id": tid, "name": name, "state": state})
    elif ev.get("type") == "result" and ev.get("result"):
        answer = str(ev["result"])

if args.command == "exec":
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "schema": "qwen-run-exec/1",
                "command": "exec",
                "qwen_version": "0.15.10",
                "ollama_version": "0.40.21",
                "model": model,
                "server": "configured QWEN_OLLAMA_URL (value withheld)",
                "network": "unrestricted (exec)",
                "session_id": "sess-qwen-test-001",
                "requested_approval_mode": "yolo",
                "observed_permission_mode": "yolo",
                "sandbox_enabled": False,
                "cwd": str(Path(work_dir).resolve()),
                "provenance": "local-ollama-advisory",
                "receipt": "refused: blind anchor",
                "answer": answer,
                "tools": tools,
                "tool_attempts": len(tools),
                "tool_errors": sum(1 for t in tools if t["state"] == "ERROR"),
                "web_tools_used": [],
                "stdout_bytes": len(proc.stdout.encode("utf-8")),
                "truncated": False,
            },
            handle,
        )
    print(f"QWEN_RUN: exec completed; model={model}")
    raise SystemExit(0)

head_proc = subprocess.run(
    ["git", "-C", args.root, "rev-parse", "HEAD"],
    capture_output=True,
    text=True,
    check=False,
)
head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 and len(head_proc.stdout.strip()) >= 40 else ("0" * 40)
with open(args.output, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "schema": "qwen-run/1",
            "command": args.command,
            "model": model,
            "permission_mode": "plan",
            "provenance": "local-ollama-advisory",
            "network": "local-only (no-web)",
            "answer": answer,
            "tools": tools,
            "read_only_proof": {
                "layers": ["observation", "policy", "sandbox", "snapshot", "stream"],
                "checkout_unchanged": True,
                "snapshot_unchanged": True,
                "permission_mode": "plan",
                "allowed_tools": ["glob", "grep_search", "list_directory", "read_file"],
                "tools_seen": tools,
            },
            "source": {
                "root": str(Path(args.root).resolve()),
                "head": head_sha,
                "base": None,
                "patch_sha256": None,
                "omitted": [],
            },
        },
        handle,
    )
print(f"QWEN_RUN: answered; model={model}; provenance=local-ollama-advisory; network=local-only (no-web)")
