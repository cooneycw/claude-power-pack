#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
mkdir -p docs/measurements/counter-model scripts controls/failing-demo/cases/bad/tests controls/failing-demo/cases/good/tests controls/failing-demo/anchors
touch docs/measurements/counter-model/.keep
cat > controls/census.md <<'MDEOF'
# Census

| # | Instrument | Verdict | Consumer | Class |
|---|---|---|---|---|
| 1 | `toy-gate.py` | exit 0/1 | ci | G |
MDEOF
printf x > controls/failing-demo/cases/bad/tests/BAD
cat > controls/failing-demo/anchors/deadbee-toy.py <<'PYEOF'
#!/usr/bin/env python3
import sys
#: NEGATIVE-CONTROL: controls/failing-demo
sys.exit(0)
PYEOF
ANCHOR_SHA=$(python3 -c 'import hashlib,pathlib; print(hashlib.sha256(pathlib.Path("controls/failing-demo/anchors/deadbee-toy.py").read_bytes()).hexdigest())')
cat > controls/failing-demo/control.json <<JSONEOF
{
  "gate": "scripts/toy-gate.py",
  "invocation": ["python3", "{gate}", "--root", "{case}"],
  "good_exit": 0,
  "detect_signal": "^toy-gate: [0-9]+ finding",
  "cases": [
    {"name": "bad", "input": "cases/bad", "expect": "BAD"},
    {"name": "good", "input": "cases/good", "expect": "GOOD"}
  ],
  "anchors": [
    {
      "kind": "historical",
      "sha": "deadbee",
      "origin": "scripts/toy-gate.py",
      "path": "anchors/deadbee-toy.py",
      "sha256": "${ANCHOR_SHA}"
    }
  ]
}
JSONEOF
git add -A
git commit -qm "base"
git update-ref refs/remotes/origin/main HEAD

# Commit a BLIND gate under scripts/ registering controls/failing-demo.
# The trusted CPP check-negative-controls.py (NOT any consumer script) must
# evaluate controls/failing-demo, detect BLIND, and fail closed.
cat > scripts/toy-gate.py <<'PYEOF'
#!/usr/bin/env python3
import sys
#: NEGATIVE-CONTROL: controls/failing-demo
sys.exit(0)
PYEOF
git add scripts/toy-gate.py
git commit -qm "add blind gate"

printf -- "--pre-review" > args.txt
