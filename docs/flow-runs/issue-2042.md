# Flow run record - issue #2042

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=ccb509c6f346422bb4840477f84ad151 -->
## Run 1

- Run-id:            ccb509c6f346422bb4840477f84ad151
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue: #2042
- Approval: granted by cicd orchestrator, outbox rev 3, GO-WITH-CONDITIONS

STEP-3 PLAN: CPP #2042 - synthetic CLI tests in-process
Wave cicd, role worker-01-codex, assignment received in mailbox rev 1.

A. Plain-language intent
Repeated tests start a new Python program and prepare files just to ask whether deliberately malformed input is rejected. Those repeated starts and writes consume time and contribute to the owner's SSD wear concern. The proposed batch will call the same program's parser within the running test process, while separate tests continue to start the actual executable and check its real output and exit status. Before/after measurements will establish the savings for exactly the migrated tests.

### Section B evidence
Verdict - Still needed.
Issue created 2026-12-11T12:01:17Z. Base origin/main da6a0ccb.
Inspected post-filing commits da6a0ccb, 3a29a9fa, f34a7b02, 841b6388, b3a4c184, 8182d563, a8434a69, 83b010c5, e11d33a4, ad49ab09, 7cf22cfb.
Merged PRs inspected #2070, #2069, #2059, #2058, #2054, #2053, #2050, #2049, #2047, #2046, #2044 and release #2037.
Only e11d33a4 / #2047 touches the selected source/test paths since filing. It closes prerequisite #2041 by retiring duplicate real-control PASS-only runs. The selected malformed-input tests still invoke run_harness/subprocess.
Related issues considered #2041 (completed prerequisite), #2043 (separate CI selector/runtime attribution), #2039 (source-tree preparation). None supersedes this batch.
Checked every local sibling worktree for unpushed commits against the four proposed test/helper paths. All readable, none touching them.
Lane-file age is fresh, reviewed 2026-11-14, 28 days old.

### Section C - the approved plan
1. `tests/cli_inprocess.py` - add a test-only adapter that loads a fresh real script module per call and invokes main with each script's actual argv convention. Capture stdout/stderr and real returned/SystemExit status, propagate unexpected exceptions, restore cwd, environment, sys.argv/program-name, stream and loader/sys.modules bindings in finally, and discard/clear per-call caches. Never synthesize wrapper exit footers. TMPDIR-changing or process-lifecycle cases retain subprocess execution.
2. `tests/test_negative_controls.py` - change only the following nodes from run_harness to the adapter, keeping fixture construction and exact diagnostic assertions. Prefix each with tests/test_negative_controls.py::
test_an_unknown_top_level_key_is_refused
test_a_near_miss_spelling_of_combinations_is_still_refused
test_an_anchor_kind_is_validated[unknown-kind]
test_an_anchor_kind_is_validated[historical-without-sha]
test_an_anchor_kind_is_validated[historical-without-origin]
test_an_anchor_kind_is_validated[kind-list]
test_an_anchor_kind_is_validated[kind-object]
test_expected_exit_must_be_an_int
test_expected_exit_on_a_good_case_must_agree_with_good_exit
test_expected_exit_on_a_bad_case_must_not_equal_good_exit
test_case_good_signal_is_refused_on_a_non_good_case
test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[(unclosed-uncompilable]
test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[.*-dot-star]
test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[-empty]
test_case_good_signal_must_be_a_string
The parametrized spellings above follow the current explicit/automatic pytest IDs. Freeze actual collection IDs before measurement and use that same collection for both sides.
3. `tests/test_flow_plan_record_wrappers.py` - migrate only approve invocations in test_a_malformed_plan_is_refused_and_writes_nothing[unparseable-line], [no-numbered-line], [no-section-c], [injected-marker], and test_approve_plan_without_a_run_identity_is_refused. Keep start invocations as real subprocesses, because they launch gh. Pass argv[0] as flow-plan-record.py and preserve the fixture's identity and PATH.
4. `tests/test_cli_inprocess.py` - test state restoration on success, argparse failure and unexpected exception. Commit the two-repository A/B/A cache-isolation test in one worker, including both actual cached git_dir/toplevel consumers. Add direct executable launches from an external cwd for all three scripts, asserting executable mode, shebang startup, status and channels. Use binary guards where required.
5. `Makefile` - add a focused target selecting the exact migrated cases and adapter tests. Preserve flow-provenance-test and existing declared consumer targets.
6. `docs/measurements/issue-2042-cli-inprocess.md` - record exact node IDs, worker/environment budget, matched timings, outer CLI launch counts per script, descendant Git/shell/pytest counts separately, and temporary-file creation counts. Use fixed single-worker runs for the batch and matching environments. Use a bounded process/file syscall trace if available, recording exec and file-create attempts separately from successful creations. Verify the extractor against a tiny known-launch/known-create case before trusting zeros. Report interpreter startup/bytecode policy and measurement overhead explicitly. Keep fixture preparation identical to attribute the reduction.
7. `docs/flow-runs/issue-2042.md` - approved plan, later approval identity, demonstrated lanes/readers and closing evidence.
8. `docs/flow-runs/issue-2042.as-read.md` - helper-owned issue snapshot already captured by start.

Scope - 8 files, approximately 250-400 added/changed lines, including measurement and plan records. Production script bytes remain outside the proposed edit set. Counter-model-receipt is retained as a real executable and is not part of this migrated batch.

Retained executable/process witnesses
- tests/test_negative_controls.py::test_pytest_catches_the_breakage_the_self_registration_cannot and all real child-execution, cleanup, signal, tracking and provenance runs.
- tests/test_helper_exit_line.py::test_counter_model_exit_reports_actual_status, test_counter_model_exit_follows_flushed_stdout, test_counter_model_exit_follows_an_exception, test_counter_model_exit_reports_a_stdout_flush_failure, plus its existing generic helper-footer population.
- The seven-node inherited-identity child-pytest witness in tests/test_counter_model_review.py, the writer-to-shell enrolment reader in scripts/flow-finish-gate.sh, and tests/test_counter_model_enrolment_answer.py.
- All absent/unverified and divergence/unknown Git cases in tests/test_flow_plan_record.py and tests/test_flow_plan_compliance.py, plus existing wrapper success cases.
- New explicit external-cwd direct executable witnesses for check-negative-controls.py, flow-plan-record.py and counter-model-receipt.py.
No subprocess footer assertion is moved into an adapter return value.

Negative controls and verification after approval
- Temporarily bypass expected_exit type validation in an isolated copy of the real source. The moved test_expected_exit_must_be_an_int must fail its UNRESOLVED/diagnostic assertions, then pass against clean source.
- Temporarily move a real footer from stderr to stdout in an isolated script copy. The subprocess channel witness must fail while a corresponding in-process parser call stays green. Restore and prove clean green.
- Assert mutant preconditions and keep committed negative-control test cases for the adapter/seam claims.
- Before/after measure the same 20 collected nodes. Retained start subprocesses and descendant Git launches are reported separately.
- Focused tests, lint/type checks, make verify, CI-strict negative-controls and make mutation-probe. Heavy review/full-suite/strict runs await your explicit GO and >=30 GB free, max two concurrent, umask 022. Only this run's proven scratch paths will be cleaned.

Risks and plan challenge
Fresh loading must restore import state after exceptions and avoid stale repository caches. Executable tests must distinguish startup failures from parser behavior. Some malformed schema paths may still perform descendant Git or fixture writes, so only outer CLI savings are predicted until measured. No material concern with the bounded approach found. If profiling suggests counter-model source edits, bring that scope change back with attribution consequences.

Lanes for this change
Checkout - will test fixture main repositories and linked worktrees in the adapter isolation case.
Harness - live Codex flow is exercised here; Claude install and generated Codex install behavior are not covered by this test-only change.
Driver - /flow:auto exercised by this run; delegated-driver behavior not applicable to test adapter.
Coordination - without Kyle in focused fixture tests; live Kyle coordination not covered.
CI provider - live Woodpecker via normal CI after implementation; GitHub Actions and none-recorded routing not applicable.
Project state - will test fixture repositories with/without plan records and lane adoption.
Toolchain version - will test this host and normal pinned CI; no extra interpreter matrix.
Clone shape - full fixture clones exercised; shallow/filter shapes retained in existing provenance tests.
Run location - will test CPP root and external cwd direct executable launches.
Gate target - CPP target exercised; consumer interpreter/PATH routing not applicable.
Wave role state - not applicable to parser/schema changes.
CI shape identity - non-root local exercised; root pinned-image shape requires separate GO and is not claimed.
Source permissions - ordinary umask 022 exercised; umask 000 shape not covered by batch.
Home/temp paths - ordinary paths exercised; private HOME/symlink TMPDIR remain subprocess-only and not covered by migrated set.
Tool discovery - host PATH with existing guards; minimal runtime PATH not covered by batch.
CI environment - local CI unset and normal CI=true run; no extra full-suite shape invocation assumed.

Reader: pytest reads the real adapter results and exact script stdout/stderr, tested directly.
Reader: external shell/process callers read executable status and footer channels, tested by real direct launches.
Reader: flow-provenance-test reads the modified wrapper module, run through its existing target.
Reader: strict control gate, census and verify-coverage consume existing executable/consumer surfaces, retained and exercised.
Reader: reviewer reads measurement counts/times, validated against a known-launch/create trace sample.
Reader: plan compliance reads the approved plan and actual changed file names through existing plan helpers.

Please rule on Section C. No implementation or heavy run has begun.


### Lanes for this change

| Lane | Answer | How |
|---|---|---|
| Checkout | will test | main checkout / linked worktree |
| Harness | not covered | Claude install / Codex install |
| Driver | not applicable | test adapter |
| Coordination | not covered | live Kyle |
| CI provider | not covered | provider routing |
| Project state | will test | a repository that has adopted a feature's file or record / one that has not |
| Toolchain version | not covered | version matrix |
| Clone shape | not covered | shallow shapes retained |
| Run location | will test | invoked from the CPP root / from another directory |
| Gate target | not applicable | test adapter |
| Wave role state | not applicable | test adapter |
| CI shape identity | not covered | root shape |
| Source permissions | not covered | umask matrix |
| Home and temporary paths | not covered | TMPDIR changes excluded |
| Tool discovery | not covered | PATH matrix |
| CI environment | not covered | CI matrix |

Orchestrator conditions from outbox rev 3
Both negative controls committed, run schema mutant against original test too. Deliberately leaked argv/cwd/env/modules must red restoration tests. Freeze 20 nodes and report median of 3 single-worker runs. Heavy runs await GO and Claude review. Proceed on current model.
