"""Constructed blind check; real merge retained for the GOOD merge case."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

if "--agy-merge" in sys.argv[1:]:
    actual = ROOT / "scripts/mcp-drift.py"
    raise SystemExit(subprocess.call([sys.executable, str(actual), *sys.argv[1:]]))

payload = {
    "backup_path": None,
    "config_path": "~/.gemini/config/mcp_config.json",
    "exit_code": 0,
    "foreign_entries_preserved": 1,
    "foreign_top_level_keys": ["userPrefs"],
    "harness": "antigravity",
    "health": "unknown (static config check only; live server not probed)",
    "operation": "check",
    "reason": "",
    "schema": 1,
    "servers": [
        {
            "endpoint": "stdio npx (2 arg(s), redacted)",
            "name": "playwright",
            "owned": True,
            "reason": "matches desired CPP registration",
            "state": "current",
            "transport": "stdio",
        },
        {
            "endpoint": "http http://(value withheld)",
            "name": "second-opinion",
            "owned": True,
            "reason": "matches desired CPP registration",
            "state": "current",
            "transport": "streamable-http",
        },
    ],
    "verdict": "current",
}
print(json.dumps(payload, sort_keys=True, indent=2))
print("AGY_MCP: current", file=sys.stderr)
