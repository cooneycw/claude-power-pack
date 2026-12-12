"""Run the actual retained-evidence CLI against a committed bad/good input."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())["case"]
value = json.loads((root / "tests/fixtures/copilot/gateway-evidence.fixture").read_text())

def apply(value, mutation):
    """Plant one case: a single {path, value}, or several under "mutations".

    A case may need more than one change to reach the guard it names - a second
    upstream model also needs the budget to account for its attempt, or the
    budget check refuses it first and the model rule goes untested (#2036).
    Each planted change is asserted, so a case never runs on an unplanted input.
    """
    for change in mutation.get("mutations", [mutation]):
        target = value
        for key in change["path"][:-1]:
            target = target[key]
        last = change["path"][-1]
        if change.get("delete"):
            del target[last]
            assert last not in target, "error precondition not planted"
        else:
            target[last] = change["value"]
            assert target[last] == change["value"], "bad precondition not planted"


if case != "good":
    fixtures = root / "tests/fixtures/copilot"
    cases = json.loads((fixtures / "gateway-bad-cases.fixture").read_text())
    cases.update(json.loads((fixtures / "gateway-error-cases.fixture").read_text()))
    apply(value, cases[case])
with tempfile.TemporaryDirectory(prefix="copilot-control-") as tmp:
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
