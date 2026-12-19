#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
mkdir -p docs/measurements
ln -s /nonexistent-counter-model-receipt-dir docs/measurements/counter-model
git add -A
git commit -qm "dangling receipt dir symlink"
