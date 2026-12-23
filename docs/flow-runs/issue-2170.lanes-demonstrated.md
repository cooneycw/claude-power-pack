# Issue #2170 - lanes demonstrated

<!-- lanes-demonstrated run=8845ad95f8d84fb8bcaab7db4ea41213 plan=73ec92fa48779b9af7c1f9e680c62e230a1414b42c1faa33ace12c36a34de951 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree: targeted pytest (985 passed) and the slotted final gate `FLOW_FINISH_GATE: ok` on e84546a7; fixture-built temporary repositories throughout `tests/test_counter_model_review.py` |
| Harness | passed | Claude install via canonical scripts; Codex mirrors rebuilt with `make codex-skills` (80 skills current) and `tests/test_antigravity_codex_parity.py` 37 passed |
| CI provider | not run | Woodpecker PR CI on PR #2201 has not reported at the time of writing; that run is this lane's evidence |
| Project state | passed | `test_receipt_path_component_defect_reads_unknown_in_the_python_tool` and `test_enrolment_only_reads_unknown_for_every_receipt_path_component_defect` (3x3 matrix, both tools); `test_absent_receipt_path_component_still_reads_not_enrolled` and `test_enrolment_only_still_reads_not_enrolled_when_a_component_is_absent` |
| Toolchain version | not run | only half demonstrated so far: the host-installed versions (ruff, mypy, pytest and the final gate) passed; the CI-pinned uv and Python half is Woodpecker PR CI on #2201, not yet green, so the lane is not claimed (Codex pass 5, ruled by the wave orchestrator) |
| Run location | passed | local gate from the CPP root; tests invoke the helper with `--dir` and `--root` pointing at fixture repositories in other directories (e.g. `test_a_literal_receipts_suffix_with_an_earlier_dotdot_is_refused`) |
| Source permissions | passed | mode-000 component fixtures ran as uid 1000 (not root), restored on teardown: the unsearchable column of the 3x3 matrix in both tools; `test_writer_refuses_cleanly_when_a_component_cannot_be_created` |
| CI environment | not run | CI unset locally (covered above); CI=true is Woodpecker PR CI on #2201, not yet reported |
