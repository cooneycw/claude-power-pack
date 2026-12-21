# Verification for #2166

<!-- lanes-demonstrated run=b4840d545a074c1da63eb5ce74dc42f1 plan=768a6df71d8f4a4bca3510e04ed46c94b28ce4bfd51ccc6808649d4cfcabdc3f -->

## Evidence before the second review

The initial regression selection failed 24 cases on 071a1331 and passed
all 30 after the change. The first independent review examined 3388d2d0.
Its three Git diagnostics and three external utility examples reproduced
with real commands under LC_ALL=C. Against a67968bf, 11 of the expanded
29 checks failed. All 29 passed with the fix in 9614788d, including with
CI=true. The wider focused selection passed 54 cases.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | The linked worktree ran the suite. test_real_git_read_refusal uses a disposable main checkout with a tracked file and an untracked directory. |
| Harness | passed | make codex-skills regenerated the bundled helpers. cmp matched flow-auto and monthly-create helpers to the sources used by Claude. No live install was changed. |
| Driver | passed | test_content_and_external_probes_keep_full and test_disposition_floor_on_write_and_validate exercise command records and receipt writing. No live delegated implementation ran. |
| CI provider | passed | Woodpecker PR pipeline 4405 passed at 3278186e, including provider validation and image qualification. https://woodpecker.essent-ai.com/repos/1/pipeline/4405 |
| Project state | passed | test_pre_kind_schema5_receipt_still_validates and test_agy_independent_and_ambiguous_runs cover absent and present fields. The validator accepted 628 historical receipts after syncing main. |
| Toolchain version | passed | Host uv 0.12.5 and Python 3.11.16 ran the focused tests. The pinned provider image remains untested here. |
| Clone shape | passed | git rev-parse --is-shallow-repository returned false. Local qualification at 24e54d9b also passed the depth-1 and filtered clone checks. |
| Run location | passed | make test ran from the CPP root. test_real_git_read_refusal and test_disposition_floor_on_write_and_validate exercise the helpers from temporary checkouts. |
| Gate target | passed | The CPP pre-review gate at 24e54d9b passed 17,241 tests with 12 skips. Consumer installations were outside scope. |
| CI shape identity | passed | Local non-root qualification at 24e54d9b passed 330 tests with six skips in each clone. Root image status is unknown. |
| Source permissions | passed | test_real_compound_read_refusal and test_real_git_read_refusal verify mode 000 actually prevents access. The full suite used umask 022. |
| Home and temporary paths | passed | test_denied_read_checks_checkout_boundary pairs a checkout path with an external sibling, including quoted paths with spaces. |
| Tool discovery | passed | The host Git and shell ran the permission tests. No separate minimal PATH claim is made. |
| CI environment | passed | The 29 diagnostic tests passed locally and with CI=true. |
| Reader: Codex review runner | passed | test_real_git_read_refusal feeds actual Git diagnostics into measured_review_labels and checks the writer agrees. Its identity fixture isolates artifact binding. |
| Reader: finish gate | passed | test_disposition_floor_on_write_and_validate submits real writer output to validate. The CPP suite at 24e54d9b exercised enrolment. This branch still needs the final review receipt. |
| Reader: monthly report | passed | test_agy_latest_real_snapshot_contributes_once renders the committed #2136 pair. test_schema5_persists_selected_report_kinds renders newly written receipts. |

## Changes outside the approved file list

The generated helper bytes changed, so the attribution generator updated
15 entries in controls/antigravity-skill-build/codex-baseline.json relative to
main. All 404 historical members and other pinned metadata stayed unchanged.
The existing two-finding example in tests/test_claude_run.py now supplies
one accepted and one deferred decision and checks both values. Previously
both caller locations failed with zero dispositions for two findings.

## Third review cycle

The owner approved "Approve the fix and third AGY review" on 2026-12-21
after pass 2 found an in-checkout Bash cd refusal that the first fix dropped.
Native AGY conversation 47e927ab-9d2b-4b8f-bb7b-861b2f8744f6 reviewed d2dfa9da
and confirmed the earlier HIGH resolved. Both the writer and review-tree
reproduced the new MEDIUM. The additional cycle is explicitly authorized.

On 92f8c7f4 the expanded regression selection failed six cases and passed
15. With the correction, all 38 diagnostic checks passed locally and with
CI=true. Four real Bash cases verify absolute and relative paths inside
and outside the checkout, with mode 000 checked before observing exit-zero
compound commands. The writer and measurement agree in all four cases.
Offline validation accepted all 629 historical receipts. The main merge
preserved all seven upstream attribution changes and all 15 branch changes.
Generation then refreshed 14 helper/checksum entries from dd6dde42.
Full verification and local qualification at the third-review head follow
this checkpoint. CI provider evidence remains pending until push.

## Final verification

The final finish gate reported FLOW_FINISH_GATE: ok with 17,295 tests
passed and 12 skips, type checking across 673 files, and all negative
controls available. The clean pass-3 receipt is committed at 3278186e.
Local qualification passed both clone lanes at ceff8267. Provider pipeline
4405 passed at 3278186e. This final edit records evidence only.
