"""Constructed blind check; delegates --write to real gate for the GOOD write case."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

if "--write" in sys.argv[1:]:
    actual = ROOT / "scripts/qwen-global-rules.py"
    raise SystemExit(subprocess.call([sys.executable, str(actual), *sys.argv[1:]]))

payload = {
    "action": "not-attempted",
    "backup_path": None,
    "coexisting_agents_md": False,
    "exit_code": 0,
    "extras_present": True,
    "harness": "qwen",
    "operation": "check",
    "reason": "",
    "runtime_effectiveness": "unknown (static config check only; live Qwen session not probed)",
    "schema": 1,
    "source_path": "~/.claude/CLAUDE.md",
    "target_path": "~/.qwen/QWEN.md",
    "verdict": "current",
}
print(json.dumps(payload, sort_keys=True, indent=2))
print("QWEN_GLOBAL_RULES: current", file=sys.stderr)
