"""Constructed blind verify; real refresh retained for the GOOD refresh case."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from lib.host_update.host import BACKENDS, DEFERRED, INCLUDED  # noqa: E402

if sys.argv[1] == "refresh":
    actual = ROOT / "scripts/cpp-host-update.py"
    raise SystemExit(subprocess.call([sys.executable, str(actual), *sys.argv[1:]]))

source_root = None
for idx, arg in enumerate(sys.argv[1:], start=1):
    if arg == "--source-root" and idx + 1 < len(sys.argv):
        source_root = sys.argv[idx + 1]
        break

revision = "0" * 40
if source_root:
    proc = subprocess.run(["git", "-C", source_root, "rev-parse", "HEAD"], capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout.strip():
        revision = proc.stdout.strip()

rows = []
for name in INCLUDED:
    is_qwen = name == "qwen"
    stage = {
        "state": "current" if is_qwen else "not-applicable",
        "expected_packages": 31 if is_qwen else 0,
        "expected_members": 45 if is_qwen else 0,
        "examined_members": 45 if is_qwen else 0,
        "conflicts": [],
        "reason": "",
    }
    rows.append({
        "harness": name,
        "backend": BACKENDS[name],
        "revision": revision,
        "selected": is_qwen,
        "exit_code": 0 if is_qwen else 5,
        "before": stage,
        "after": stage,
        "action": "unchanged" if is_qwen else "not-attempted",
        "reason": "",
        "remedy": "",
    })

print(json.dumps({
    "schema": 2,
    "coverage": "partial",
    "backend": "mixed",
    "included": list(INCLUDED),
    "unimplemented": list(DEFERRED),
    "revision": revision,
    "exit_code": 0,
    "results": rows,
}))
print("HOST_UPDATE: current (constructed blind verifier)", file=sys.stderr)
