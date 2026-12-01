"""Exercise actual writer refusals; positive copied facts remain UNKNOWN."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

case = Path(sys.argv[1])
gate = str(Path(sys.argv[2]).resolve())
config = json.loads((case / "case.json").read_text())
with tempfile.TemporaryDirectory(prefix="cm-facts-") as tmp:
    target = Path(tmp) / "receipts"
    if config["mode"] == "validate":
        target.mkdir()
        (target / "receipt.json").write_bytes((case / "receipt.json").read_bytes())
        args = ["validate", "--required", "--dir", str(target)]
    else:
        value = json.loads((case / "packet.json").read_text())
        if "plant" in config:
            cursor = value
            for key in config["plant"]:
                cursor = cursor[key]
            assert cursor == config["value"], "negative precondition was not planted"
        if config.get("different_sha"):
            assert value["envelope"]["observation"]["sha"] != config["head"]
        reviewers = Path(tmp) / "reviewers"
        reviewers.mkdir()
        args = ["write", "--dir", str(target), "--issue", "2863", "--branch", "facts-fixture",
                "--status", "ran", "--head", config["head"], "--implementer-facts", str(case / "packet.json"),
                "--reviewer-session-id", "unread-reviewer", "--claude-projects-dir", str(reviewers)]
    env = {key: value for key, value in os.environ.items()
           if key not in ("KYLE_SUBSTRATE", "KYLE_SESSION_ID", "KYLE_MCP_TOKEN")}
    result = subprocess.run([sys.executable, gate, *args], text=True, capture_output=True, env=env)
    output = result.stdout + result.stderr
    if result.returncode == 0:
        verdict = "GOOD"
    elif (config["mode"] == "facts" and result.returncode == 1
          and "COUNTER_MODEL_EVIDENCE: REFUSED" in output
          and config.get("diagnostic", "facts do not match the closed schema") in output):
        verdict = "BAD"
    elif (result.returncode == 1 and "COUNTER_MODEL_EVIDENCE: UNKNOWN" in output
          and config.get("unknown_diagnostic") and config["unknown_diagnostic"] in output):
        verdict = "UNKNOWN"
    else:
        verdict = "ERROR"
    if config["mode"] == "facts" and result.returncode:
        assert not target.exists() or not list(target.iterdir()), "a refusal emitted a receipt"
print("CM_FACTS: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2, "ERROR": 3}[verdict])
