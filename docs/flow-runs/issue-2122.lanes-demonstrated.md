# Lanes demonstrated - issue #2122

<!-- lanes-demonstrated run=eb8400d0a34e4b47b60e4bc48c8b535a plan=7e673d73e4de92f53626c86ece57652dc15497caeba27d88f06c1a797434c44f -->

| Lane | Result | Test or observation |
|---|---|---|
| Toolchain version | passed | Host `python3` (3.11.18) and Linux `/proc` exercised via sequential `uv run --extra dev pytest -q tests/test_copilot.py` (168 passed in 46.93s on HEAD `bef23e61`), `ruff` clean, and `mypy` clean (0 notes); CI pinned uv and Python runs in PR CI. |
| CI shape identity | passed | Non-root local verified via `ci-shape-check.py --tier local` (`CI_SHAPE_REVIEW: GOOD`, `depth-1` and `depth-1-tree-0` both GOOD on `bef23e61`), exclusive solo `flow-finish-gate.sh --pre-review` on `cf320374` (17,335 passed, 0 failed, 38 skipped), and sequential `tests/test_copilot.py` on `bef23e61` (168 passed); real uid 0 pinned image runs in PR CI. |
