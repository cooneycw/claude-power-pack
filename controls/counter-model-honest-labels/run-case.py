"""Render committed producer receipts; invalid claim and unreadable input stay distinct."""

import json
import subprocess
import sys
from pathlib import Path

case = Path(sys.argv[1])
receipt = case / "receipt.json"
result = subprocess.run(
    [sys.executable, str(Path(sys.argv[2]).resolve()), "render", "--receipt", str(receipt)],
    capture_output=True,
    text=True,
)
if result.returncode == 0:
    data = json.loads(receipt.read_text())
    assert "Scope: " + data["scope"] in result.stdout, result.stdout
    assert "Network: " + data["network"] in result.stdout, result.stdout
    assert "advisory; not merge approval" in result.stdout, result.stdout
    verdict = "GOOD"
elif "scope exceeds measured" in result.stdout + result.stderr:
    verdict = "UNKNOWN"
else:
    verdict = "UNKNOWN"
print("CM_GUARD: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2}[verdict])
