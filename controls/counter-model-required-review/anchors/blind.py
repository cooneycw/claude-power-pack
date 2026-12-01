"""CONSTRUCTED: read receipt and copy claims without consulting REQUIRED posture."""

import json
import sys
from pathlib import Path

args = sys.argv[1:]
if args[0] == "validate":
    paths = Path(args[args.index("--dir") + 1]).glob("*.json")
elif args[0] == "render":
    paths = [Path(args[args.index("--receipt") + 1])]
else:
    directory = Path(args[args.index("--root") + 1]) / "docs/measurements/counter-model"
    paths = directory.glob("*.json")
try:
    data = [json.loads(path.read_text()) for path in paths]
except ValueError:
    print("COUNTER_MODEL: unknown unreadable receipt")
    raise SystemExit(1)
if args[0] == "enrolment":
    print("FLOW_FINISH_GATE_COUNTER_MODEL: receipt: fixture.json")
    raise SystemExit(10)
if args[0] == "render":
    receipt = data[0]
    print("Scope: " + receipt["scope"])
    print("Network: " + receipt["network"])
    if receipt.get("required_review_skip_reason"):
        print("honestly skipped: " + receipt["required_review_skip_reason"])
    elif receipt.get("review_limitations"):
        print("accepted with limitation: network not measured (no probe)")
else:
    print("COUNTER_MODEL_RECEIPTS: ok")
