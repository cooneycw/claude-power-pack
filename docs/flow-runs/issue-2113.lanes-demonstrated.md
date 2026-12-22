# Lanes demonstrated - issue #2113

<!-- lanes-demonstrated run=61f6f9382aa6438ba4e09977281a3bf4 plan=5e9e6ad313f63edde421e747f918704e669bc2dce1a779a4f70847ac64546842 -->

| Lane | Result | Test or observation |
|---|---|---|
| Harness | passed | `tests/test_host_update_links.py` (45 passed) exercised real `scripts/cpp-host-update.py` (`claude-links` refresh/verify), `scripts/flow-helpers-install.sh`, `scripts/install-drift.sh --json`, and `~/.claude/scripts/counter-model-receipt.py` on HEAD `e20c84e4`. |
| Toolchain version | passed | Host `python3` (3.11.18), `git`, and `bash` exercised across `tests/test_host_update_links.py`, `tests/test_host_update_command.py`, and `tests/test_install_drift.py` (193 passed, 2 shellcheck skips) plus `make lint` and `make typecheck` (673 files clean); CI pinned uv/Python runs in PR CI. |
| CI shape identity | passed | Non-root local verified via `ci-shape-check.py --tier local` (`CI_SHAPE_REVIEW: GOOD`, `depth-1` and `depth-1-tree-0` both GOOD on `e20c84e4`) and focused suites (`tests/test_host_update_links.py` 45/45); real uid 0 pinned image runs in PR CI. |
| Home and temporary paths | passed | `0o700` private `HOME` and direct non-symlink `TMPDIR` asserted and exported to all subprocesses via `_private_home_and_direct_tmpdir` in `tests/test_host_update_links.py` (45 passed); existing `test_pinned_snapshot_under_symlinked_tmpdir` passed. |
