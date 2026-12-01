"""CONSTRUCTED: reads the receipt, but never checks required posture."""
import json
import sys
from pathlib import Path

args = sys.argv[1:]
if args[0] == "validate":
    directory = Path(args[args.index("--dir") + 1])
else:
    directory = Path(args[args.index("--root") + 1]) / "docs/measurements/counter-model"
try:
    for path in directory.glob("*.json"):
        json.loads(path.read_text())
except ValueError:
    print("COUNTER_MODEL: unknown unreadable receipt")
    raise SystemExit(1)
if args[0] == "enrolment":
    print("FLOW_FINISH_GATE_COUNTER_MODEL: receipt: fixture.json")
    raise SystemExit(10)
print("COUNTER_MODEL_RECEIPTS: ok")
