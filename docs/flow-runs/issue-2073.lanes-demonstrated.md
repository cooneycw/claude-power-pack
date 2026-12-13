<!-- lanes-demonstrated run=95b7d3e0fc27494ea83565f118c729f7 plan=a09f8c0b12faf805c54ffaef7d50fa6731b8dad02bbf80d65f7e10f608ed1bcb -->

| Lane | Result | Test or observation |
|---|---|---|
| Driver | passed | delegated drivers: `tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation` runs the rendered codex/gemma/qwen gate calls (main and linked layouts) with the fixture-owned scratch; passed under umask 022 in the 455-test run of the five affected files. /flow:auto itself was not tested beyond the shared `_gate_env` fixtures |
| Run location | passed | from another directory: every fixture gate runs in a `tmp_path` project (`tests/test_gate_fixture_tmp.py`, 4 passed; the mutation returning the shared parent fails 3). Invoked from the cpp root: not tested by this change |
| Gate target | passed | a consumer with its own interpreter and path: fixture no-op Makefile projects driven through the real `scripts/flow-finish-gate.sh`, admitted with `FLOW_FINISH_GATE_TMP_FLOOR: ok (... 1 verified live root(s) ...)` beside a held 10^9 GiB neighbour that the control refuses. cpp itself: full finish gate run 3 pytest 15496 passed, 0 failed, but verify then timed out at 1800 s; run 4 pending |
