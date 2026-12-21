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

## After #2023 (PR #2058) merged: freeze line, parity attribution, closure

These were the blockers behind the CI-shape BAD of the first review attempt
(e23efd56), all three reproduced locally.
- **Freeze line:** `copilot` is appended to `_APPROVED_UNPACKAGED_FAMILIES`, and the generator line carries it in the prepended order (`agy`, `copilot`, then the frozen four). Each file differs from main by exactly one line. `test_current_generator_only_removes_the_six_retired_cpp_exception_rows` was RED on the PR branch before this and passes after.
- **Parity attribution:** 22 `attributed_input_delta` rows were derived by `attribute-input-delta.py` at source commit 634c581b under umask 022, all of them this PR's bundled changes. The dry run was reviewed first, and the written rows are identical. `test_two_generators_use_independent_parsers_and_identical_inputs[2|18]` was RED before and passes after; `controls/antigravity-skill-build` PASSes.
  - The build first refused: "noncanonical build modes". Both the stale ignored `codex/skills` output and this worktree's tracked sources carried group-write from the host's 0002 umask. Fix: remove the ignored output, `chmod g-w` the tracked files (git records only the executable bit, so the tree is unchanged), then rebuild under umask 022.
- **Bundle closure:** `test_flow_checks_lib_closure_is_the_three_files_it_actually_runs` was RED, a gap since 0bd516cc: the receipt writer imports `lib.copilot`. The expected closure now adds `lib/copilot.py`; the cicd half stays three files.
- **Targeted result (umask 022):** test_codex_skill_sync, test_antigravity_codex_parity, test_copilot and test_ci_shape_check gave 384 passed, 4 skipped. Controls copilot-run, counter-model-gateway and antigravity-skill-build all PASS.

## Codex review pass 1 (on f7551e89): ten findings, all accepted

Each fix has a red run, shown failing on the code before that fix:

| # | Finding | Fix | Red run |
|---|---|---|---|
| 1 | `scripts/copilot-run.py` tracked 100644, so installers skip it | tracked 100755 | the existing `test_every_stable_path_script_is_executable` FAILS at 100644, naming both command docs |
| 2 | seal/refetch and retained/live compared with Python `==` (true == 1) | `copilot.same_json()` (canonical, type-sensitive) at both sites | `test_seal_and_refetch_must_agree_in_json_type...` and writer case `[live-type-mismatch]` FAIL on `==` |
| 3 | gateway receipt observations not tied to the artifact target head | the validator requires both observed heads == target_head (gateway path only) | control case `bad-observation-head-moved`: GOOD on the f7551e89 validator, BAD now |
| 4 | a git-probe failure was read as isolation (`.git/objects` admitted) | resolved ancestor walk for a `.git` component or entry, before mkdtemp | `[git-objects]` FAILS on the probe version; cases also cover worktree, linked worktree, symlink into a checkout and plain |
| 5 | the producer sidecar could certify itself | pin constants in the test plus a pairing rule (a half-applied pin fails) | skip keyed on either half alone turns `[constants-only]` / `[file-only]` into "SKIPPED instead of failing" |
| 6 | a malformed preflight status still launched (spent a request) | `gateway_status()` validates `usedRequests` and the `registration_id` uuid before launch | all four malformed-status cases FAIL (child launched) on the old code |
| 7 | the fake gateway ignored the bearer and sealed a shared audit | bearer required; audit per run id; writer's final authenticated GET asserted; neighbouring run excluded | bearer not enforced: `refuses_a_missing_bearer` FAILS; audit across runs: `neighbouring_run` FAILS |
| 8 | the HOME/TMPDIR tests bypassed the real path | planted parent HOME (child gets a distinct 0700 HOME); TMPDIR set in a fresh process | child inherits parent HOME: `real_child_boundary` FAILS; TMPDIR ignored: both env cases FAIL |
| 9 | the exit-4 case was not in the registered control | `unknown_signal` plus the `unknown-error-missing-status` case | validate mapping errors to exit 3: control BLIND |
| 10 | reader rows missing | in the PR body (the plan record is append-only) | n/a |

**Receipt-writer output after items 2 and 3:** the same packet with a fixed `--at` gives byte-identical output from the f7551e89 writer and the current writer (sha256 2fe86c57e851b1af74b14708ff25857a89b16bd1f060a7fe83e13fb954a902d7).

## Codex review pass 2 (on 1ace6521): nine findings, ruled by the orchestrator

| # | Finding | Disposition | Red run |
|---|---|---|---|
| 1 | managed policy hooks run in the child | (a) accepted limitation documented; (b) pre-launch refusal | without the call, all 3 planted cases ran the child |
| 2 | gateway guards apply only on schema 5 | a gateway claim requires schema 5 | `bad-legacy-schema-bypass`: GOOD on the 1ace6521 validator (with an open record), BAD now |
| 3 | bare / separate-git-dir metadata; the gettempdir probe-write | NARROWED to "inside a git worktree or its .git" | n/a (narrowed claim; Nit Store) |
| 4 | the counted report can differ from the relayed answer | bound to `packet["answer"]` | `[report-differs-from-answer]` emitted a receipt before, refused now |
| 5 | allowance is session-wide | documented, with a pinning case; per-run charge relayed to Kyle | n/a (documented) |
| 6 | no real Claude binary snapshot test | deferred to the qualification hold | n/a |
| 7 | budget tests used an unused helper | moved onto `run_with_evidence`; helper removed | dropping the exhausted check fails `[0]` and `[-1]` |
| 8 | JSON-escaped token | deferred (residual) | n/a |
| 9 | reader rows | `issue-2036.readers.md` | n/a |

**Receipt bytes after items 2 and 4:** the 1ace6521 writer and the current writer produce the same file, sha256 7eee14fbc3b532bffe3e2da85da27dc791024440e0d1f4adb9a657a717fd560f.

## Codex review pass 3 (the cap, on f267021f): four findings, route 2, not second-model reviewed

| # | Finding | Fix | Red run |
|---|---|---|---|
| 1 | enrolment used its own gateway predicate | one shared `gateway_claim()` | `[artifact-method]` FAILS on the old enrolment path. `[evidence-kind]` already passed there, so it is a regression guard, not a red. |
| 2a | the Windows managed path was relative on POSIX | platform-selected absolute paths | a cwd decoy forced a refusal with the old list |
| 2b | managed drop-ins not inspected | docs narrowed to the main file; deferred (Nit Store) | n/a |
| 3 | an unrelated `.git` file is refused | narrowed: the diagnostic names the marker; documented | n/a (behaviour unchanged) |
| 4 | the oversized-status test was blind to the size guard | a valid status padded to 262,145 bytes | with the guard removed the new case FAILS; the old all-'x' case still passed |

**Receipt bytes after pass-3 item 1:** the ac704ccc writer and the current writer produce the same file, sha256 aece4d29ce3e0f4437269cd8307e7397eb7fb77400742a2fc51e7a0170c55bd4.

**Targeted result (umask 022):** 418 passed, 4 skipped. Controls copilot-run, counter-model-gateway and antigravity-skill-build all PASS.
