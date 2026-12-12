"""Validate real CPP-writer output, then planted retained-evidence defects."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())["case"]
value = json.loads((root / "tests/fixtures/copilot/receipt.fixture").read_text())
if case != "good":
    mutation = json.loads((root / "tests/fixtures/copilot/receipt-bad-cases.fixture").read_text())[case]
    # One {path, value}, or several under "mutations" when a case must change
    # values together to reach the one guard it names (#2038).
    for change in mutation.get("mutations", [mutation]):
        target = value
        for key in change["path"][:-1]:
            target = target[key]
        if change.get("delete"):
            del target[change["path"][-1]]
            assert change["path"][-1] not in target, "bad precondition not planted"
        else:
            target[change["path"][-1]] = change["value"]
            assert target[change["path"][-1]] == change["value"], "bad precondition not planted"
with tempfile.TemporaryDirectory(prefix="copilot-receipt-control-", dir="/tmp") as tmp:
    (Path(tmp) / "receipt.json").write_text(json.dumps(value))
    result = subprocess.run([sys.executable, sys.argv[2], "validate", "--required", "--dir", tmp],
                            text=True, capture_output=True, check=False)
    if result.returncode == 0 and "COUNTER_MODEL_RECEIPTS: ok" in result.stdout:
        verdict = "GOOD"
    elif result.returncode == 1 and "COUNTER_MODEL_RECEIPTS: invalid" in result.stdout:
        verdict = "BAD"
    else:
        verdict = "ERROR"
print("COPILOT_RECEIPT_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
