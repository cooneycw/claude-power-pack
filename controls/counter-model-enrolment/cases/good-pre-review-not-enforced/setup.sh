#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
echo base > base.txt; git add -A; git commit -qm base
mkdir -p docs/measurements/counter-model
touch docs/measurements/counter-model/.keep
git add docs/measurements/counter-model/.keep
git commit -qm "enrol repo"

# --pre-review runs the deterministic finish gates BEFORE counter-model review
# (issue #2146), so absence of a counter-model receipt is NOT enforced here.
printf -- "--pre-review" > args.txt
