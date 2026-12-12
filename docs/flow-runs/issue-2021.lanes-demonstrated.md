<!-- lanes-demonstrated run=cd58b94f39084744b88f68e917aba23c plan=56e66cc7bc66c48e7ce6834c6bd261f054f79471ac6c743e9da88d543bb1b43b -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | main checkout: `tests/test_flow_helpers_install.py::test_checkout_install_with_tracked_modes_checks_ok` (checkout-shaped source, symlink install, `--check` ok; red at 0644). Throwaway clone reproduction before the fix: `STALE gh-pr-merge-coordination.py (not executable)`. Linked worktree not run: the installer target is the same either way. |
| Coordination | passed | with kyle: `tests/test_flow_helpers_install.py::test_installed_merger_runs_the_coordinated_lifecycle[True]` (installed merger, admission on, fake kyle-lock: acquire, begin-merge, merge, record-merge, ci, release in order) and `[False]` (coordinator removed: exit 75, no merge call). Finish gate ok, 15302 passed. |
