# Ordering waits replaced by transition checks (#2040)

The wave-mailbox and finish-gate tests used fixed sleeps on the guess that a
watch, a supervise daemon or a gate had reached the step an assertion depends
on. On a quiet host that wastes time. On a loaded host the assertion can run
too early, then pass or fail for a reason that is not the one it names. Each
replaced site now waits for the step itself, read from the kernel's process
tree (`/proc`) or the watch heartbeat, with a bound. A timeout, an early exit
or a different process can never satisfy one of these waits. Each answers
short of its target, and the caller's assert names what was missing.

No shipped script, CLI or timing value changed. Only `tests/` and this record
changed.

## Witnesses

All are in `tests/test_flow_wave_mailbox.py` unless noted.

| Witness | Observes | Cannot be satisfied by |
| --- | --- | --- |
| `_inner_watch_child` | the daemon's one DIRECT `bash <mailbox> watch` child for the daemon's own `--role` and `--wave` | a command-substitution subshell (not a direct child), a watch for another role or wave |
| `_await_daemon_cycles` | distinct inner-watch pids = completed top-of-loop check passes that kept supervising; `after_trigger` excludes a pass that began before the trigger | a dead daemon (returns short at once), a held pid (counted once) |
| `_watch_between_polls` | a `sleep` child of the watch = it finished an empty poll | the arming stamp, which is written before the first unread check |
| `_await_heartbeat_stamps` | new `.watch-<role>` values from a live watch, from an explicit baseline | a frozen stamp, a value written after the writer died |
| `_runs_sleep_30` (finish gate) | a descendant whose argv is exactly `sleep 30` | `sleep 31`, a `sleep 30` under another parent |
| `_wait_group_drained` (finish gate) | no non-zombie member left in the gate's process group | a member that already exited; a non-UTF-8 neighbour name |

Committed controls for these witnesses:

- `test_daemon_cycles_never_count_a_process_that_is_not_an_inner_watch`
- `test_daemon_cycles_count_only_a_watch_for_the_daemons_own_role[2-0]` and `[1-1]`
- `test_daemon_cycles_stop_short_the_moment_the_daemon_is_gone`
- `test_watch_between_polls_is_false_for_a_process_with_no_sleep_child`
- `test_heartbeat_stamps_need_a_new_value_from_a_live_watch`
- `test_group_drain_sees_a_live_member_and_ignores_a_finished_one` (finish gate)
- `test_runs_sleep_30_finds_a_grandchild_and_refuses_another_sleep` (finish gate)

## Per-site dispositions

| Site | Was | Now |
| --- | --- | --- |
| watch still blocking (`:458`) | fixed sleep | wait for exit or between-polls, then assert still running |
| `test_still_waiting_signal[*]` | fixed sleeps past the threshold | sleep until the threshold has elapsed since the send (the threshold is the behaviour under test), then 2 post-trigger daemon cycles |
| constant-rc kill loop | `time.sleep` after each SIGKILL | wait until the inner watch pid changes |
| release latency | `sleep(1)` + 1.5 s survival window | release once the inner watch is between polls; baseline the heartbeat after `release` returns; require one new poll from that same watch with the daemon alive; #1483's 15 s detection ceiling unchanged |
| five keep-supervising cases (registry unreadable, live role elsewhere, never registered, witness-absent legacy, old-logic proof) | fixed sleeps | 2 completed daemon cycles |
| registry wiped | fixed sleeps | registry says `live`, 1 cycle, wipe, 1 post-wipe cycle |
| spin / higher-rev wake | fixed sleep | 4 post-trigger cycles, then the watermark must reach the new rev |
| pytester reaper fixture | 2 s window | the sub-run waits for a BLOCKED inner watch (between polls) before its deliberate failure |
| supervise owner-gone control | fixed sleep | 2 daemon cycles |
| watch owner-gone control | fixed sleep | 2 new heartbeat stamps after a completed empty poll |
| invalid role (`:2492`) | `time.sleep(1)` | KEPT, documented as an absence observation window: nothing transitions, so there is no step to wait for |
| finish gate late writer (`:3815`) | `time.sleep(0.5)` | wait for the gate's process group to drain; the supervisor also records the continued gate's exit status outside scratch, and the test requires `0` |
| finish gate signal case (`:4286`) | `time.sleep(0.3)` | wait for a `sleep 30` descendant of the gate |

`tests/test_flow_wave_registry.py` was audited: its waits poll a state, so it
was left unchanged.

## Red / green

Each mutant was applied to the shipped script on the final tree, and only the
named tests were run (`-n 4`). Every mutant fails for its intended reason.
The unmutated script passes all 8 of the same selections.

| Mutant (script change) | Test(s) | Red result |
| --- | --- | --- |
| no watermark filter | spin test | `spun: 5 surfaces for one message` |
| watermark jumps past new mail | spin test | `a second message did not wake the supervisor` |
| daemon polls the registry during its inner wait and stops at once on `released` | release latency | `the watch that was blocking at release never polled again` (`0 == 1`) |
| supervise owner always gone | supervise owner-gone control | `_await_daemon_cycles` `0 == 2`, log shows `owner-gone` |
| watch owner always gone | watch owner-gone control | heartbeat stamps `0 == 2` |
| still-waiting ignores its notified bit | `test_still_waiting_signal[waiting]`, `[backlog]` | `Still waiting` count `3 == 1` |
| a free role (`-`) read as released | never-registered; registry wiped | `0 == 2`; post-wipe `0 == 1` |
| role/wave clause removed from `_inner_watch_child` (test helper) | wrong-role control `[2-0]` | `1 == 0` |
| finish gate: a late writer (`sleep 1; : > $TMPDIR/late-write`) after `done` | late-writer test | `assert ['late-write'] == []`; the base code with its 0.5 s wait PASSED this mutant |

## Ten matched parallel repetitions

Command, per side (run from each checkout, with its own `--basetemp`):

```
uv run --extra dev pytest -q -n 4 --dist load -p no:cacheprovider \
  tests/test_flow_wave_mailbox.py tests/test_flow_finish_gate.py
```

Base is `a4ac1e18` (a separate linked worktree), and new is `3faa1389`. Pairs
alternate order (odd pairs run base first). They were launched under
`setsid`, with no `nohup`, and no other pytest session of this run was
active. Other sessions on the host were.

| Pair | Order | Base wall | Base result | New wall | New result | 1-min load (base/new) |
| ---: | --- | ---: | --- | ---: | --- | --- |
| 1 | base first | 75.3 s | 430 passed | 57.4 s | 438 passed | 11.82/14.73 |
| 2 | new first | 74.5 s | 430 passed | 55.0 s | 438 passed | 17.27/22.61 |
| 3 | base first | 72.2 s | 430 passed | 50.9 s | 438 passed | 13.61/13.69 |
| 4 | new first | 73.2 s | 430 passed | 51.7 s | 438 passed | 12.16/11.62 |
| 5 | base first | 64.5 s | 430 passed | 52.8 s | 438 passed | 14.47/12.27 |
| 6 | new first | 71.8 s | 430 passed | 52.2 s | 438 passed | 12.22/12.25 |
| 7 | base first | 73.6 s | 430 passed | 69.1 s | 438 passed | 11.16/14.26 |
| 8 | new first | 73.0 s | 430 passed | 64.7 s | 438 passed | 15.32/15.25 |
| 9 | base first | 66.9 s | 430 passed | 56.5 s | 438 passed | 12.70/13.04 |
| 10 | new first | 72.6 s | 430 passed | 54.4 s | 438 passed | 13.99/14.55 |

Median wall time: base 72.8 s (min 64.5, max 75.3), new 54.7 s (min 50.9, max
69.1). New is 25% faster, on a host with 1-minute load 11-23 on 24 cores.

Node IDs: all 10 base runs collected the same 430 node IDs, and all 10 new runs
the same 438. New = base + the 8 witness controls listed above. No node ID was
removed or renamed. Every node passed in every run: zero failures, zero
errors, zero skips (from the per-run JUnit XML).

## Artifacts found along the way

- **`nohup` breaks the finish-gate SIGHUP case.** An earlier batch launched
  under `nohup` failed that case in every run, on both sides. The children
  inherit SIGHUP as ignored. It passes from a normal shell. Not a test defect.
- **Shared pytest basetemp rotation.** Concurrent pytest sessions by the same
  user rotate `/tmp/pytest-of-<user>/pytest-N` and delete older roots out from
  under a running session. One earlier run lost 311 tests this way, so every
  run here uses its own `--basetemp`.
- **Earlier batch.** One base run in the superseded batch failed an untouched
  orphan-environ test once. That is intermittent, cause unknown.

## Lanes

- Checkout: linked worktree. Every local run above ran from one.
- Toolchain and CI environment: the host's installed uv and Python with `CI`
  unset (above). CI's pinned uv and Python with `CI=true` are covered by the PR's
  CI run, linked from the pull request.

## Readers of the fixture markers

- `continued-rc` (finish-gate late-writer fixture) - Reader: the late-writer
  test, which requires `0`. It is written by the test's own supervisor outside
  scratch, so the scratch assertion never sees it.
- `leaked-inner.pid` (pytester reaper fixture) - Reader: the outer reaper test,
  which requires that pid gone within 5 s of the daemon's reaping. It is
  written only after the sub-run saw the inner watch blocked.
