#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test. docs/measurements is a regular FILE: the receipts
# directory cannot exist beneath it, and before #2170 the gate read that as
# not-enrolled - which switches the review requirement off.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
mkdir -p docs
printf 'not a directory\n' > docs/measurements
[ -f docs/measurements ] && [ ! -d docs/measurements ]
git add -A
git commit -qm "receipts path component is a regular file"
