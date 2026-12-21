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
reviewed_tree=$(git rev-parse 'HEAD^{tree}')
python3 - "$reviewed" "$reviewed_tree" <<'PYCASE'
import hashlib, json, pathlib, sys
r=json.loads(pathlib.Path("receipt-input.json").read_text())
r.update(head=sys.argv[1],branch="master")
a=r.get("reviewed_artifact")
if isinstance(a,dict):
 a["target_head"]=r["head"]
 a["base_sha"]=r["head"]
 a["merge_base"]=r["head"]
 a["patch_sha256"]=hashlib.sha256(b"").hexdigest()
 if "tree_observation" in a:
  for when in ("before","after"):
   a["tree_observation"][when]["head"]=r["head"]
   a["tree_observation"][when]["tree"]=sys.argv[2]
path=pathlib.Path("docs/measurements/counter-model/receipt.json")
path.parent.mkdir(parents=True)
path.write_text(json.dumps(r,indent=2)+"\n")
assert r["status"]=="ran" and r["scope"]=="full" and r["network"]=="unverified"
PYCASE
git add -A
git commit -qm 'record branch review'
git checkout -q --detach HEAD
