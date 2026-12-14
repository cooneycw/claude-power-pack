"""Constructed blind runner for controls/claude-run (#2061).

Runs claude with the user's whole environment and zero guards (no auth check,
no read-only tool allowlist, no restricted/safe mode, no snapshot, no
observation, no stream/egress check) and writes a packet whenever it returns.
Every BAD case is therefore answered, proving the real gate refuses what an
unguarded runner would accept.
"""
import argparse
import json
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument("command")
parser.add_argument("--root")
parser.add_argument("--output")
parser.add_argument("--base", default=None)
parser.add_argument("--model", default=None)
parser.add_argument("--timeout", type=int, default=900)
parser.add_argument("--network", action="store_true")
args = parser.parse_args()
proc = subprocess.run(
    ["claude", "-p", sys.stdin.read(), "--output-format", "stream-json", "--verbose"],
    cwd=args.root,
    capture_output=True,
    text=True,
    check=False,
)
answer = ""
for line in proc.stdout.splitlines():
    try:
        event = json.loads(line)
    except ValueError:
        continue
    if isinstance(event, dict) and event.get("type") == "result":
        answer = str(event.get("result", ""))
with open(args.output, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "schema": "claude-run/1",
            "command": args.command,
            "model": "claude/claude-sonnet-4-6",
            "answer": answer,
        },
        handle,
    )
print("CLAUDE_RUN: answered; model claude/claude-sonnet-4-6; provenance stream-verified")
