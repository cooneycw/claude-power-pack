# Flow run record - issue #2170

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=8845ad95f8d84fb8bcaab7db4ea41213 -->
## Run 1

- Run-id:            8845ad95f8d84fb8bcaab7db4ea41213
- Run-start:         d5a2829681466db59f3367168edad74499ecbdd5
- Issue:             #2170
- Base SHA:          d5a2829681466db59f3367168edad74499ecbdd5
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          wave orchestrator (claude-complete, authority model orchestrator-only), GATE: GO-WITH-CONDITIONS mailbox rev 3, 2026-12-22T06:38:58-05:00
- Recorded at:       2026-12-22T11:40:00Z

### Section B evidence
commits since filing touching lane paths: 64b2b976 (#2166, prerequisite, merged).
merged PRs inspected: 2187 2186 2185 2184 2183 2182 2181 2180 2179 2178 2174 2172 2171.
duplicate/superseding issues: none (#2138 is origin, open for delegated-driver part).
Live reproduction on d5a28296: schema-1 diff-only receipt with fabricated tree_observation -> required_review_problems == [].
Retired PR B 1d43f682 unrecoverable (absent locally, absent on origin, GitHub 422); reimplementation from issue text ratified by orchestrator.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - pin tree_observation to schema 5; live tree_observation verification for every scope on non-archival paths; single dirfd-pinned receipt-directory walk (O_DIRECTORY|O_NOFOLLOW, macOS-safe) used by every receipt reader; single bounded receipt JSON loader; strict recorded_at calendar validation.
2. `scripts/flow-finish-gate.sh` - cm_enrolment_evaluate only: per-component walk of docs, docs/measurements, docs/measurements/counter-model; symlink/non-directory/unsearchable -> unknown; absent -> not-enrolled.
3. `tests/test_counter_model_schema_versions.py` - schema-1..4 fabricated tree_observation regression; archival records still pass.
4. `tests/test_counter_model_review.py` - validate --required / enrolment refusal, timestamp, bounded JSON, and 3x3 component matrix for the Python tool.
5. `tests/test_flow_finish_gate.py` - 3x3 component matrix for flow-finish-gate.sh --enrolment-only; absent still not-enrolled.
6. `tests/counter_model_fixtures.py` - shared fabricated-receipt and component-defect builders.
7. `controls/counter-model-required-review` - known-bad case: schema-1 diff-only fabricated tree_observation.
8. `controls/counter-model-enrolment` - known-unexaminable cases: symlinked and non-directory component.
9. `docs/scripts/counter-model-receipt.md` - only where this change makes it wrong.
10. `docs/scripts/flow-finish-gate.md` - only where this change makes it wrong.

Scope: up to 10 files; ~350-500 source lines, ~400 test lines. Tier understated in issue (label fixed in PR body only).

Risks: live non-full receipts whose observed head left local history now read unknown (intended fail-closed); dirfd reading across 7 call sites (guarded by the 643-receipt before/after census); security class needs Codex plus a non-agy second reviewer (agy unavailable until #2175).

Conditions (orchestrator): identical before/after validate --required census in PR body; finish-gate diff confined to cm_enrolment_evaluate; negative fixtures assert preconditions, EACCES skips under root; 3x3 matrix in both tools; bounded loader is the only receipt decoder (grep stated); no Linux-only O_PATH without fallback; mirrors via codex-skill-sync only; full gate under test-slot.sh.

### Lanes for this change

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (this run, targeted pytest + gate) and fixture-built temporary repositories; main checkout not run directly |
| Harness | will test | Claude install (canonical scripts) and Codex install via `make codex-skills` regenerating the flow-* skill script mirrors |
| Driver | not applicable | no driver command verbs change; the receipt checker is driver-neutral |
| Coordination | not applicable | no Kyle path touched |
| CI provider | will test | Woodpecker PR CI runs the enrolment gate on this branch; GitHub Actions not exercised |
| Project state | will test | a repository that has adopted a feature's file or record (receipts directory present, incl. defective symlink / non-directory / unsearchable components) and one that has not (absent must stay not-enrolled) |
| Toolchain version | will test | the host or container's installed versions (local pytest + gate) and CI's pinned uv and Python (Woodpecker PR CI) |
| Clone shape | not covered | live tree_observation checks need the observed head in history; shallow-clone behaviour stays the existing undecidable path and is not newly exercised |
| Run location | will test | invoked from the CPP root (local gate) and from another directory (tests invoke the helper with `--root`/`--dir` pointing at fixture repositories) |
| Gate target | not applicable | CPP itself |
| Wave role state | not applicable | no wave registry or mailbox change |
| CI shape identity | not covered | EACCES cases skip under uid 0, so the real-root CI image does not exercise unsearchable components; non-root local does |
| Source permissions | will test | unsearchable (mode 000) component directories in fixtures, restored on teardown |
| Home and temporary paths | not applicable | no HOME/TMPDIR handling changes |
| Tool discovery | not applicable | no new binaries |
| CI environment | will test | CI unset locally; CI=true on Woodpecker |
| Reader: `scripts/flow-finish-gate.sh` cm_enrolment_evaluate (reads the enrolment exit code + one line from `counter-model-receipt.py enrolment`; found via `git grep -n "enrolment --root"`) | tested against real output | `tests/test_flow_finish_gate.py` runs the real gate against the real helper over the 3x3 matrix |
| Reader: `controls/counter-model-required-review/run-case.py` and `controls/counter-model-enrolment` (score validate/enrolment verdicts; found via `ls controls/`) | tested against real output | new cases run through the existing control runners |
