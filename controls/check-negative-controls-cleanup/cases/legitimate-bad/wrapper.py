import sys
import tempfile
from pathlib import Path

case = Path(sys.argv[-1])
with tempfile.TemporaryDirectory():
    finding = (case / "BAD").exists()
    print("TOY: finding" if finding else "TOY: clean")
sys.exit(1 if finding else 0)
