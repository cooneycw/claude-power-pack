<!-- flow-run n=1 id=2acf5265c00d45cd967be54868ae7d11 -->
## Run 1 - issue #2148 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2148
- Read at:      2026-12-23T06:22:20Z
- updatedAt:    2026-12-19T14:07:48Z   (context only - moves on comments and labels)
- Body digest:  6c270e428d612b2b61221508b70ea98b409139e632216809a4830afda4b3b866   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1789 of 1789 (cap 16384)

### Body as read
## Summary
Discovered during counter-model review of #2109 (Codex Pass 5 & Pass 6).

When `scripts/flow-finish-gate.sh` runs against a consumer checkout whose root contains a conflicting `lib/cicd.py` or `lib/security.py`:
1. The outer `uv run --project "$CPP_DIR" python -m lib.cicd` invocation runs with `cwd=$CONSUMER`, where Python's default `sys.path[0]` includes `cwd`, allowing consumer `lib/cicd.py` to shadow CPP's `lib/cicd` unless safe-path (`-P`) and env scrubbing are applied while preserving target `UV_PYTHON` policy and updating `tests/test_cicd_launch_handoff.py`, `tests/test_runner_target_path.py`, and `tests/test_cpp_runner_runtime.py`.
2. Even with outer `-P`, the built-in finish plan in `lib/cicd/steps.py:855-860` spawns a child interpreter for `import lib.security` and `-m lib.security` from the consumer directory without safe-path mode, allowing a consumer `lib/security.py` to shadow or skip the CPP scanner.

## Acceptance Criteria
- [ ] Apply safe import-path handling (`-P`) and stripped CPP-launcher env in `scripts/flow-finish-gate.sh` while preserving target `UV_PYTHON` selection (`tests/test_cpp_runner_runtime.py::test_actual_finish_preserves_dual_native_runtime_policy`).
- [ ] Apply safe import-path handling to the security probe and command in `lib/cicd/steps.py` (both built-in and generated plans).
- [ ] Update `tests/test_cicd_launch_handoff.py` and `tests/test_runner_target_path.py` (and generated Codex skill copies + `codex-baseline.json`) to recognize the exact isolated launcher invocation while rejecting unauthorized flags/PATH changes.
- [ ] Add end-to-end negative controls exercising the full `finish` plan against a consumer containing conflicting `lib/cicd.py` and `lib/security.py` alongside a genuine blocking scanner finding.

<!-- end of body -->
