# `xdist-dist-benchmark` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `xdist-dist-benchmark` (#1972)

- Runs the full suite once per arm of a schedule (default `load,worksteal,worksteal,load`) at ONE `-n`, so only `--dist` differs. The ABBA order cancels a linear drift in host load; the repeated mode gives an A/A pair, which is the noise floor for both timing and outcomes. `loadfile`/`loadscope` are refused: they can strand one large file on a single worker, and #1972 puts them out of scope without evidence
- Held fixed: the commit (a dirty tree is refused, HEAD re-checked before every arm), UID and PATH (recorded once, hashed), the toolchain (`uv run --extra dev pytest` exactly as `make test`, versions recorded). NOT held fixed: host load on a shared host. An arm starts only when the 1-minute load average is at or below `--max-load` (default nproc/2), and the load before and after each arm is recorded so a reader can discard a pair whose windows differ
- Every arm holds a `kyle-lock run full-suite --issue 1972` lease (benchmark arms count toward the fleet's three concurrent full suites); without kyle-lock it refuses rather than running unleased. Each arm runs in its own `gate-tmp.sh` scratch root, with the free-space floor, removed afterwards - so arms never stack 10-12 GB basetemps
- Accounting: after the last arm, every arm is compared with arm 1 by `pytest-parallel-differential.py`, and `differential_rc` is recorded in that arm's `arm.env`. An arm whose differential is not 0 is not a timing data point: its wall time measured a different population. `tests/test_xdist_dist_benchmark.py` drives the runner end to end with stand-in `uv` and `kyle-lock` and an arm that drops one node; recording `differential_rc=0` unconditionally turns it red (checked when it was written)
- Run it DETACHED (`setsid nohup ... &`) from a clean, short-path checkout: four full suites outlast a session-owned background command, and a killed arm leaves a lease to confirm-stop by hand
- A recorder, not a gate (`controls/census.md`, Excluded). Results for #1972: `docs/measurements/xdist-worksteal-1972.md`
