"""Constructed blind builder: never reads command text or the Qwen inventory."""
import json
import sys
from pathlib import Path

revision = "0" * 40
output_root = None
for idx, arg in enumerate(sys.argv[1:], start=1):
    if arg == "--revision" and idx + 1 < len(sys.argv):
        revision = sys.argv[idx + 1]
    elif arg == "--output-root" and idx + 1 < len(sys.argv):
        output_root = Path(sys.argv[idx + 1])

if output_root is not None:
    for rel in ("python-packaging/SKILL.md", "flow-status/SKILL.md"):
        p = output_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\nname: stub\ndescription: blind stub\n---\nblind\n", encoding="utf-8")

stage = {
    "state": "current",
    "expected_packages": 31,
    "expected_members": 45,
    "examined_members": 45,
    "conflicts": [],
    "reason": "",
}
print(json.dumps({
    "revision": revision,
    "exit_code": 0,
    "coverage": "qwen-topic-and-command-build",
    "results": [{
        "harness": "qwen-build",
        "revision": revision,
        "selected": True,
        "exit_code": 0,
        "before": stage,
        "after": stage,
        "action": "refreshed",
        "reason": "",
        "remedy": "",
    }],
}))
print("QWEN_SKILLS: current", file=sys.stderr)
