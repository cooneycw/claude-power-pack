# Issue #2036 - red runs for the PR #2038 review guards

Kept beside the plan record, `issue-2036.md`, which is append-only and
helper-owned (`flow-plan-record.py` has no note verb). The wave gate asked for
these runs to be recorded; this file holds them.

Method: in the worktree at b656d581, each guard was removed by an exact
string replacement, `tests/test_copilot.py` was run with the named selection,
and the file was restored with `git checkout -- <file>`. The restored tree
passes 70 of 70.

## 1 single-model rule
mutation: lib/copilot.py guard removed
selection: -k 'test_two_model_case_reaches_the_single_model_rule_only or two-models'
result: 2 failed, 68 deselected in 0.17s
FAILED tests/test_copilot.py::test_committed_gateway_bad_cases_refuse_identity[two-models]
FAILED tests/test_copilot.py::test_two_model_case_reaches_the_single_model_rule_only

## 2 seal == refetch
mutation: lib/copilot.py guard removed
selection: -k 'test_refetch_that_differs_from_the_seal_is_refused'
result: 1 failed, 69 deselected in 0.75s
FAILED tests/test_copilot.py::test_refetch_that_differs_from_the_seal_is_refused

## 3a budget type check
mutation: lib/copilot.py guard removed
selection: -k 'non-int-budget'
result: 1 failed, 69 deselected in 0.17s
FAILED tests/test_copilot.py::test_committed_gateway_bad_cases_refuse_identity[non-int-budget]

## 3b model-id pattern
mutation: lib/copilot.py guard removed
selection: -k 'bad-model-pattern'
result: 1 failed, 69 deselected in 0.14s
FAILED tests/test_copilot.py::test_committed_gateway_bad_cases_refuse_identity[bad-model-pattern]

## 3c validate error split
mutation: scripts/copilot-run.py guard removed
selection: -k 'test_validate_reports_a_non_refusal_as_error'
result: 1 failed, 69 deselected in 0.25s
FAILED tests/test_copilot.py::test_validate_reports_a_non_refusal_as_error_never_bad_or_good[error-missing-status]

## 4 post-run snapshot/source recheck
mutation: lib/copilot.py guard removed
selection: -k 'test_child_that_changes_snapshot_or_source_is_refused'
result: 2 failed, 68 deselected in 0.32s
FAILED tests/test_copilot.py::test_child_that_changes_snapshot_or_source_is_refused[snapshot]
FAILED tests/test_copilot.py::test_child_that_changes_snapshot_or_source_is_refused[source]

## 5 token refusal (stdout+stderr)
mutation: lib/copilot.py guard removed
selection: -k 'test_gateway_key_in_child_output'
result: 2 failed, 68 deselected in 1.40s
FAILED tests/test_copilot.py::test_gateway_key_in_child_output_is_refused_with_no_packet[stdout]
FAILED tests/test_copilot.py::test_gateway_key_in_child_output_is_refused_with_no_packet[stderr]


## 5a token refusal, stdout only
mutation: lib/copilot.py guard removed
selection: -k 'test_gateway_key_in_child_output'
result: 1 failed, 1 passed, 68 deselected in 1.30s
FAILED tests/test_copilot.py::test_gateway_key_in_child_output_is_refused_with_no_packet[stdout]

## 5b token refusal, stderr only
mutation: lib/copilot.py guard removed
selection: -k 'test_gateway_key_in_child_output'
result: 1 failed, 1 passed, 68 deselected in 1.29s
FAILED tests/test_copilot.py::test_gateway_key_in_child_output_is_refused_with_no_packet[stderr]

## 6 TMPDIR-inside-checkout refusal
mutation: lib/copilot.py guard removed
selection: -k 'test_private_temporary_refuses'
result: 1 failed, 1 passed, 68 deselected in 0.22s
FAILED tests/test_copilot.py::test_private_temporary_refuses_a_temp_dir_inside_a_checkout[True]

## Control level (controls/copilot-run/run-case.py on the guard-deleted code)

- control case two-models with 'single-model rule' deleted: COPILOT_CONTROL: GOOD (expected BAD -> red)
- control case non-int-budget with 'budget type check' deleted: COPILOT_CONTROL: ERROR (expected BAD -> red)
- control case bad-model-pattern with 'model-id pattern' deleted: COPILOT_CONTROL: GOOD (expected BAD -> red)

## Restored

tests/test_copilot.py: 70 passed. controls/copilot-run: NEGATIVE_CONTROL_VERDICT PASS (17 cases: 1 GOOD, 16 BAD).

## Receipt-writer output neutrality (scripts/counter-model-receipt.py)

The same gateway packet was written with --at 2026-12-12T02:30:00Z by the pre-change writer and the
changed writer: both 2026-12-12T023000Z-issue-2036.json, sha256
91883c1a250ad7d5a964794ee09cc2832b60b69c68a945dfdd8aca1cf5bb2a2c (identical).

## Producer-qualification harness (wave ruling b)

The real-producer test skips with "awaiting the Kyle #3009 PR3 final producer
fixture" until the pinned file lands. The constructed synthetic fixture
(`tests/fixtures/copilot/producer-synthetic.fixture`, labelled synthetic) runs
the same harness now. Each guard was mutated, the named tests run, and the
file restored:

- **Skip made unconditional:** `test_real_producer_test_runs_rather_than_skips_once_its_fixture_exists` FAILED ("real-producer test skipped although its fixture exists").
  - Its FIRST version reported SKIPPED here, because the called test's skip propagated into the control. That control was blind, so it now converts a skip into a failure.
- **Response-model guard removed in lib/copilot.py:** `test_synthetic_producer_record_qualifies` and the skip control FAILED (2 failed).
- **Before-run status check removed from the harness:** `test_qualification_refuses_a_fixture_without_before_run_status` FAILED.
- **Restored:** tests/test_copilot.py 73 passed, 1 skipped (the ruled skip).

## Producer harness reshaped to Kyle's {before_status, receipt} (relayed 2026-12-12)

The fixture now holds the producer's real pre-dispatch `/v1/status` beside the
sealed receipt. The harness projects it with the production
`copilot.gateway_status()` (factored out of `run_with_evidence`; behaviour
unchanged, 73 passed before the reshape). Provenance moves to a `.provenance`
sidecar, so the Kyle file can be committed byte-for-byte; the test checks the
file's git blob against the pinned one.

Candidate check, run locally and neither committed nor pinned:
- The kyle a9c4f6e3 file has blob 7e6cac39ac916f5194578dd14569aa556f1249f0, 1130 bytes.
- `qualify_producer` ACCEPTS it, giving identity claude/claude-haiku-5.5, from its real before_status.
- It REFUSES the response-model-mismatch variant.

Red runs (mutate, run, restore):
- skip made unconditional: -k 'test_real_producer_test_runs_rather_than_skips' -> 1 failed, 74 deselected in 0.22s
- pinned-blob check removed: -k 'test_real_producer_test_runs_rather_than_skips' -> 1 failed, 74 deselected in 0.16s
- fixture-shape check removed: -k 'test_qualification_refuses_a_fixture_in_another_shape' -> 1 failed, 74 deselected in 0.27s
- response-model guard removed in lib: -k 'test_synthetic_producer_record_qualifies' -> 1 failed, 74 deselected in 0.16s
- restored: 74 passed, 1 skipped in 16.89s
