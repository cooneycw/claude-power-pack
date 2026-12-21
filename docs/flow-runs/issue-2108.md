# Flow run record - issue #2108

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=e5554bce264e4a708b2b5fa0e4d1ff32 -->
## Run 1

- Run-id:            e5554bce264e4a708b2b5fa0e4d1ff32
- Run-start:         2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Issue:             #2108
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          kyle-cli-helper_v4 (orchestrator, owner-directed assignment K1382)
- Recorded at:       2026-12-15T22:54:28Z

Tier: 2

### Section A - intent (ELI5)

`cpp-host-update` copies a private snapshot of the CPP source before it installs anything. Copying uses `git checkout`, and every source git call is limited to 10 seconds. On a busy machine that checkout takes about 10 seconds by itself, so about half the time the tool gives up and reports "unknown" (exit 4), even though nothing is wrong. Fix: give source git calls a limit sized from measurement. Separately, make the slow end-to-end tests cheaper or bound them from measurement, and make the failing test print what the tool said.

### Section B evidence

Still needed. Inspected: `git log --since=2026-12-15T09:19:02Z origin/main` over lib/host_update and the three named test files: none. PRs mentioning #2108: none. Root cause captured at 2079b9eb on a 16-CPU runner (48 seed `refresh --select qwen` runs, 32 parallel plus 16 CPU spinners): 34 of 48 exited 4. All 34 reasons were `source/driver unavailable (TimeoutExpired): ... checkout --detach ... timed out after 10 seconds`. With the bound lifted, under the same load, 48 of 48 passed. Per-op durations: checkout p50 9.70 s, p95 11.43 s, max 12.22 s. Every other source git op was under 3.0 s (status max 3.00, ls-tree max 0.24, cat-file max 0.09, clone max 0.30). The "PARTIAL" and "AGY cpp-update invocation" strings in the CI message are static report text, not the cause.

### Section C - the approved plan

1. `lib/host_update/driver.py` - replace the hardcoded `timeout=10` in `_source_git` with a named `SOURCE_GIT_TIMEOUT_SECONDS = 120` (approver set 120, not 300). A comment cites the measurement: the worst checkout was 12.2 s at 2x oversubscription, so 120 s is about 10x the max and far above p95; the comment carries p50/p95/max, 48/48 at 2x load, the date and base sha. It stays a hang guard, not a no-limit.
2. `tests/test_host_update_source_git_bound.py` - new file, red-first regression. A PATH `git` shim sleeps 11 s before `checkout`, then execs the real git. `pinned_source` over a tiny fixture repo must yield a checked-out snapshot. It fails on 2079b9eb with TimeoutExpired. A precondition asserts the shim really delayed the checkout (elapsed >= 11 s), so the case is not blind. Guarded by `shutil.which("git")` and bash.
3. `tests/test_qwen_skill_sync.py` - the two seed `subprocess.run(...).returncode == 0` asserts (lines 332-341) keep the result and print its stdout/stderr on failure, so a future exit 4 names its reason in CI.
4. `tests/test_install_drift.py` - `test_agy_option_b_tmpdir_inside_managed_package_causes_no_false_drift` runs 24 install-drift invocations in one test: about 84 s idle and over 120 s at -n 12. Parametrize it over the permission mode (0755 / 0555), giving two tests of about 42 s each with the same cases. Size any residual per-test timeout from a measurement under load.
5. `tests/test_antigravity_global_rules.py` - measure `test_cpp_host_update_end_to_end_verifies_and_refreshes_antigravity_global_rules` under load after item 1. If its p-max under load is still above about 60 s, add a measured `@pytest.mark.timeout`; otherwise leave it.

Scope: small, 5 files (one new).

Lanes: none - host-update source-git bound plus tests; the shipped helper changes only its source git timeout value

Risks:
- A longer bound means a genuinely hung git now takes up to 120 s to report unknown, not 10 s. That is acceptable because the bound exists only to avoid an indefinite hang.
- `pi_adapter.source_git` has the same hardcoded `timeout=10`, but only for metadata reads (measured max 0.24 s). It is left as is and recorded in the nit store, not widened here.
- Splitting the agy_option_b test repeats its setup per parameter, so the total suite time rises slightly.

Red cases:
- (R1) the slow-checkout shim test fails on 2079b9eb with TimeoutExpired and passes after item 1;
- (R2) its precondition fails if the shim does not delay (shim sleep set to 0), proving the case can tell.
