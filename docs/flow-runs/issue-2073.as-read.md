<!-- flow-run n=1 id=95b7d3e0fc27494ea83565f118c729f7 -->
## Run 1 - issue #2073 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2073
- Read at:      2026-12-13T00:39:58Z
- updatedAt:    2026-12-13T00:39:32Z   (context only - moves on comments and labels)
- Body digest:  f89af7e25aee6e7373227bdea3a97643f025a931e01b84603322574b3b4b11f5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 10110 of 10110 (cap 16384)

### Body as read
## Observed failure

While running the authorized CPP #2071 finish gate on `75b710b6206810119bb5749ea5d5a52e2cb89409` (base `da6a0ccb`, including #2070), nested fixture gates fail before reaching the behavior their tests assert.

`tests/test_counter_model_enrolment_answer.py:171` expected fixture gate exit 0 for `test_enrolment_answer_contract[not-enrolled-gate]`. The subprocess instead reported

```
FLOW_FINISH_GATE_TMP_FLOOR: refused (/tmp has 30.5 GiB / 29185052 inodes free; 2 verified live root(s) for uid 1000 need 40.0 GiB / 2000000 inodes)
FLOW_FINISH_GATE: fail (tmp floor: ...; no gate work started)
```

The outer gate was admitted with 36.6 GiB free and created `/tmp/cgKYj`. The nested no-op fixture creates another live root, so the floor in `scripts/gate-tmp.sh:183-211` demands 40 GiB before the fixture's no-op Makefile targets can run. Tests that expect the counter-model verdict also fail because the refusal precedes that output. The report includes failures in `test_counter_model_enrolment_answer.py`, `test_delegated_finish_gate.py` and `test_flow_finish_gate.py`.

## Impact and follow-up

An admitted full gate can fail its own tests because their nested no-op gates inherit the production scratch reservation requirement. This blocks #2071's full verification independently of its AGY environment change, whose focused 61 tests and strict `controls/agy-run` passed. Keep this fix separate from #2071. Preserve the real gate's space protection while making fixture ownership/resource behavior explicit and discriminating. Related #2048 and #2070.

Potential fix approaches include an explicitly small fixture-owned scratch parent/budget for no-op gates, or recognizing the parent gate reservation when nesting under its owned root. Production gates must retain their real reservation checks.

The run completed with `FLOW_FINISH_GATE: fail (at prerequisite test)` and removed its owned `/tmp/cgKYj` root (19,834,978,304 bytes). Additional observed failing nodes include `tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-main-codex]`, `tests/test_flow_finish_gate.py::test_the_qualified_line_still_fires_for_a_real_no_tests_warning`, and `tests/test_counter_model_enrolment_answer.py::test_tied_heads_cannot_hide_an_escalation_or_an_invalid_review[False-gate]`.

Full first-run pytest result was **63 failed, 15,432 passed, 12 skipped in 1243.78 seconds**. The unique failed nodes are listed below. They comprise 42 enrolment-answer cases, 18 delegated-finish cases and 3 finish-gate cases.

```text
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[blank-line-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[blind-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[bool-passes-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[committed-skip-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[crash-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[delegated-control-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[empty-declared-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[escalated-code-receipt-line-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[flag-shaped-skip-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[foreign-invalid-count-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[full-missing-object-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[huge-pass-count-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[mismatched-code-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[missing-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[missing-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[missing-passes-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[multiline-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[negative-passes-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[nested-skipped-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[newline-filename-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[not-enrolled-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[nul-direction-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[ordinary-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[outer-bound-eleven-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[readable-newest-control-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[ruled-four-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[ruled-ten-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[separator-filename-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[spaced-direction-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[string-passes-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[trailing-space-five-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[truncated-newest-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[two-space-five-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[undeclared-helper-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[under-raised-cap-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[unicode-escaped-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[unicode-literal-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[unknown-not-git-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[unruled-five-gate]
tests/test_counter_model_enrolment_answer.py::test_enrolment_answer_contract[zero-passes-gate]
tests/test_counter_model_enrolment_answer.py::test_tied_heads_cannot_hide_an_escalation_or_an_invalid_review[False-gate]
tests/test_counter_model_enrolment_answer.py::test_tied_heads_cannot_hide_an_escalation_or_an_invalid_review[True-gate]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-linked-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-linked-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-linked-qwen]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-main-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-main-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[ok-0-main-qwen]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-linked-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-linked-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-linked-qwen]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-main-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-main-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[skipped-4-main-qwen]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-linked-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-linked-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-linked-qwen]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-main-codex]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-main-gemma]
tests/test_delegated_finish_gate.py::test_execute_actual_rendered_invocation[warn-3-main-qwen]
tests/test_flow_finish_gate.py::test_an_aggregate_prerequisite_run_by_verify_is_not_called_unrun
tests/test_flow_finish_gate.py::test_subsumption_refusal_is_reported
tests/test_flow_finish_gate.py::test_the_qualified_line_still_fires_for_a_real_no_tests_warning
```


## Follow-up reproduction outside an outer gate

At the same unchanged `75b710b6` head, rerunning only the original 63 failed
nodes with `-n 4` outside an outer finish gate produced **61 failed, 2 passed in
13.00 seconds**. Starting `df -h /` showed 26 GB available. Parallel fixture
gates still see each other's scratch roots and reserve 40-60 GiB collectively.
The complete follow-up output is retained locally at
`/tmp/cpp-2071-worker03-reproduction.log`.

Of 61 failure sections, 59 contain the exact
`FLOW_FINISH_GATE_TMP_FLOOR: refused` marker. The two remaining pytest sections
abbreviate the subprocess output, showing the reservation/no-work-started text
without the full marker. Those are
`test_tied_heads_cannot_hide_an_escalation_or_an_invalid_review[True-gate]` and
`test_subsumption_refusal_is_reported`. This follow-up has no all-pass claim.

Fixture inspection found raw PATH/HOME child environments in
`tests/test_counter_model_enrolment_answer.py:164` and
`tests/test_delegated_finish_gate.py:132`, while
`tests/test_flow_finish_gate.py:68` already declares a 1 GiB fixture budget.
The raw environments omit that small budget. Even the existing small-budget
fixtures default to shared `/tmp` and can see neighboring 20 GiB reservations.
`gate_tmp_begin` currently takes the parent from `TMPDIR`.


<!-- end of body -->
