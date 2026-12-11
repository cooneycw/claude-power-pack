"""Run the actual retained-evidence CLI against a committed bad/good input."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())["case"]
value = json.loads((root / "tests/fixtures/copilot/gateway-evidence.fixture").read_text())
if case != "good":
    mutation = json.loads((root / "tests/fixtures/copilot/gateway-bad-cases.fixture").read_text())[case]
    target = value
    for key in mutation["path"][:-1]:
        target = target[key]
    target[mutation["path"][-1]] = mutation["value"]
    assert target[mutation["path"][-1]] == mutation["value"], "bad precondition not planted"
with tempfile.TemporaryDirectory(prefix="copilot-control-", dir="/tmp") as tmp:
    packet = Path(tmp) / "packet.fixture"
    packet.write_text(json.dumps(value))
    result = subprocess.run([sys.executable, sys.argv[2], "validate", "--input", str(packet)],
                            text=True, capture_output=True, check=False)
    if result.returncode == 0 and "structurally valid; not reauthenticated" in result.stdout:
        verdict = "GOOD"
    elif result.returncode == 3 and "no receipt claimed" in result.stderr:
        verdict = "BAD"
    else:
        verdict = "ERROR"
print("COPILOT_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
