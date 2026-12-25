<!-- flow-run n=1 id=2e8509b3f8da4a019668e5d97087d75f -->
## Run 1 - issue #2245 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2245
- Read at:      2026-12-24T23:14:34Z
- updatedAt:    2026-12-24T23:13:25Z   (context only - moves on comments and labels)
- Body digest:  dfbe89b0e50a7cf5b8fa31925dea1628ba2309aac80bc757c8a0e9978f9ca148   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2979 of 2979 (cap 16384)

### Body as read
## Problem

Three flow helpers start Python from the **caller's working directory** and then import CPP's CI code. A repository being worked on can supply its own `lib/` package and have it answer in place of CPP's.

- `scripts/flow-ci-status.sh:251-266` imports `lib.cicd.flow.status_entry`
- `scripts/flow-pr-watch.sh:214-229` imports `lib.cicd.flow.watch_entry`
- `scripts/gh-pr-merge.sh:1359-1374` imports `lib.cicd.flow.host_preflight_main`

Each runs `python3 - ... <<'PYCODE'` and then, for the checkout's environment, `<venv python> -c <code>`. Both forms keep the working directory on `sys.path`. Each does `sys.path.insert(0, <cpp root>)` first, but CPP's `lib` has no `lib/__init__.py` (it is a namespace package), so a working directory that has `lib/__init__.py` (a regular package) wins the import even though the CPP root is earlier on the path.

## Reproduced (flow-ci-status.sh)

In a scratch directory containing `lib/__init__.py`, `lib/cicd/__init__.py` and `lib/cicd/flow.py` defining `status_entry`, running `flow-ci-status.sh <sha> --path .` from that directory executed the stand-in and exited 0. The other two helpers carry the same code and were read from source, not run.

## Why it matters

A repository under `/flow:merge`, `/flow:auto` or a wave merge can answer "CI success" for itself, and the same shape feeds the merge helper's host preflight. It is the same class as #2148, #2208 and #2223 (CPP's Python started where a consumer's `lib/` can shadow it), in three scripts that the command-document scans do not read.

Found by the #2223 census of `scripts/` (2026-12-24), outside that issue's lane.

## Acceptance

- [ ] A reproduction test per helper, red on main: a consumer directory with a regular `lib` package (and `lib/cicd/flow.py`) cannot supply `status_entry`, `watch_entry` or `host_preflight_main`.
- [ ] Both interpreter hops in each helper are isolated from the working directory and from caller `PYTHONPATH`/`PYTHONSTARTUP`-class variables (for example `-I` plus the CPP root put on the path explicitly, or `-P` with a pinned path; state which and why, and what happens on an interpreter without `-P`).
- [ ] A positive test per helper: the real CPP entry still runs from a consumer directory, with the same output and exit codes as today.
- [ ] `.pth` and `sitecustomize` planted in the consumer directory do not run.
- [ ] The Codex skill bundles that carry these helpers are regenerated; `make codex-skills-check` passes.
- [ ] A scan or test that fails when a script under `scripts/` starts Python by `-`, `-c` or `-m` from the caller's working directory and then imports `lib.` without isolation, so the class cannot return unseen. State what the scan does not cover.
- [ ] `gh-pr-merge.sh`'s existing tests pass unchanged.

## Notes

- Security class: Codex review required, plus a native Claude second review.
- `scripts/ci-provider-advisory.sh:73,75` was checked and is safe as written (it changes to the CPP root first).


<!-- end of body -->
