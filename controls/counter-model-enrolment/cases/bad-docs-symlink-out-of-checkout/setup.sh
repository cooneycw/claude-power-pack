#!/usr/bin/env bash
# Build the case tree. Runs INSIDE the copied temp dir, so nothing here touches
# the repository under test. docs is a symlink to a real directory OUTSIDE the
# checkout that has no receipts: before #2170 the gate followed it, found no
# receipts directory, and answered not-enrolled.
set -eu
git init -q -b master .
git config user.email c@c; git config user.name c
git config commit.gpgsign false
mkdir -p ../outside-docs
ln -s ../outside-docs docs
[ -L docs ] && [ -d docs ] && [ ! -e docs/measurements ]
git add -A
git commit -qm "docs is a symlink out of the checkout"
