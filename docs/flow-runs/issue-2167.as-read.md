<!-- flow-run n=1 id=8f75abd23b4d44e1a751ea845ddc5686 -->
## Run 1 - issue #2167 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2167
- Read at:      2026-12-20T16:52:36Z
- updatedAt:    2026-12-20T16:48:29Z   (context only - moves on comments and labels)
- Body digest:  27736f13ed7e8911873985ec37e73596cf4edf8995549aa90058a76ed0375e78   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 6088 of 6088 (cap 16384)

### Body as read
Tier: 2

## Outcome

Extend `#2136`'s review circuit breakers so (1) late-pass paperwork and test-polish findings stop forcing `6–10` full-scope review passes per PR, and (2) the monthly Nit Store rollover does not re-inflate deferred out-of-scope `MEDIUM`s back into a burst of low-ROI GitHub issues.

Measured post-`#2136` baseline (`2026-12-17..20`, 6 merged PRs): review-spawned follow-up issues fell from `1.83/PR` to `0.67/PR` (`0` across 5 of 6 PRs), **but** review pass counts averaged `6.7` passes/PR (`4, 10, 7, 10, 2, 7`), and `docs/agents/nit-store-rollover.md:20` still mandates converting every deferred `MEDIUM` in Nit Store `#1957` (`212` comments, `+31` in 3 days) back into a `filed` issue at month-end.

Three aligned contract/procedure guarantees must hold:

1. **Non-defect kind ceiling (`MEDIUM` max):** Findings of kind `plan-bookkeeping`, `simplification`, or `test-adequacy` that do not hide a reproducible 0-abnormal-precondition defect in shipped production behaviour are capped at `MEDIUM` (never `CRITICAL`/`HIGH`). Under the Pass-2 stop rule, they never force a Pass `N+1` fix-and-re-review cycle on already-passing code.
2. **Read-only counter-referee before mutating `HEAD` on Pass `>= 2`:** In `/flow:auto` (and delegated `*/auto` drivers), when Pass `>= 2` returns a reviewer-rated `CRITICAL`/`HIGH` that appears to require `>= 2` abnormal preconditions, fall under a standing exclusion, or breach the non-defect kind ceiling above, the agent runs a single read-only second counter-model check (`/claude:ask`, `/codex:ask`, or `/agy:ask`) to adjudicate downgrade/rejection **before** editing files — preserving the reviewed `HEAD` and receipt binding when the `HIGH` is over-graded.
3. **Proportional-prevention monthly Nit Store rollover (`docs/agents/nit-store-rollover.md`):** Reconcile `docs/agents/nit-store-rollover.md:20` with `docs/agents/issue-contract.md:202` (`#2136`) so `CRITICAL`/`HIGH` findings and any live correctness, security, or data-loss defects remain mandatory `filed`, while single-precondition out-of-scope `MEDIUM`s routed to the Nit Store apply proportional prevention (`declined` with a 1-line rationale when non-recurring/low-ROI, or grouped into **at most one** bundled issue per file/subsystem when `filed`).

## Constraints

- **Preserve `#2137` full-scope final-head merge evidence and 0-precondition `HIGH` detection:** Do not weaken `#2137` (delta `--since` bases remain ineligible as `scope=full` merge evidence) and do not cap `correctness` or `security` findings, or a `test-adequacy` finding that demonstrates an actual broken production path under supported inputs.
- **Single canonical rule text & word budgets:** Keep the canonical severity/triage rules in `docs/agents/issue-contract.md` and `docs/agents/nit-store-rollover.md`, referencing them concisely from runner `REVIEW_POLICY` strings and `auto.md` procedures so `.claude/command-word-budgets.tsv` and paired runner manifests/generated skills remain in parity.
- **ADR 0009 reversal triggers committed beside the two-sided rules:**
  - *Non-defect kind ceiling trigger:* Commit an explicit reversal trigger beside the ceiling in `docs/agents/issue-contract.md` (e.g., if `review-yield-report.py` or post-merge bug `Origin:` tracking records `>= 2` escaped production regressions in a month whose root cause was a `test-adequacy` finding downgraded under this ceiling, lift `test-adequacy` out of the ceiling while retaining `plan-bookkeeping` and `simplification`).
  - *Rollover `MEDIUM` disposition trigger:* Owner continues to review the full monthly rollover disposition table before Nit Store closure (`docs/agents/nit-store-rollover.md` Step 2), so any `declined` `MEDIUM` remains explicitly auditable before close.
  - *(Note: test/doc-only tail-commit delta merge evidence remains intentionally out of scope here to avoid oscillating on `#2137` / `#1924`; revisit only if post-delivery pass counts still average `> 4` passes/PR.)*

## Acceptance

- `docs/agents/issue-contract.md` defines the `MEDIUM` severity ceiling for `plan-bookkeeping`, `simplification`, and non-defect `test-adequacy` findings (with its ADR 0009 reversal trigger) and states the Pass `>= 2` read-only second-opinion referee step prior to `HEAD`-mutating fixes on contested `HIGH`s.
- `REVIEW_POLICY` across `scripts/codex-review-run.sh`, `lib/{claude,agy,qwen}_run.py` (+ `*.MANIFEST.sha256`), and `scripts/copilot-run.py` carries the non-defect `MEDIUM` ceiling consistently, and `.claude/commands/flow/auto.md` + `templates/delegated-driver-core.md` (+ rendered drivers and synced `codex`, `antigravity`, and `qwen` skill packages) incorporate the Pass `>= 2` referee-before-edit step.
- `docs/agents/nit-store-rollover.md` replaces the blanket `"medium severity or higher ... is always filed"` rule with mandatory `filed` for `HIGH`+ / live correctness, security, or data-loss defects and proportional-prevention (`declined` or max-1-issue-per-subsystem `filed` bundling) for deferred single-precondition `MEDIUM`s.
- Regression tests (pre-fix red -> post-fix green) verify `REVIEW_POLICY` parity across all runners, `nit-store-rollover.md` / `issue-contract.md` alignment, command word budgets, and generated skill parity controls.

## Proposed approach (revisable)

1. Update `### Severity rubric` and `### Triage` in `docs/agents/issue-contract.md` (adding the 1-sentence non-defect kind cap + ADR 0009 trigger, and the Pass `>= 2` counter-referee-before-edit guidance).
2. Add the concise kind-ceiling clause to `REVIEW_POLICY` in `scripts/codex-review-run.sh`, `lib/{claude,agy,qwen}_run.py`, and `scripts/copilot-run.py`, refresh `lib/*_run.MANIFEST.sha256`, update `.claude/commands/flow/auto.md` and `templates/delegated-driver-core.md`, and run `delegated-core-vendor.py`, `codex-skill-sync.py`, `antigravity-skill-sync.py`, and `qwen-skill-sync.py` (+ baseline attribution if required).
3. Update Step 1 of `docs/agents/nit-store-rollover.md` and any routing assertions in `tests/test_nit_store_routing.py` / `tests/test_delegated_nit_store_routing.py`.


<!-- end of body -->
