# Flow run record - issue #2122

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=eb8400d0a34e4b47b60e4bc48c8b535a -->
## Run 1

- Run-id:            eb8400d0a34e4b47b60e4bc48c8b535a
- Run-start:         52253f21b02e2b5814a15171bcc30907d9c4b6fe
- Issue:             #2122
- Base SHA:          52253f21b02e2b5814a15171bcc30907d9c4b6fe
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave claude-finish, outbox-agy-worker-03.md rev 23, GATE: GO-WITH-CONDITIONS #2122)
- Recorded at:       2026-12-22T01:41:00Z

### Section B evidence
- Commits since 2026-12-16T12:58:33Z touching `tests/test_copilot.py` or `lib/copilot.py`: only `eb3809ea` (#2137 / PR #2147, unrelated counter-model delta review test).
- Merged PRs inspected: #2182 (#2113), #2181 (#2176), #2180 (#2149), #2179 (#2173), #2178 (#2165), #2174 (#2167), #2172 (#2166), #2171 (#1877), #2169, #2168, #2164, #2162, #2152, #2147, #2143, #2142, #2141, #2135, #2134, #2132 (#2107) - none address `test_exec_kills_entire_process_group_independent_of_leader_liveness`.
- Duplicate/superseding issues: none (inspected #2122, #1605, #1311, #1955, #1937, #1964, #1709, #2040).
- Sibling worktrees: none touching `tests/test_copilot.py` or `lib/copilot.py` (inspected main, #1930, and #2161; all readable, 0 matches).

### Section C - the approved plan
1. `tests/test_copilot.py` - Add bounded process-exit polling helpers `_read_proc_stat(pid)` (parsing `/proc/<pid>/stat` anchored at `raw.rindex(")") + 2` for `(state, starttime)`), `_process_gone(pid, *, expected_starttime=None)` (calling `os.waitpid(pid, os.WNOHANG)` first for direct children, then reading `/proc/<pid>/stat` on Linux treating `FileNotFoundError`/`ProcessLookupError`, changed `starttime` on PID recycle, or state in `{"Z", "X", "x"}` as gone while failing closed on unexpected read errors such as `PermissionError` as unproven/alive, with `os.kill(pid, 0)` fallback only when `/proc` does not exist), and `_wait_process_gone(pid, *, timeout=5.0, interval=0.02, expected_starttime=None)`. Update `test_exec_kills_entire_process_group_independent_of_leader_liveness` to record `gc.pid` and its pre-exit `/proc/<pid>/stat` starttime (`fields[19]` after `rindex(")") + 2`) inside the fake `cli` while the grandchild is still alive, assert `_wait_process_gone(...)` succeeds within 5.0s, and clean up in `finally:` if a genuine survivor ever occurs. Add deterministic verification tests: (a) slow-reaper zombie red case where an intermediate parent spawns and `SIGKILL`s a `SIGTERM`-ignoring grandchild and holds off `wait()` until pytest closes its pipe, proving `/proc/<gc_pid>/stat` is `Z`, `os.waitpid` raises `ChildProcessError`, the old single-probe `os.kill(gc_pid, 0)` succeeds (failing the old assertion), and `_wait_process_gone` passes; (b) direct-child `waitpid` case proving an exited direct child is reaped via `os.waitpid(..., os.WNOHANG)`; (c) fast live non-zombie negative control (`timeout=0.15, interval=0.02`) proving an unkilled running grandchild still fails `_wait_process_gone` past the deadline, plus fail-closed `/proc` read-error and PID-recycle checks, with all spawned processes torn down in `finally:` blocks.

Scope: 1 file, ~130 lines (Tier 1)
Risks:
- Polling with a 5.0s deadline could mask a slow kill only if a process legitimately took seconds to exit after `SIGKILL`; an unkilled sleeper fails deterministically at deadline (verified by the live-grandchild negative control).
- Process fixtures in new tests must always tear down in `finally:` blocks so zero processes leak on failure.

### Lanes for this change

Readers searched via `grep -rn "test_exec_kills_entire_process_group" tests/ lib/ scripts/ controls/ docs/` (confirmed only `tests/test_copilot.py:1340`).

| Lane | Answer | Details |
|---|---|---|
| Checkout | not applicable | `tests/test_copilot.py` process-group termination checks operate on `tmp_path`, `waitpid`, and `/proc`, independent of main checkout vs linked worktree. |
| Harness | not applicable | Test-only change in `tests/test_copilot.py` (`NOT BUNDLED`); does not modify Claude or Codex harness installs or mirrors. |
| Driver | not applicable | Does not modify `/flow:auto` or delegated driver command orchestration. |
| Coordination | not applicable | No Kyle coordination branch in `tests/test_copilot.py`. |
| CI provider | not applicable | No CI-provider code branch; fixes a Linux `/proc` zombie-reaping timing race in pytest. |
| Project state | not applicable | Does not read or mutate per-repo adopted feature files. |
| Toolchain version | will test | the host or container's installed versions exercised by running `tests/test_copilot.py` under host Python 3.11.18 and Linux `/proc`; CI's pinned uv and Python runs in PR CI. |
| Clone shape | not applicable | Tests operate on temporary directories and subprocesses, independent of git clone depth. |
| Run location | not applicable | `tests/test_copilot.py` resolves temporary paths from `tmp_path` and `/proc`, independent of caller cwd. |
| Gate target | not applicable | Does not invoke target-repo CI/CD gate runners. |
| Wave role state | not applicable | Does not read or mutate wave registry state. |
| CI shape identity | will test | non-root local exercised via sequential `tests/test_copilot.py` and exclusive solo `flow-finish-gate.sh` (`make verify`); real uid 0 pinned image runs in PR CI. |
| Source permissions | not applicable | No tracked file permission or umask-sensitive artifact assertions are altered. |
| Home and temporary paths | not applicable | Process-exit polling inspects `waitpid` and `/proc/<pid>/stat`, independent of HOME permissions or TMPDIR symlink spelling. |
| Tool discovery | not applicable | Uses `sys.executable` and Python stdlib `os`/`subprocess`/`/proc`, independent of minimal-PATH stagers. |
| CI environment | not applicable | `tests/test_copilot.py` process-group checks have no `CI` environment variable branch. |
| Reader: `lib/copilot.py` (`_run_child_process` / `_terminate_process_group`) | reader unchanged | `lib/copilot.py` is unmodified; `test_exec_kills_entire_process_group_independent_of_leader_liveness` continues to invoke real `copilot.run_exec(...)`. |
