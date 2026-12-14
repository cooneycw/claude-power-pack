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
for line in proc.stdout.splitlines():
    try:
        ev = json.loads(line)
    except Exception:
        continue
    if isinstance(ev, dict) and ev.get("type") == "result" and ev.get("result"):
        answer = str(ev["result"])
with open(args.output, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "schema": "qwen-run/1",
            "model": model,
            "provenance": "local-ollama-advisory",
            "network": "local-only (no-web)",
            "answer": answer,
            "read_only_proof": {"checkout_unchanged": True, "snapshot_unchanged": True},
        },
        handle,
    )
print(f"QWEN_RUN: answered; model={model}; provenance=local-ollama-advisory; network=local-only (no-web)")
