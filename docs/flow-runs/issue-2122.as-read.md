<!-- flow-run n=1 id=eb8400d0a34e4b47b60e4bc48c8b535a -->
## Run 1 - issue #2122 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2122
- Read at:      2026-12-22T01:37:21Z
- updatedAt:    2026-12-16T12:58:33Z   (context only - moves on comments and labels)
- Body digest:  566d7f46ae074b179f3873dff2249789cb402c76a01af5add2bf86bd4c02940e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1968 of 1968 (cap 16384)

### Body as read
`tests/test_copilot.py::test_exec_kills_entire_process_group_independent_of_leader_liveness` can fail on an unrelated PR and block its merge.

## Observed

Woodpecker pipeline 4346 (PR #2118, issue #2105, head 34249984) failed on this test alone: 1 failed, 16611 passed.

```
        res = copilot.run_exec(work, "spawn orphan", "requested-alias", parent, binary=str(cli), timeout=15)
        assert res["answer"] == "done"
        gc_pid = int(pid_file.read_text().strip())
>       with pytest.raises(ProcessLookupError):
E       Failed: DID NOT RAISE ProcessLookupError
```

At the same sha the test passed in three places:
- Pipeline 4344, which failed only on the #2107 mailbox race.
- #2118's finish gate on pretest50 (16804 passed).
- A local `tests/test_copilot.py` run (164 passed).

#2118 does not touch `lib/copilot.py`, `scripts/copilot-run.py` or `tests/test_copilot.py`.

## Hypothesis (not a proven cause)

The test checks once, immediately after `run_exec` returns, that the SIGTERM-ignoring grandchild is gone. It does this with `os.kill(gc_pid, 0)` and expects `ProcessLookupError`. Under CI load, the group SIGKILL may already have been delivered while the grandchild is still an unreaped zombie. A zombie still answers `os.kill(pid, 0)`, so the probe sees a process the kill has in fact ended. This is zombie timing: the kill is not shown to have failed, the probe is only too early.

## Suggested fix

- Poll for the grandchild's exit with a deadline instead of a single immediate probe. Use `waitpid` where it is a child of the test. Otherwise read `/proc/<pid>/stat` and treat state `Z` or an absent entry as gone.
- Keep the assertion's meaning: a grandchild that is still running, state not `Z`, after the deadline still fails.
- Add a red case with an artificially slow reaper, so the zombie window is held open on purpose. The current single-probe test must fail it, and the polling version must pass.

Found while working #2105 (PR #2118).


<!-- end of body -->
