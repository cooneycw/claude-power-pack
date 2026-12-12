"""Constructed blind runner: no historical implementation exists (#2023 is new).

It runs the same agy with the user's whole environment and no layer at all - no
version pin, deny settings, snapshot, sandbox, observation or stream check - and
answers with an unattested packet whenever agy exits 0. Every BAD case is
therefore answered, which is what the real gate must refuse.
"""
import argparse
import json
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument("command")
parser.add_argument("--root")
parser.add_argument("--agy", default="agy")  # agy on PATH, as the real runner resolves it
parser.add_argument("--output")
parser.add_argument("--receipt", action="store_true")
args = parser.parse_args()
proc = subprocess.run([args.agy, "-p", sys.stdin.read(), "--output-format", "stream-json"],
                      cwd=args.root, capture_output=True, text=True, check=False)
answer = ""
for line in proc.stdout.splitlines():
    event = json.loads(line)
    if event.get("event") == "result":
        answer = event["result"].get("response", "")
with open(args.output, "w") as handle:
    json.dump({"schema": "agy-run/1", "answer": answer, "provenance": "unattested"}, handle)
print("AGY_RUN: answered; provenance unattested")
