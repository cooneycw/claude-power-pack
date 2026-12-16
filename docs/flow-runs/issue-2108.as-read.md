<!-- flow-run n=1 id=e5554bce264e4a708b2b5fa0e4d1ff32 -->
## Run 1 - issue #2108 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2108
- Read at:      2026-12-15T22:48:25Z
- updatedAt:    2026-12-15T09:19:02Z   (context only - moves on comments and labels)
- Body digest:  0151220bbf785da415a4b13c8fa6b5c49912829055596cdcfd71c6c7f9ff41e8   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2145 of 2145 (cap 16384)

### Body as read
## What fails

On main push CI pipeline 4323 (at `fec049c4`, after #2095), two tests failed. The next merge was green.

1. **`tests/test_qwen_skill_sync.py::test_readonly_verify_never_writes_scratch_into_protected_tmpdir[direct-tmpdir]`**: a real behavioural assertion, `assert 4 == 0`. The `cpp-host-update` subprocess (`--refresh ... --home ...`) exited 4 with:
   ```
   HOST_UPDATE: unknown (PARTIAL; 1 selected components; backend=mixed)
   ```
   Its stdout JSON mentions an "AGY cpp-update invocation". The test took 57 s in that run.
2. **`tests/test_install_drift.py::test_agy_option_b_tmpdir_inside_managed_package_causes_no_false_drift`**: `Timeout (>120.0s)` from pytest-timeout, blocked in `subprocess.communicate`.

The run took 39 minutes, the slowest of the recent mains. Pipeline 4314 (after #2094) also timed out at 120 s in `tests/test_antigravity_global_rules.py::test_cpp_host_update_end_to_end_verifies_and_refreshes_antigravity_global_rules`, the same host-update path.

## Why it matters

Failure 1 is not a timing assertion. `cpp-host-update` returned **PARTIAL/unknown** for a single selected component in a mixed backend. Either:
- the host update genuinely can't complete under some condition, for example a lock or deferral contended under load, which then exits UNKNOWN; or
- the test's own setup is racy.

Either way it is in the host-update path that v16.0.0 ships, so it should be understood before the release is pinned downstream.

## Ask

- **Find out what made that component PARTIAL in 4323.** Re-run the test under load or contention, and capture the full stdout JSON (which component, and what reason).
- **If it's a product defect,** fix it with a red case.
- **If it's test-side,** make the setup deterministic, and record why PARTIAL was the correct output for that input.
- **For the 120 s timeouts** on the host-update end-to-end tests (4314, 4323): either measure the runtime under CI load and give the timeout a measured bound, or reduce the work per test. The same treatment as Kyle #3104.

Found during a process audit of the CPP merges on 2026-12-13 and 2026-12-14. The sibling issue is #2107.


<!-- end of body -->
