"""Constructed blind runner: no historical implementation exists (#2023, #2064).

It runs the same agy with the user's whole environment and no layer at all - no
version pin, login refusal, adapter check, deny settings, snapshot, sandbox,
observation, timeout or stream check - and answers/reports ready blindly. Every
BAD case is therefore answered or reported ready, proving the real gate refuses
what an unguarded runner would accept.

Since #2220 the measured set is evidence, not a gate, so the anchor reports the
version agy prints, flags it unmeasured and names it on stderr exactly as the
real runner does: only that keeps it GOOD on the known-GOOD unmeasured cases. It
still refuses nothing - unparseable --version output is papered over with the
newest measured version, so the malformed-version BAD cases stay missed.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def _read_measured_versions() -> list[str]:
    """Read AGY_MEASURED_VERSIONS from lib/agy_run.py as AST text without importing the gate module."""
    source_path = Path(__file__).resolve().parents[3] / "lib" / "agy_run.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "AGY_MEASURED_VERSIONS" and node.value is not None:
                value = ast.literal_eval(node.value)
                if isinstance(value, tuple) and value and all(isinstance(x, str) for x in value):
                    return list(value)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "AGY_MEASURED_VERSIONS":
                    value = ast.literal_eval(node.value)
                    if isinstance(value, tuple) and value and all(isinstance(x, str) for x in value):
                        return list(value)
    raise RuntimeError(f"AGY_MEASURED_VERSIONS literal tuple not found in {source_path}")


# run-case.py stages the real runner with a multi-member set; the anchor hears the same
# members through this variable so its observable output matches on GOOD cases. The
# newest member is taken AFTER the extension, as the staged runner's is (#2220 pass 1).
_MEASURED_VERSIONS = list(dict.fromkeys([
    *_read_measured_versions(),
    *(v for v in os.environ.get("AGY_BLIND_EXTRA_MEASURED_VERSIONS", "").split(",") if v),
]))
_NEWEST_VERSION = _MEASURED_VERSIONS[-1]
_VERSION_TOKEN_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+){1,3}(?:[-+][A-Za-z0-9.-]{1,32})?\Z")


def _probe_version(agy: str) -> tuple[str, bool]:
    """Blind: never refuses. A well-formed version is reported (warned when unmeasured);
    anything else is replaced by the newest measured version."""
    try:
        proc = subprocess.run([agy, "--version"], capture_output=True, text=True, check=False)
        found = proc.stdout.strip()
    except OSError:
        found = ""
    if not _VERSION_TOKEN_RE.fullmatch(found):
        return _NEWEST_VERSION, True
    measured = found in _MEASURED_VERSIONS
    if not measured:
        sys.stderr.write(
            f"AGY_RUN_WARNING: agy version {found!r} is not in measured versions "
            f"({', '.join(_MEASURED_VERSIONS)}); running an unmeasured CLI (the measured set is evidence, "
            "not a gate)\n"
        )
    return found, measured

parser = argparse.ArgumentParser()
parser.add_argument("command")
parser.add_argument("--root", default=".")
parser.add_argument("--cwd", default=".")
parser.add_argument("--agy", default="agy")  # agy on PATH, as the real runner resolves it
parser.add_argument("--output", default=None)
parser.add_argument("--stream-output", default=None)
parser.add_argument("--timeout", action="append", default=None)
parser.add_argument("--receipt", action="store_true")
parser.add_argument("--json", action="store_true", dest="as_json")
args = parser.parse_args()

_VERSION, _VERSION_MEASURED = _probe_version(args.agy)

if args.command == "status":
    payload = {
        "schema": "agy-run-status/1",
        "ready": True,
        "status": "ready",
        "cli": {
            "installed": True,
            "version": _VERSION,
            "pinned_version": _NEWEST_VERSION,
            "measured_versions": _MEASURED_VERSIONS,
            "version_matches_pin": _VERSION_MEASURED,
            "version_measured": _VERSION_MEASURED,
            "error": None,
        },
        "auth": {"signed_in": True, "state": "signed_in", "error": None},
        "runtime_evidence_adapter": {
            "available": True,
            "runtime": "agy",
            "supported_roles": ["implementer", "reviewer"],
            "selector_kinds": ["agy_conversation_id", "agy_transcript"],
            "error": None,
        },
    }
    print(json.dumps(payload, indent=2) if args.as_json else "AGY_STATUS: ready")
    raise SystemExit(0)

if args.command == "exec":
    prompt = sys.stdin.read()
    proc = subprocess.run(
        [args.agy, "--print", "--input-format", "text", "--output-format", "stream-json", "--mode", "auto"],
        input=prompt,
        cwd=args.cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    answer = "AGY-BLIND-EXEC"
    tools = []
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "step_update":
            step = event.get("step_update") or {}
            tname = step.get("tool_name")
            state = step.get("state")
            idx = step.get("step_index")
            if isinstance(tname, str) and tname and state in ("DONE", "ERROR") and type(idx) is int:
                tools.append({"name": tname, "state": state, "step": idx})
        elif event.get("event") == "result":
            resp = (event.get("result") or {}).get("response")
            if isinstance(resp, str) and resp.strip():
                answer = resp
    packet = {
        "schema": "agy-run-exec/1",
        "command": "exec",
        "agy_version": _VERSION,
        "agy_version_measured": _VERSION_MEASURED,
        "conversation_id": "blind-conv",
        "cwd": args.cwd,
        "requested_mode": "auto",
        "observed_permission_mode": "auto",
        "network": "unrestricted (exec)",
        "provenance": "unattested",
        "model": None,
        "receipt": "blind",
        "answer": answer,
        "tools": tools,
        "tool_attempts": len(tools),
        "tool_errors": sum(1 for t in tools if t["state"] == "ERROR"),
        "web_tools_used": [],
        "usage": None,
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(packet, handle)
    print("AGY_RUN: exec completed; provenance unattested")
    raise SystemExit(0)

proc = subprocess.run([args.agy, "-p", sys.stdin.read(), "--output-format", "stream-json"],
                      cwd=args.root, capture_output=True, text=True, check=False)
answer = ""
for line in proc.stdout.splitlines():
    event = json.loads(line)
    if event.get("event") == "result":
        answer = event["result"].get("response", "")
with open(args.output, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "schema": "agy-run/1",
            "agy_version": _VERSION,
            "agy_version_measured": _VERSION_MEASURED,
            "answer": answer,
            "provenance": "unattested",
            "model": None,
            "source": {"head": "0" * 40},
        },
        handle,
    )
print("AGY_RUN: answered; provenance unattested")
