# Flow run record - issue #2166

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=b4840d545a074c1da63eb5ce74dc42f1 -->
## Run 1

- Run-id:            b4840d545a074c1da63eb5ce74dc42f1
- Run-start:         071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Issue:             #2166
- Base SHA:          071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cooneycw (user reply "approved" in the Codex session)
- Recorded at:       2026-12-20T16:55:31Z

### Section B evidence
Filed December 20, 2026, at 16:48 UTC. No subsequent commits or merged PRs.
PRs #2162 and #2164 predate filing. Relevant earlier commits include eb3809ea,
ed311600, 7e6eaf24 and c8fa44fc. Reviewed #1461, #1864, #1865, #1925, #2115
and the four reported occurrences in Nit Store #1957. Three local #2138 worktrees
contain overlapping work, including commits fdaf1cee, 8e692332, 958afb44,
ffe39d99 and 7cb7ba2d. Their changes address separate review-record concerns.
#1877 and #1926 remain separate. Reproduced a source-text downgrade, #2146's
seven findings with zero decisions and #2136's two omitted AGY receipts.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - Identify genuine repository read failures using diagnostic structure and path context. Enforce disposition totals on new writes and cutoff-aware validation.
2. `scripts/review-yield-report.py` - Recognize AGY conversation identity when selecting cumulative records.
3. `tests/test_counter_model_review.py` - Replace the existing test that expects false downgrades and add paired genuine-denial, source, history, diff and scratch-probe cases.
4. `tests/test_counter_model_adapters.py` - Exercise undercounts, exact counts, cumulative overcounts, unknown findings and historical compatibility through the actual writer and validator.
5. `tests/test_review_yield_report.py` - Test matching, different, missing and empty AGY identities, including the committed #2136 records.
6. `docs/scripts/counter-model-receipt.md` - Document detection boundaries and historical validation compatibility.
7. `docs/scripts/review-yield-report.md` - Document AGY cumulative-record selection.

Scope: Tier 2, seven source and test/documentation files, approximately 250-400 changed lines, plus workflow-generated records.
Risks: Combined command output can make genuine errors difficult to distinguish from printed source. Preserve compound exit-zero detection and test both outcomes.
Use a validation cutoff for historical compatibility, with unconditional enforcement on new writes. Existing receipts remain immutable.
Preserve independent AGY conversations and explicitly report ambiguous identities.

### Lanes for this change

| Lane | Answer | Coverage |
|---|---|---|
| Checkout | will test | Linked worktree and temporary repository fixtures |
| Harness | will test | Claude install (source helpers) and Codex install (generated helpers) |
| Driver | will test | Recorded reviewer streams and real receipt commands. Live delegated drivers excluded |
| Coordination | not applicable | Not applicable to receipt interpretation |
| CI provider | will test | Woodpecker through normal repository CI |
| Project state | will test | Historical and current receipt formats, including missing identity fields (a repository that has adopted a feature's file or record and one that has not) |
| Toolchain version | will test | The host or container's installed versions and CI's pinned uv and Python |
| Clone shape | will test | A full clone with all refs. Shallow clones outside scope |
| Run location | will test | Invoked from the CPP root and from another directory (temporary fixture directories) |
| Gate target | will test | CPP itself. Separate consumer installations outside scope |
| Wave role state | not applicable | Not applicable to receipt interpretation |
| CI shape identity | will test | Local qualification. Root-image coverage reported separately |
| Source permissions | will test | Ordinary permissions and controlled denial cases |
| Home and temporary paths | will test | Repository paths and external scratch paths |
| Tool discovery | will test | Host tools. Minimal staged PATH outside scope |
| CI environment | will test | Local execution and repository CI |
| Reader: Codex review runner | tested against real output | Test actual scope measurement and receipt-writing agreement |
| Reader: finish gate | tested against real output | Exercise receipt validation and enrolment through repository checks |
| Reader: monthly report | tested against real output | Feed actual committed receipts and writer-produced records into the report |

The reader search identified `codex-review-run.sh`, `flow-finish-gate.sh` and the monthly creation command.
