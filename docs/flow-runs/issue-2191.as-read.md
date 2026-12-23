<!-- flow-run n=1 id=39343b0a7ab343ac8d631733de02dc62 -->
## Run 1 - issue #2191 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2191
- Read at:      2026-12-23T11:29:26Z
- updatedAt:    2026-12-22T12:26:58Z   (context only - moves on comments and labels)
- Body digest:  f6b834a940dcc4e308783903783f20c454974c4f0e964b06e77161ace4fa9f27   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2318 of 2318 (cap 16384)

### Body as read
## Problem

`tests/test_flow_finish_gate.py` fails on `main` (d5a28296) under umask **0002**. That is Ubuntu's default umask for ordinary users with user-private groups, and the session umask on the wave host. It passes under 0022:

```
FLOW_FINISH_GATE: fail (tmp root: unsafe parent: /tmp/pytest-of-<user>/pytest-N/test_an_interrupted_gate_leave0/tmp
is writable by group or other users without the sticky bit (a 0775 directory, as a umask of 0002 makes, is refused; ...)
```

The gate is right to refuse a 0775 parent; that refusal is the #1964-era `gate-tmp.sh` `parent` check working. The defect is in the tests: fixtures create the gate's `TMPDIR` parent with the ambient umask instead of an explicit mode. So the test outcome depends on the developer's umask.

Measured 2026-12-22 by two independent sessions in wave `claude-complete`: about 10 tests in `tests/test_flow_finish_gate.py` fail under 0002 on base d5a28296, and the file passes under 0022. Consequences:
- Every full-suite and `--pre-review` gate run on a default-umask Ubuntu host is red on tests the change never touched. Workers have to prove each failure is pre-existing before they can proceed.
- The suite's real coverage (the gate refusing an unsafe parent) is indistinguishable from fixture noise.

`.claude/lanes.md` "Source permissions" names `ordinary umask / umask 000` but not 0002, so the lane matrix never exercises it.

## Change

- Fixtures that build a gate `TMPDIR` (or any directory the gate's parent check reads) create it with an explicit 0700 mode, or set the umask inside the fixture. They never inherit the ambient umask.
- Keep at least one test where the parent is deliberately 0775, and assert the refusal, so the guard stays covered.
- Sweep the rest of the suite for the same ambient-umask dependency. `grep` for gate-tmp parents and tests that create a directory a guard checks.
- Add `umask 0002` to the "Source permissions" lane in `.claude/lanes.md`.

## Acceptance

- `umask 0002; pytest tests/test_flow_finish_gate.py` passes, and so does the full suite under 0002.
- The deliberate-0775 refusal test still fails closed.
- A CI or ci-shape lane runs the affected tests under 0002 so this cannot regress silently.

## Interim

Wave `claude-complete` forces `umask 022` in its test-slot wrapper until this lands.


<!-- end of body -->
