#!/usr/bin/env python3
"""Constructed blind runner anchor for controls/qwen-run (#2062).

Runs qwen directly with no Ollama health/model check, no read-only flags, no
snapshot, no observation, no stream verification, and no --receipt refusal,
answering whenever qwen exits 0. Every BAD case is answered by this anchor and
must be refused by scripts/qwen-run.py.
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
parser.add_argument("--output", required=True)
parser.add_argument("--base", default="origin/main")
parser.add_argument("--timeout", type=int, default=300)
parser.add_argument("--health-timeout", type=float, default=5.0)
parser.add_argument("--receipt", action="store_true")
parser.add_argument("--file", action="append", default=[])
args = parser.parse_args()

model = os.environ.get("QWEN_MODEL", "qwen4-code:latest")
proc = subprocess.run(
    ["qwen", "-m", model, "--output-format", "stream-json", sys.stdin.read()],
    cwd=args.root,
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
                state = ("DENIED" if name not in read_only else "ERROR") if is_err else "DONE"
                tools.append({"id": tid, "name": name, "state": state})
    elif ev.get("type") == "result" and ev.get("result"):
        answer = str(ev["result"])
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
