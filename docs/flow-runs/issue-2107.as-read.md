<!-- flow-run n=1 id=ae837c6bc14249508fa5d47e937d57c1 -->
## Run 1 - issue #2107 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2107
- Read at:      2026-12-15T09:33:14Z
- updatedAt:    2026-12-15T09:12:52Z   (context only - moves on comments and labels)
- Body digest:  c682fb602bce86b128c5f869e180a18fa31e2e1578ac7cd77b583269b7cc608b   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2004 of 2004 (cap 16384)

### Body as read
## What fails

`tests/test_flow_wave_mailbox.py::test_daemon_cycles_never_count_a_process_that_is_not_an_inner_watch` failed on main push CI twice with the identical signature:
- pipeline 4269 at `2b35acb8` (after #2076)
- pipeline 4317 at `885eb84a` (after #2093)

The next merge passed each time. It must not be treated as a flake without a cause; this issue is for finding and fixing that cause.

```
parent = _daemon_stand_in(tmp_path, "sleep 60")
child = _pid_from(tmp_path / "stand-in-child.pid", timeout=10)
assert _children_of(parent.pid) == [child], "precondition: one direct child"
>   assert _cmdline(child)[:1] == ["sleep"], "precondition: the child is not a watch"
E   AssertionError: precondition: the child is not a watch
E   assert ['bash'] == ['sleep']
```

Pipeline 4317: 1 failed, 16079 passed, in 26 min. The runner was heavily loaded; the slowest tests took 85–134 s.

## Likely cause (to confirm)

This looks like a fork/exec race in the test's own stand-in. The pid file appears to be written by the forked bash subshell before it execs `sleep 60`. The test reads `/proc/<pid>/cmdline` in the window between the fork and the exec, so it still sees `bash`. On an idle machine the exec wins first; under CI load it sometimes doesn't. That is consistent with both failures landing on busy main runs, and with the next run passing on identical code.

## Ask

- **Confirm the mechanism:** for example, add a sleep between writing the pid and the exec in a throwaway run, and show the failure reproduces deterministically.
- **Fix the transition deterministically:** make the stand-in `exec` so the pid file is written by the final process, or have the test wait until `/proc/<pid>/exe` or `cmdline` shows `sleep` before asserting, with a bounded deadline. Similar in spirit to #2040.
- **Keep the deterministic reproduction as a committed red case**, so the precondition can't silently go back to racing.

Found during a process audit of the CPP merges on 2026-12-13 and 2026-12-14.


<!-- end of body -->
