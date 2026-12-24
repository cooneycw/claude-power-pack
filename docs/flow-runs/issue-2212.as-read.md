<!-- flow-run n=1 id=482bcb332d3b4c85982d8c81f6e3aed7 -->
## Run 1 - issue #2212 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2212
- Read at:      2026-12-24T02:03:49Z
- updatedAt:    2026-12-23T12:30:19Z   (context only - moves on comments and labels)
- Body digest:  e97c55a6ec7b5ea452e08ba1ab770faa7a95fbc992000cab344d4f04cfe58ae9   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1650 of 1650 (cap 16384)

### Body as read
## Problem

`tests/test_cicd_environment_handoff.py` (around line 88 on main `545c074c`) calls `monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)` while the variable is **absent**. pytest's `delenv` on a missing key records nothing to restore. The test then runs `lib.cicd` in-process, which sets `UV_PROJECT_ENVIRONMENT=".target env $literal $(not-eval)"` in `os.environ`, and the value **outlives the test**. A later `uv run` in the same xdist worker creates a virtualenv at that relative path, a directory literally named `.target env $literal $(not-eval)`, in the checkout root.

Seen in the claude-complete wave on 2026-12-23. It is present right now in the #2195 worktree, and worker-03's #2197 gate caught it via `check-ignored-additions.sh`. It also explains an unexplained stray uv venv entry in this wave's residual ledger.

Consequences: a polluted checkout (a stray venv, flagged by the ignored-additions gate), and order-dependent tests, because any later test in that worker sees a leaked `UV_PROJECT_ENVIRONMENT`.

## Fix

Make the delete restorable: `monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "x")` then `monkeypatch.delenv(...)`, or snapshot and restore `os.environ` around `runpy.run_module`. Check the file's other in-process `lib.cicd` runs for the same pattern.

## Acceptance

- A test asserts `UV_PROJECT_ENVIRONMENT` is not in `os.environ` after the handoff test (for example via a following-test check, or a fixture asserting a clean environment). It is red on main.
- No `.target env*` directory appears after `pytest tests/test_cicd_environment_handoff.py` followed by any uv-running test in the same worker.


<!-- end of body -->
