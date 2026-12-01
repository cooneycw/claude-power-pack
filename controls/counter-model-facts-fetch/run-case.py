"""Actual receipt writes against an owned service; a fetch-only mutant is blind."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from fixture import REAL_GATE, writer_case

if shutil.which("git") is None:
    print("CM_FETCH: unavailable - git")
    raise SystemExit(3)
case = Path(sys.argv[1])
gate = Path(sys.argv[2]).resolve()
config = json.loads((case / "case.json").read_text())
packet = json.loads((case / "packet.json").read_text())
with tempfile.TemporaryDirectory(prefix="cm-facts-fetch-") as tmp:
    with writer_case(tmp, gate, packet, config["behavior"]) as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        output = result.stdout + result.stderr
        paths = list(context.receipts.glob("*.json"))
        if result.returncode == 0:
            # A blind print of success is not a receipt. The actual mutant
            # retains every other writer step and must emit a valid artifact.
            assert len(paths) == 1, "a clean writer answer must emit one receipt"
            offline = {key: value for key, value in context.env.items() if not key.startswith("KYLE_")}
            checked = subprocess.run([sys.executable, str(REAL_GATE), "validate", "--required",
                                      "--dir", str(context.receipts)], cwd=context.repo, env=offline,
                                     capture_output=True, text=True)
            assert checked.returncode == 0, checked.stdout + checked.stderr
            verdict = "GOOD"
        elif (result.returncode == 1 and "COUNTER_MODEL_EVIDENCE: REFUSED" in output
              and config.get("diagnostic") and config["diagnostic"] in output):
            assert not paths
            verdict = "BAD"
        elif (result.returncode == 1 and "COUNTER_MODEL_EVIDENCE: UNKNOWN" in output
              and config.get("unknown_diagnostic") and config["unknown_diagnostic"] in output):
            assert not paths
            verdict = "UNKNOWN"
        else:
            verdict = "ERROR"
        assert not context.traps, "a redirect or discovered proxy received a request"
print("CM_FETCH: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2, "ERROR": 3}[verdict])
