# Flow run record - issue #2167

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=8f75abd23b4d44e1a751ea845ddc5686 -->
## Run 1

- Run-id:            8f75abd23b4d44e1a751ea845ddc5686
- Run-start:         071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Issue:             #2167
- Base SHA:          071a13318c41245d3850bc94fe0b1d5c7d455b5b
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (explicit "approved" in this Codex session)
- Recorded at:       2026-12-20T16:55:32Z

### Section B evidence

Still needed. Git history globally and for the proposed paths has no commits since filing at 2026-12-20T16:48:29Z. The same-day merges #2162 (8e88d625, release) and #2164 (071a1331, checks before review) both predate filing. The prior rules in #2136 (8770aa8f, PR #2141) and #2137 (eb3809ea, PR #2147) address deferral and final review evidence. The rubric still lacks a ceiling by kind, triage permits an opinion without requiring it before edits, and nit-store-rollover.md lines 20-21 still mandate filing every MEDIUM.

Related issues checked include #2139 (measurement), #2138 (delegated review evidence), #2145 (AGY wave commands) and #2166 (read-denial and telemetry). None supersedes #2167. Local unpushed overlap includes #2138 A (8e692332, 69612a21), B (db563a84, db7cc83e), the original branch (60561c54, 7cb7ba2d and earlier passes) and #2145 (2f2877da, db04fb8e, 828d150c). Other overlapping checkouts include #2056, #2105, #2109, #2111 and the detached #2136 live-wt at aa6941dd. Recheck upstream before gating.

### Section C - the approved plan

1. `docs/agents/issue-contract.md` - Cap plan-bookkeeping, simplification and non-defect test-adequacy at MEDIUM. Leave correctness, security, data loss and demonstrated failures under ordinary supported inputs uncapped by kind. Remove test-adequacy from the ceiling if two or more production regressions in one month are traced to those downgrades. From Pass 2, require one read-only independent opinion before any edits for a disputed CRITICAL/HIGH involving two or more abnormal preconditions, a standing exclusion or the ceiling. Record the reason and decision, escalate unresolved disputes to the approver and preserve full review of the final commit.
2. `docs/agents/nit-store-rollover.md` - Always file HIGH/CRITICAL or live correctness, security or data-loss defects. For deferred out-of-scope MEDIUMs needing one abnormal condition, decline low-value one-offs with a one-line reason or file at most one bundled issue per file or subsystem. Have the owner review the whole table and reverse mistaken declines before closure.
3. `scripts/codex-review-run.sh` - Include the concise ceiling and production exception in the review prompt.
4. `lib/claude_run.py` - Match the Codex policy in Claude reviews.
5. `lib/claude_run.MANIFEST.sha256` - Refresh the Claude digest.
6. `lib/agy_run.py` - Match the policy in AGY reviews.
7. `lib/agy_run.MANIFEST.sha256` - Refresh the AGY digest.
8. `lib/qwen_run.py` - Match the policy in Qwen reviews.
9. `lib/qwen_run.MANIFEST.sha256` - Refresh the Qwen digest.
10. `scripts/copilot-run.py` - Match the policy in Copilot reviews.
11. `.claude/commands/flow/auto.md` - Invoke the contract's read-only referee before a disputed late-pass fix. Preserve the stop rule and final review.
12. `templates/delegated-driver-core.md` - Require the same decision before any delegated edit or re-prompt.
13. `.claude/commands/codex/auto.md` - Regenerate Codex instructions from the shared template.
14. `.claude/commands/qwen/auto.md` - Regenerate Qwen instructions from the shared template.
15. `.claude/commands/gemma/auto.md` - Regenerate Gemma instructions from the shared template.
16. `.claude/commands/copilot/auto.md` - Regenerate Copilot instructions from the shared template.
17. `.claude/commands/agy/auto.md` - Apply the same rule in the separate AGY review procedure before recording the result.
18. `tests/test_review_circuit_breakers.py` - Test the five matching prompts, protected defects, reversal threshold, all auto procedures, and generated Codex instructions. Include a mutation that removes the ceiling from every prompt.
19. `tests/test_nit_store_routing.py` - Check deferral against month-end filing, bundling, reasons, mandatory exceptions and owner review. Reject the old blanket rule.
20. `tests/test_antigravity_command_skills.py` - Check the actual generated AGY flow-auto instructions for the referee step.
21. `controls/antigravity-skill-build/codex-baseline.json` - Attribute observed generated changes to their sources while retaining historical reference values.

Scope: 21 tracked paths and roughly 200-350 lines, plus generated run evidence. Keep existing word limits by trimming nearby wording. Rebuild and check Codex, Antigravity and Qwen. Qwen's delegated command is in scope. Its native package currently excludes flow-auto in lib/qwen_commands.py and should keep that boundary.

Risks: downgrading a genuine regression based on its label, treating a read-only opinion as merge evidence, and a delegated retry editing files too early. Judge demonstrated behaviour first. Use a single read-only ask to adjudicate the disputed rating. If a serious finding stands, keep it blocking. Preserve the existing requirement for full-scope review at the final commit and refusal of delta-only evidence. Keep all decisions auditable.

### Lanes for this change

Reader search found REVIEW_POLICY in the prompt builders and parity tests, MANIFEST.sha256 in scripts/flow-helpers-install.sh, the rollover reference in monthly/review.md, and flow-auto in the skill builders and tests.

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree, main checkout not separately changed |
| Harness | will test - Claude install sources and Codex install build, plus Antigravity and Qwen packages. Live installs not covered |
| Driver | will test - /flow:auto and delegated drivers Codex, Qwen, Gemma, Copilot and AGY auto procedures through source and rendering tests. Live runs of each not covered |
| Coordination | not applicable - no Kyle or coordination changes |
| CI provider | will test - Woodpecker on PR and main. GitHub Actions and no-provider routes not covered |
| Project state | not applicable - no new project records or settings |
| Toolchain version | will test - the host or container's installed versions and CI's pinned uv and Python via gates |
| Clone shape | will test - a full clone with all refs locally. Shallow and filtered clones not separately covered |
| Run location | will test - invoked from the CPP root. Other directories not separately covered |
| Gate target | will test - CPP itself via make verify. External consumers not covered |
| Wave role state | not applicable - role handling unchanged |
| CI shape identity | will test - non-root local qualification. Root image not covered locally |
| Source permissions | will test - ordinary umask and umask 000 via Codex parity tests |
| Home and temporary paths | not applicable - no path handling changes |
| Tool discovery | will test - host PATH. Minimal PATH not separately covered |
| CI environment | will test - local and CI=true via Woodpecker |
| Reader: prompt builders | tested against real output - test_review_circuit_breakers.py checks policy text and prompt inclusion |
| Reader: live reviewers | not covered - text checks cannot establish grading behaviour across all models |
| Reader: runner installer | tested against real output - verify the three paired manifest digests using the real modules |
| Reader: Codex generator | tested against real output - test_review_circuit_breakers.py and make codex-skills-check |
| Reader: Antigravity generator | tested against real output - test_antigravity_command_skills.py and test_antigravity_codex_parity.py |
| Reader: Qwen generator | tested against real output - make qwen-skills-check and test_qwen_command_skills.py check supported inventory |
| Reader: monthly reviewer | not covered - test_nit_store_routing.py checks the procedure. A live rollover is outside this run |
| Reader: receipt validator | reader unchanged - no schema or scope change. Run existing delta-base regressions |

Run new assertions before changing the sources and verify they fail on the missing ceiling, missing referee and mandatory MEDIUM filing. Verify the fixes, run the existing budget, driver, generated package and negative controls, and run the full pre-review and finish gates. Do not change live Nit Store dispositions as part of this issue.
