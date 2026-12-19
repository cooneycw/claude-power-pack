#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
mkdir -p docs/measurements/counter-model scripts
touch docs/measurements/counter-model/.keep
cat > scripts/check-negative-controls.py <<'PYEOF'
#!/usr/bin/env python3
import sys
print("DEMO_CONTROL: FAIL", file=sys.stderr)
raise SystemExit(1)
PYEOF
git add -A
git commit -qm "base"

cat > scripts/demo-gate.sh <<'SHEOF'
#!/usr/bin/env bash
#: NEGATIVE-CONTROL: controls/failing-demo
echo ok
SHEOF
git add scripts/demo-gate.sh
git commit -qm "touch guarded gate"

# --pre-review skips receipt enrolment, but MUST still fail closed when an
# affected #: NEGATIVE-CONTROL: fails under scripts/check-negative-controls.py.
printf -- "--pre-review" > args.txt
