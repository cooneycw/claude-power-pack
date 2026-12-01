"""Derive approved input attribution from Make output; historical pins stay fixed."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser()
parser.add_argument("--source-commit", required=True)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--write", action="store_true")
parser.add_argument("--reason", default=(
    "Approved #2013/#2015 review capture, branch admission and honest limitation inputs; "
    "checksum rows derive from the same Make build."
))
args = parser.parse_args()
assert args.reason.strip(), "attribution requires a nonempty reason"
head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
assert args.source_commit == head, "attribute the exact checked-out source commit"
args.output.parent.mkdir(parents=True, exist_ok=True)
run = subprocess.run(["make", "codex-skills"], cwd=ROOT, capture_output=True, text=True)
args.output.with_suffix(".build.log").write_text(run.stdout + run.stderr)
assert run.returncode == 0, "Make generation failed; no attribution may be written"
path = ROOT / "controls/antigravity-skill-build/codex-baseline.json"
data = json.loads(path.read_text())
immutable = {key: value for key, value in data.items() if key != "attributed_input_delta"}
assert len(data["members"]) == 404 and data["commit"] == "40d25173c8c09987fac851cffa565efdc0f11c72"
actual = {
    str(file.relative_to(ROOT / "codex/skills")): [hashlib.sha256(file.read_bytes()).hexdigest(),
                                               file.stat().st_mode & 0o777]
    for file in (ROOT / "codex/skills").rglob("*") if file.is_file() and file.name != "README.md"
}
assert actual and all(value[1] in (0o644, 0o755) for value in actual.values()), "noncanonical build modes"
delta = {key: actual.get(key) for key in actual.keys() | data["members"].keys()
         if actual.get(key) != data["members"].get(key)}
previous = data["attributed_input_delta"]
updated = {}
changes = []
for name, value in sorted(delta.items()):
    if name in previous and previous[name]["candidate"] == value:
        updated[name] = previous[name]
        continue
    row = {"baseline": data["members"].get(name), "candidate": value,
           "source_commit": head,
           "reason": args.reason.strip()}
    updated[name] = row
    changes.append({"path": name, "previous_candidate": previous.get(name, {}).get("candidate"), "derived": row})
removed = sorted(previous.keys() - updated.keys())
assert not removed, "an existing attribution disappeared; inspect instead of silently pruning it"
data["attributed_input_delta"] = updated
assert {key: value for key, value in data.items() if key != "attributed_input_delta"} == immutable
proof = {"command": ["make", "codex-skills"], "source_commit": head,
         "attribution_reason": args.reason.strip(),
         "historical_members": len(data["members"]),
         "immutable_sha256": hashlib.sha256(json.dumps(immutable, sort_keys=True).encode()).hexdigest(),
         "changes": changes, "write": args.write}
args.output.write_text(json.dumps(proof, indent=2) + "\n")
if args.write:
    path.write_text(json.dumps(data, indent=2) + "\n")
print(f"Derived {len(changes)} changed attribution row(s) from Make output; write={args.write}; "
      f"raw proof: {args.output}")
