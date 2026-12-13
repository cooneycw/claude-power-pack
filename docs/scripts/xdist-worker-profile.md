# `xdist_worker_profile` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `xdist_worker_profile` (#1972)

- A pytest plugin and its analyzer in one file. The underscore name is required: pytest's `-p` imports a plugin by module name, and a hyphenated file cannot be imported. Load it with `PYTHONPATH=<dir holding it> pytest -n N -p xdist_worker_profile --xdist-profile=<out.jsonl>`; analyze with `python3 scripts/xdist_worker_profile.py analyze <out.jsonl> [--json]`
- The recorder runs on the CONTROLLER only (xdist forwards `-p` to workers, which write nothing) and writes one JSON line per test phase from `pytest_runtest_logreport`: node, phase, worker (`gwN`, or `main` without xdist), the report's own `start`/`stop` stamps and outcome, bracketed by `session_start` (carrying `dist` and `numprocesses`) and `session_end`. Worker stamps share a clock with the controller only on one host, which is the only place it is used
- The analyzer splits each worker's time into startup (session start to its first phase: spawn and collection), busy (summed phase durations), gaps (idle between its first and last phase) and drain (its last phase to session end: nothing left to do while the run continued). The run-level DRAIN WINDOW is first worker finished to last worker finished - the share of the tail a work-stealing scheduler could plausibly recover. A small drain window with a long tail says the tail is the tests themselves
- Exit 2 (`XDIST_PROFILE: unknown`) on a missing or unparseable file, a profile with no `session_end` (the run did not finish), or zero phases. Never zero idle: a broken recorder's zeros look exactly like a balanced run's. `tests/test_xdist_worker_profile.py` drives a deliberately unbalanced real `-n 2` run and requires its idle time to appear; dropping every phase, or zeroing the drain window, turns that test red (checked when it was written)
- A recorder, not a gate (`controls/census.md`, Excluded)
