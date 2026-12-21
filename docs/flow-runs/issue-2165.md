# Flow run record - issue #2165

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=97148980d9094992a3a062e785811af2 -->
## Run 1

- Run-id:            97148980d9094992a3a062e785811af2
- Run-start:         f962c04f04c960a2e69ef44ad8487bc4cc35c1f2
- Issue:             #2165
- Base SHA:          f962c04f04c960a2e69ef44ad8487bc4cc35c1f2
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave claude-finish, GATE: GO-WITH-CONDITIONS #2165, outbox rev 4)
- Recorded at:       2026-12-21T13:11:30Z

Tier: 2

### Section A - intent (ELI5)

Our test suite includes a helper called `Case.git` (a wrapper that runs `git` commands inside a temporary scratch copy of the repository) which currently cancels any `git` command that takes longer than 10 seconds. That 10-second cap was meant to catch a genuinely frozen `git` process, not to fail healthy work. However, `test_real_producers_gc_policy` copies the entire repository into that scratch folder and runs `git add .` followed by `git commit` with forced synchronous garbage collection (Git's internal object-packing step running in the foreground). Under CI load, a healthy `git add` or `git commit` on the full repository legitimately exceeds 10 seconds, turning the v16.1.0 main pipeline red on a tree that had just passed as a pull request. This fix replaces the arbitrary 10-second limit with a named, measurement-backed time limit (`FIXTURE_GIT_TIMEOUT_SECONDS = 60`) while keeping committed regression tests proving both that commits slower than 10 seconds succeed and that a genuinely hung `git` child still times out and is reaped.

### Section B evidence

Still needed. Inspected since 2026-12-20T15:26:47Z:
- commits (global): `f962c04f` (#2171), `22d1a143` (#2169), `df8e075c` (#2168)
- commits touching `tests/test_pi_skill_install.py` or `tests/test_disposable_git.py`: none
- merged PRs since 2026-12-20: #2171, #2169, #2168, #2164, #2162 (none touch `Case.git` or #2165)
- duplicate/superseding issues: #2165 (open); #2123 (open, unrelated `host_update` `GIT_DIR` inheritance); #1977 (closed, runner host pinning); #1957 (open, Nit Store)
- sibling worktrees with unpushed commits touching target paths: none
- tree verification at `f962c04f`: `tests/test_pi_skill_install.py:91` still hardcodes `timeout=10` in `Case.git`, while `lib/disposable_git.py:40` and `scripts/mutation-probe.py:273` use `timeout=60`.
- local measurement at base `f962c04f` (2026-12-21, 8-CPU host, full `git archive HEAD` tree into disposable repo matching `test_real_producers_gc_policy[forced-joined-pi-case]`):
  - idle default (`gc.auto=0`): `add .` 1.63 s, `commit` 0.43 s, `rev-parse` <0.01 s (total 2.06 s)
  - idle forced-GC (`gc.auto=1`, `gc.autoDetach=false`, shard-17 padding): `add .` 1.51 s, `commit` 2.35 s, `rev-parse` <0.01 s (total 3.85 s)
  - loaded 16x parallel forced-GC (2x CPU oversubscription, matching #2108 methodology): `add .` p50 5.69 s / p95 7.46 s / max 7.49 s (0/16 > 10 s); forced-GC `commit` p50 9.36 s / p95 10.38 s / max 10.72 s (2/16 > 10 s, directly reproducing CI pipeline 4386); `rev-parse` max 0.06 s; combined `case.commit()` max 17.13 s.

### Section C - the approved plan

1. `tests/test_pi_skill_install.py` - Replace hardcoded `timeout=10` in `Case.git` (line 91) with module-level named constant `FIXTURE_GIT_TIMEOUT_SECONDS = 60` (read dynamically inside `Case.git`, with a comment recording the 2026-12-21 base `f962c04f` measurement, CI pipelines 4384/4386, alignment with `lib/disposable_git.py:40` and `scripts/mutation-probe.py:273`, and headroom below `pyproject.toml`'s 120 s per-test timeout). `Case.git` is the only 10 s fixture git helper in this file.
2. `tests/test_disposable_git.py` - Add three committed regression tests under the existing module-level `shutil.which("git") is None` skip guard (incorporating all `GATE: GO-WITH-CONDITIONS #2165` conditions):
   - `test_case_git_survives_commit_slower_than_ten_seconds`: prepends a Python `git` shim on `PATH` that delays `commit` by 11 s (> former 10 s bound), records monotonic elapsed time to a marker file, and `os.execv`s real `git`; asserts negative-fixture preconditions (`shutil.which("git") == str(shim)` and marker absent before exercising `Case.git`), runs `case.commit()`, and asserts marker exists with `delayed > 10` and `case.revision` is a 40-hex commit SHA (red on `f962c04f`, green after fix).
   - `test_case_git_keeps_finite_measured_hang_guard`: wraps `test_pi_skill_install.subprocess.run` after `Case` construction to record the exact `timeout` passed by `Case.git("rev-parse", "HEAD")` and asserts it is a finite `int | float` in `[5 * 10.72, 60]` (strictly below pytest's 120 s per-test timeout).
   - `test_case_git_times_out_on_hung_git_child`: prepends a Python `git` shim on `PATH` that writes its own PID to a started-marker file and sleeps directly in Python (`time.sleep(30)`) with no spawned sub-child; asserts preconditions (`shutil.which("git") == str(shim)` and marker absent before call), monkeypatches `test_pi_skill_install.FIXTURE_GIT_TIMEOUT_SECONDS` to `0.5`, asserts `case.git("status")` raises `subprocess.TimeoutExpired` with `timeout == 0.5`, elapsed `< 5 s`, started marker exists, and the shim PID is reaped (`os.kill(pid, 0)` raises `ProcessLookupError`).

Scope: 2 test files (`tests/test_pi_skill_install.py`, `tests/test_disposable_git.py`, ~95 lines added/modified).

Risks:
- Test runtime: `tests/test_disposable_git.py` is also in `lib/ci_shape_check.py` (line 53), so the 11 s slow-commit shim runs there too (parallelized under xdist, matching #2108's 11 s test in `tests/test_host_update_source_git_bound.py`).
- A genuinely hung `Case.git` call in an unpatched test now waits 60 s instead of 10 s before raising `TimeoutExpired` (still strictly below `pyproject.toml`'s 120 s per-test timeout so `Case.git` surfaces its own `TimeoutExpired` before pytest kills the test).
- Plan challenge (#859): No material concern found. Sizing to 60 s matches `lib/disposable_git.py:40` and `scripts/mutation-probe.py:273` (`timeout=60`, which passed pipeline 4386 for `mutation-sandbox` at 42.06 s) while leaving 60 s of headroom under pytest's 120 s per-test cap.

### Lanes for this change

LANE_FILE_AGE: fresh - last reviewed 37 days ago (threshold 60)

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (this #2165 worktree via pytest and `test_revision_bound_adapter_in_linked_and_shallow_source_layouts[linked]`); main checkout not run directly |
| Harness | not applicable | test-only change in `tests/`; neither Claude install nor Codex skill mirror packages these test files |
| Driver | not applicable | no `/flow:auto` or delegated-driver command surface changes |
| Coordination | not applicable | no Kyle or coordination authority behavior changes |
| CI provider | not applicable | no CI-provider helper output changes; tests run locally and on CPP Woodpecker CI |
| Project state | not applicable | no project adoption file or record is read or created |
| Toolchain version | will test | the host or container's installed versions (host uv/Python via `uv run --extra dev pytest` and `make verify`); CI's pinned uv and Python exercised by Woodpecker on the PR |
| Clone shape | not applicable | fixture initializes an owned disposable repo from `git archive HEAD`; shallow layout test in `test_pi_skill_install.py` runs unchanged |
| Run location | not applicable | both test modules resolve `ROOT` from `Path(__file__).resolve().parents[1]`, independent of cwd |
| Gate target | not applicable | CPP test-suite only; no consumer toolchain gate target changes |
| Wave role state | not applicable | wave registry and role state are untouched |
| CI shape identity | not covered | local `make verify` runs as non-root local; real uid 0 pinned image (`make ci-shape-check`) is not run locally and is covered on Woodpecker's uid 0 CI image |
| Source permissions | not applicable | timeout constant does not alter file permission handling |
| Home and temporary paths | not applicable | `Case.git` uses `isolated_git_environment()` inside `self.source` and does not alter HOME/TMPDIR resolution |
| Tool discovery | will test | host PATH (real `git` plus prepended `PATH` shims in the slow-git and hung-git regression tests); minimal runtime PATH with staged Git and Make not run locally |
| CI environment | not applicable | `Case.git` does not branch on `CI=true` vs `CI` unset |
| Reader: `tests/test_disposable_git.py`, `tests/test_pi_host_fixture.py`, `tests/test_pi_skill_install.py` (`Case.git` callers; found via `git grep -n "test_pi_skill_install"`) | tested against real output | `tests/test_disposable_git.py`, `tests/test_pi_host_fixture.py`, and `tests/test_pi_skill_install.py` call the real `Case.git` with unchanged signature and return type |
| Reader: `tests/conftest.py::pytest_terminal_summary` (skip reason classifier) | reader unchanged | module-level `pytestmark` skip reasons are unchanged and no new skip reason is introduced |
