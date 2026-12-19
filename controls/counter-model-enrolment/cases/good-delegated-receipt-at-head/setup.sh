#!/usr/bin/env bash
# A DELEGATED review (issue #1383): Codex implemented, the supervising Claude
# session reviewed. Before #1383 no honest receipt of this shape could be
# written, so every /codex:auto run reached this gate with nothing to show and
# went red. The gate reads only branch/head/status, so this case proves the
# independent role selection changes nothing about enrolment - a delegated `ran` receipt
# satisfies it exactly as a default-direction one does. The receipt's own
# shape is pinned by tests/test_counter_model_review.py, which validates this
# exact body.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
echo base > base.txt; git add -A; git commit -qm base
mkdir -p docs/measurements/counter-model
python3 - "$(git rev-parse HEAD)" "$(git rev-parse 'HEAD^{tree}')" <<'PYEOF'
import hashlib, json, sys, pathlib
r = json.loads(pathlib.Path("modern-receipt-input.json").read_text())
r.update(head=sys.argv[1], branch="master")
r["reviewed_artifact"]["target_head"] = r["head"]
r["reviewed_artifact"]["base_sha"] = r["head"]
r["reviewed_artifact"]["merge_base"] = r["head"]
r["reviewed_artifact"]["patch_sha256"] = hashlib.sha256(b"").hexdigest()
for when in ("before", "after"):
    r["reviewed_artifact"]["tree_observation"][when]["head"] = r["head"]
    r["reviewed_artifact"]["tree_observation"][when]["tree"] = sys.argv[2]
pathlib.Path("docs/measurements/counter-model/receipt.json").write_text(json.dumps(r, indent=2))
PYEOF
