<!-- flow-run n=1 id=97148980d9094992a3a062e785811af2 -->
## Run 1 - issue #2165 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2165
- Read at:      2026-12-21T13:06:50Z
- updatedAt:    2026-12-20T15:26:47Z   (context only - moves on comments and labels)
- Body digest:  f2a3396f08d22cab90fb077fbc7fde9789db005a2e2dd4bff84bce61f898a405   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1511 of 1511 (cap 16384)

### Body as read
## What fails

`tests/test_disposable_git.py::test_real_producers_gc_policy[forced-joined-pi-case]` runs fixture `git` commands with a hard 10-second subprocess budget (`tests/test_pi_skill_install.py:90`, `Case.git`). Under CI load that budget expires. Two of the last three CPP pipelines on the v16.1.0 tree failed only on this case:

| Pipeline | Event | Head | Failing command | Result |
|---|---|---|---|---|
| 4384 | PR (release PR) | pre-`a0ff9cb6` | `git add .` timed out after 10 s | 1 failed |
| 4385 | PR | `a0ff9cb6` | passed (total under ~32 s) | green |
| 4386 | push to main | `8e88d625` (tree identical to `a0ff9cb6`) | `git commit -qm 'fixture source'` timed out after 10 s | 1 failed, 16969 passed |

In 4386 the whole test took 34.98 s, and its sibling case (`forced-joined-mutation-sandbox`) took 42.06 s. Most of that time is fixture git work, so a single git call can plausibly exceed 10 s on a loaded runner.

## Why it matters

The budget is a hang guard, but at 10 s it can't tell "git hung" from "the runner was busy". It turned the v16.1.0 main pipeline red on a tree that had just passed as a PR, which blocks the tag.

## Suggestion

Give the fixture git calls a budget sized from measurement (as #2108 did for the host-update git bound), keeping a committed case where a genuinely hung git child still times out. Kyle tracks the same class of fixed subprocess budget failing on slower CI agents as cooneycw/kyle#3233.

Found by the Kyle master while cutting v16.1.0 (Refs #1278).


<!-- end of body -->
