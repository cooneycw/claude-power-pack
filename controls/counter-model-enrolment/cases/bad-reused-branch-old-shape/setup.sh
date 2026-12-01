#!/usr/bin/env bash
# Constructed policy carrier. No live reviewer or network assertion.
set -eu
git init -q -b master .
git config user.name Fixture
git config user.email fixture@example.invalid
git config commit.gpgsign false
printf 'base\n' > base.txt
git add -A
git commit -qm base
reviewed=$(git rev-parse HEAD)
python3 - "$reviewed" <<'PYCASE'
import json, pathlib, sys
r=json.loads(pathlib.Path("receipt-input.json").read_text())
r.update(head=sys.argv[1],branch="master")
a=r.get("reviewed_artifact")
if isinstance(a,dict):
 a["target_head"]=r["head"]
 if "tree_observation" in a:
  for when in ("before","after"):a["tree_observation"][when]["head"]=r["head"]
path=pathlib.Path("docs/measurements/counter-model/receipt.json")
path.parent.mkdir(parents=True)
path.write_text(json.dumps(r,indent=2)+"\n")
assert r["status"]=="ran" and r["scope"]=="full" and r["network"]=="unverified"
PYCASE
git add -A
git commit -qm 'record branch review'
git switch -q --detach HEAD
git branch -D master >/dev/null
git switch -qc master
printf "new branch work\n" > later.txt
git add later.txt
git commit -qm "reuse branch name"
python3 - <<'PYCASE'
import json,pathlib
r=json.loads(pathlib.Path("docs/measurements/counter-model/receipt.json").read_text())
assert "tree_observation" not in r.get("reviewed_artifact",{})
PYCASE
