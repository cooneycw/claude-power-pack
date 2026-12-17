# Flow run record - issue #2136

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=95bd7e58b5ce475585c1467568ad277c -->
## Run 1

- Run-id:            95bd7e58b5ce475585c1467568ad277c
- Run-start:         b3efbc088cbd94b52480c20f4fba0bb9d04c6686
- Issue:             #2136
- Base SHA:          b3efbc088cbd94b52480c20f4fba0bb9d04c6686
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          pr-steward (msg 68405, comment on #2136) and the Kyle master, rev 3 plan with option A, relayed by the fleet orchestrator (kyle-cli-helper_v4)
- Recorded at:       2026-12-17T03:24:30Z

### Section B evidence
none - at the base, scripts/codex-review-run.sh tells the reviewer "Never withhold a finding for being out of scope", no review prompt carries threat-model exclusions or a severity rubric, there is no --since delta mode, and /flow:auto allows one re-review then asks the approver per pass. Option B (writer-side delta refusal) is filed as #2137.

### Section C - the approved plan
1. `docs/agents/issue-contract.md` - new canonical section "Review triage and deferral": exclusions a/b/c bounded by the same-trust-principal test; the severity rubric; trust-boundary crossings never excluded or self-rejected; self-service rejection (never for reviewer-rated CRITICAL/HIGH), with every rejection persisted; the Pass-2 rules (full tree in scope, regression = any behaviour change, Pass-1 CRITICAL/HIGH verdicts, a security-predicate change gets a full pass); the receipt-binding final pass (full scope at the final head; its MEDIUM/LOW go to deferral unless they are fix regressions); a delta receipt is never merge evidence; deferral routing (LOW mints nothing, out-of-scope MEDIUM goes to the Nit Store, at most one bundled issue per file/subsystem)
2. `scripts/codex-review-run.sh` - shared REVIEW_POLICY block (exclusions, rubric, preserve-clause); drop "Never withhold"; --since SHA and --prior-findings FILE with refusals (exit 2: invalid ref, non-commit, non-ancestor, merge or default-branch commit in range, unreadable findings); under --since, the delta framing, CODEX_REVIEW_DELTA, and CODEX_REVIEW_SCOPE relayed as unverified
3. `lib/claude_run.py` - REVIEW_POLICY block in REVIEW_SCHEMA
4. `lib/agy_run.py` - REVIEW_POLICY block in REVIEW_FORMAT
5. `lib/qwen_run.py` - REVIEW_POLICY block in REVIEW_FORMAT
6. `lib/claude_run.MANIFEST.sha256` - refreshed digest
7. `lib/agy_run.MANIFEST.sha256` - refreshed digest
8. `lib/qwen_run.MANIFEST.sha256` - refreshed digest
9. `scripts/copilot-run.py` - REVIEW_POLICY block in the code-review prompt
10. `.claude/commands/flow/auto.md` - Step 5 1c: self-service rejection with its limits, the Pass-2 / final-pass rules and deferral routing, as links to the canonical section
11. `.claude/commands/codex/auto.md` - same triage, pass and deferral clauses
12. `.claude/commands/qwen/auto.md` - same
13. `.claude/commands/gemma/auto.md` - same
14. `.claude/commands/copilot/auto.md` - same
15. `.claude/commands/codex/code_review.md` - --since / --prior-findings usage, and Step 4 deferral routing
16. `.claude/command-word-budgets.tsv` - caps raised only as far as needed, with a #2136 justification line
17. `tests/test_review_circuit_breakers.py` - new: policy-block parity across the 5 copies (preserve-clause included), "Never withhold" absent, --since refusals and acceptance, the delta never relayed as full scope, doc clauses and links, fixture inventory and expected.json schema
18. `tests/fixtures/review-circuit-breakers/` - fixture repos/diffs with expected.json: a/b/c suppress, real and dressed; the trust-boundary symlink; rubric real; scope expansion; Pass-2 regression, pre-existing HIGH outside the delta, unchanged-caller interaction, LOW outside the delta
19. `docs/measurements/review-circuit-breakers-2136.md` - live runs: new prompt 3x per must-report fixture and 1x per suppress fixture, old prompt 1x per fixture; a pass/fail table and the triage table
20. `docs/measurements/review-circuit-breakers-2136/` - raw review transcripts
21. `antigravity/` - regenerated packaged skills, if the sources change
22. `qwen/` - regenerated packaged skills, if the sources change
23. `docs/scripts/codex-review-run.md` - --since and --prior-findings in the per-script record

Scope: large (prompt and procedure surfaces only). Risks:
- An exclusion hides a real defect. Closed by the must-report fixtures, 3 runs each with a hard stop, and the preserve-clause guarded by parity.
- A delta receipt passes as merge evidence. Option A plus the canonical rule; the writer-side refusal is #2137.
- Word budgets at cap. Trimmed text replaces the old; any raise is justified in the TSV.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree |
| Harness | will test - codex install (the host Codex reviewer, live); claude install not covered beyond prompt-text parity (Claude, AGY, Qwen and Copilot runner models not measured) |
| Driver | will test - /flow:auto and delegated drivers by doc-clause tests only; no delegated run |
| Coordination | not applicable - no lock or coordination change |
| CI provider | not covered - local checks only until PR CI |
| Project state | not applicable - no adopted file or record; fixture repos with and without merged-in default-branch commits are the case table |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | will test - a full clone with all refs; depth-1 and depth-1 with filter=tree:0 not covered (--since needs the pass-1 head locally, else refused) |
| Run location | will test - invoked from the CPP root; from another directory not covered |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - no mode handling |
| Home and temporary paths | will test - transcripts outside the checkout; private fixture dirs |
| Tool discovery | will test - host PATH codex; a missing codex stays the existing unavailable path |
| CI environment | not covered - local checks only until PR CI |
