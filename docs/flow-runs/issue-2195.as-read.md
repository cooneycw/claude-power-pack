<!-- flow-run n=1 id=08db71cdb0ac486fa3caec825e9facde -->
## Run 1 - issue #2195 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2195
- Read at:      2026-12-22T21:15:21Z
- updatedAt:    2026-12-22T17:53:02Z   (context only - moves on comments and labels)
- Body digest:  85d28a71b8f883d9ceb9fb251a1c29618dafd379320d0c3cd016cce4b3dd7008   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1763 of 1763 (cap 16384)

### Body as read
## Problem

`tests/test_codex_review_run.py::test_review_reaps_a_probe_that_ignores_term` races the probe's exit (lines 1571-1576):

```python
state = Path(f"/proc/{child_pid}/stat")
if state.exists():
    try:
        assert state.read_text()...
    except FileNotFoundError:
        pass
```

On Linux, `stat()` or `open()` on `/proc/<pid>/stat` for a process being torn down at that instant can fail with `ESRCH`, which Python raises as `ProcessLookupError`. `Path.exists()` swallows only `ENOENT`, `ENOTDIR`, `EBADF` and `ELOOP` (`pathlib._IGNORED_ERRNOS == (2, 20, 9, 40)` on the project's Python 3.11, checked 2026-12-22). The `except` catches only `FileNotFoundError`, so either call can crash the test while the code under test behaved correctly: the probe was reaped.

## Observed

claude-complete wave, worker-01, full `--pre-review` gate on #2175 head 1ea177fd (2026-12-22, `-n 5`, loaded host): 17,429 passed / **1 failed** (`[sandbox]` variant), `ProcessLookupError: [Errno 3] No such process: '/proc/3337653/stat'` at line 1572. The test passed 2/2 in isolation on the same head. This is a false red in the finish gate and possibly in CI.

## Fix

Treat "the process is gone" as success for both calls. Read once inside a `try` that catches `FileNotFoundError` and `ProcessLookupError` (and drop the separate `exists()` check), then assert zombie state only when the read succeeded. Grep the suite for the same `Path(f"/proc/{pid}/...").exists()` then read pattern and fix any siblings in the same way.

## Acceptance

- A unit test that monkeypatches the `/proc` read to raise `ProcessLookupError`, and the test helper treats it as reaped.
- No `Path("/proc/...").exists()`-then-read race remains in `tests/` (list what the grep found in the PR).


<!-- end of body -->
