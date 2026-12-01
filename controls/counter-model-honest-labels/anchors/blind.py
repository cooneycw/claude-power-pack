"""CONSTRUCTED: render claims directly, without comparing actual measurements."""
import json
import sys
from pathlib import Path
try:
    data = json.loads(Path(sys.argv[3]).read_text())
except ValueError:
    print("COUNTER_MODEL_RENDER: unknown")
    raise SystemExit(1)
print("Scope: " + data["scope"])
print("Network: " + data["network"])
print("Required review: advisory; not merge approval")
