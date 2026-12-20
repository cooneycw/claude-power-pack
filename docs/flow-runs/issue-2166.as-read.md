<!-- flow-run n=1 id=b4840d545a074c1da63eb5ce74dc42f1 -->
## Run 1 - issue #2166 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2166
- Read at:      2026-12-20T16:51:45Z
- updatedAt:    2026-12-20T16:48:28Z   (context only - moves on comments and labels)
- Body digest:  49107e78963d0d29f978b170180f58e81034600c98f149874706a990b4aaedfb   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 6096 of 6096 (cap 16384)

### Body as read
Tier: 2
Origin: #1461

## Outcome

Counter-model review receipts and the monthly review-yield report produce accurate scope and disposition telemetry without burning extra review passes on false read-denial downgrades:

1. **Eliminate false `scope=unverified` read-denial downgrades on in-repo reads and probes:** Full-scope Codex reviews are no longer downgraded to `scope=unverified` when reviewer commands read repository source files, commit messages, or diffs that contain literal `"Permission denied"` / `"Operation not permitted"` text, or when an in-sandbox reviewer command intentionally exercises permission-error handling on non-repository paths — while genuine refused reads of repository paths under review still downgrade `full` to `unverified` (consolidating Nit Store `#1957` findings https://github.com/cooneycw/claude-power-pack/issues/1957#issuecomment-7793434974, https://github.com/cooneycw/claude-power-pack/issues/1957#issuecomment-7828960824, https://github.com/cooneycw/claude-power-pack/issues/1957#issuecomment-7857992979, and https://github.com/cooneycw/claude-power-pack/issues/1957#issuecomment-7866581594).
2. **Prevent zero/undercounted receipt disposition totals when parsed report findings exist:** `scripts/counter-model-receipt.py` (`write` and `validate`) refuses new `status=ran` receipts whose `accepted + rejected + deferred` sum is smaller than the selected report's parsed `counts_by_kind` total (preventing `0/0/0` disposition records alongside non-empty reports, as occurred on `#2146` in `docs/measurements/counter-model/2026-12-20T130833Z-issue-2146.json`; `Origin: #1865`).
3. **Deduplicate cumulative Antigravity (`agy`) receipts in `scripts/review-yield-report.py`:** `select_runs()` recognises `agy_conversation_id` alongside `session_id` and `thread_id` (`Origin: #2115`) so multi-receipt AGY branches (such as `#2136`'s `2026-12-17T114602Z-issue-2136.json` and `2026-12-17T123217Z-issue-2136.json`) select their latest cumulative snapshot instead of dropping out of review-yield totals as `UNKNOWN: ambiguous run identity`.

*(Note: December's `0/13` fix-PR `Origin:` / `Missed because:` capture gap remains tracked in #1877 and #1926, not duplicated here.)*

## Constraints

- **Preserve compound exit-0 read-denial detection (ADR 0009 / #1461 rationale at `scripts/counter-model-receipt.py:1412-1416`):** Do not simply skip `exit_code == 0` commands in `_mid_run_read_denials()`; a compound reviewer command such as `cat <denied-repo-file>; echo done` exits `0` while still failing to read part of the repository under review, and must still downgrade `full` to `unverified`.
- **Preserve historical receipt validation:** Existing committed receipts under `docs/measurements/counter-model/` (including `2026-12-20T130833Z-issue-2146.json`) are immutable historical records; tighten the `accepted + rejected + deferred >= sum(counts_by_kind)` invariant on newly written receipts (or version/timestamp-gate offline validation) without rewriting historical evidence files.
- **ADR 0008 negative controls:** Both instrument changes (`counter-model-receipt.py` and `review-yield-report.py`) require committed discriminating red/green cases.

## Acceptance

- **Read-denial discrimination (paired positive & negative controls):**
  - **GOOD (`scope=full` preserved):** Reviewer commands reading tracked files/commits/diffs containing `"Permission denied"` / `"Operation not permitted"` (e.g., `git log`, `sed`/`cat`/`rg` on `scripts/counter-model-receipt.py` or `scripts/codex-review-run.sh`), and exit-0 scratch probes exercising code-under-review EACCES handling without a refused repository read (`issuecomment-7857992979`), do **not** downgrade `scope=full` to `unverified`.
  - **BAD (`scope=unverified` downgrade preserved):** A genuine refused read of an unreadable path inside the reviewed checkout — including the compound exit-0 shape `cat <unreadable-repo-path>; echo done` — still counts as a read denial and downgrades `full` to `unverified`.
- **Disposition count invariant:**
  - `counter-model-receipt.py write` (and `validate` for new receipts) refuses a `status=ran` receipt when `counts_by_kind` parses `N > 0` findings in the selected report while `accepted + rejected + deferred < N` (e.g., `0/0/0` with `7` parsed findings), and accepts receipts where `accepted + rejected + deferred >= N`. Existing committed historical receipts continue to pass repository verification.
- **AGY review-yield deduplication:**
  - On a fixture (and current `main` receipts) containing multiple cumulative `runtime: "agy"` receipts on the same branch sharing `implementer_evidence.agy_conversation_id` (such as `#2136`), `scripts/review-yield-report.py` selects the latest timestamped receipt, increments `omitted`, and includes its `counts` in `Review yield:` rather than emitting `UNKNOWN: ambiguous run identity` — while two receipts on the same branch with *different* `agy_conversation_id` values sum independently, and missing/empty `agy_conversation_id` still reports `UNKNOWN: ambiguous run identity`.

## Proposed approach (revisable)

1. In `scripts/counter-model-receipt.py` (`_mid_run_read_denials` / `measured_review_labels`), replace bare substring matching across raw `aggregated_output.lower()` with diagnostic-shape and target attribution (for example, matching tool/shell error lines `<tool>: <path>: Permission denied` where `<path>` resolves inside or relative to the reviewed checkout rather than quoted source lines, diff hunks, commit logs, or synthetic outside-checkout EACCES unit probes — or capturing separate stderr/audit evidence in `codex-review-run.sh` if cleaner).
2. In `scripts/counter-model-receipt.py` (`cmd_write` and schema/cutoff-aware validation), enforce `sum(counts.values()) >= sum(selected_report_kind_counts)` whenever `counts_by_kind` is measured on the selected report.
3. In `scripts/review-yield-report.py:284` (`select_runs`), include `evidence.get("agy_conversation_id")` in implementer session identity extraction and add unit/control cases in `tests/test_review_yield_report.py`.


<!-- end of body -->
