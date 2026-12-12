# Flow run record - issue #2023

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=daec686be3ea413f8ea6f133cb97eb90 -->
## Run 1

- Run-id:            daec686be3ea413f8ea6f133cb97eb90
- Run-start:         7cf22cfb3565b7d5a20aac8ece3203ad83674d01
- Issue:             #2023
- Base SHA:          7cf22cfb3565b7d5a20aac8ece3203ad83674d01
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          cicd wave orchestrator (authority-model orchestrator-only, policy rev 1), mailbox rev 9 GATE GO-WITH-CONDITIONS
- Recorded at:       2026-12-12T02:34:20Z

### Section B evidence
Commits since 2026-12-06T21:53:24Z: 7cf22cfb (#2044, agy native probe gate; not these commands); none touching .claude/commands/agy, scripts/agy-run*, lib/agy*.
Merged PRs: #2044, #2037, #2031, #2029 - none deliver /agy:*.
Duplicate/superseding: #1993 (closed into #1893), #1893 (open, parked; older agy:ask receipt scope), #1886 and #1929 (open; runtime-evidence order), #2034 (open; trust-parity ruling 2026-12-10), #2038 (draft copilot pair, shape reference). Sibling worktrees: none with unpushed commits on these paths.
Measured (agy 1.5.29): headless stream-json has no model field; --mode plan is cancelled by --disable-slash-commands; the deny rules are documented as denied in headless.

### Section C - the approved plan
Ship /agy:ask and /agy:code_review as model-unattested second opinions that refuse receipts; Refs #2023. Conditions per orchestrator rev 9.
1. `.claude/commands/agy/ask.md` - new /agy:ask command document
2. `.claude/commands/agy/code_review.md` - new /agy:code_review command document
3. `scripts/agy-run.py` - new runner CLI (ask, code-review, validate; refuses --receipt)
4. `lib/agy_run.py` - new runner library (version pin, allowlist env, read-only snapshot, deny settings, sandbox, permission_mode assertion, before/after check, packet)
5. `tests/test_agy_run.py` - new focused tests with a fake agy
6. `controls/agy-run/control.json` - new negative control with layer-removed, env, version, permission-mode and receipt cases
7. `docs/measurements/agy-run/2026-12-12-live.md` - live evidence (max 5 quota calls)
8. `docs/scripts/agy-run.md` - new runner reference with disclosures
9. `docs/commands-reference.md` - /agy:* rows
10. `docs/scripts.md` - agy-run row
11. `.claude/command-word-budgets.tsv` - budgets for agy/ask, agy/code_review
12. `.claude/verify-coverage.json` - register agy-run-check
13. `Makefile` - agy-run-check target
14. `controls/census.md` - census row for controls/agy-run
15. `scripts/codex-skill-sync.py` - add agy to UNPACKAGED_FAMILIES
16. `CHANGELOG.md` - Unreleased entry
Scope: ~16 files, ~900-1200 lines. Tier 3.
Risks: deny-rule syntax unmeasured (measured first; stop if a write path stays open); not an OS read sandbox (trust parity); flags cancelling each other (asserted); snapshot logic duplicates unmerged #2038; agy keeps conversations under ~/.gemini; quota (5-call cap).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test: main checkout and linked worktree (snapshot taken from committed HEAD) |
| Harness | will test: Claude install; not covered: Codex install (agy family unpackaged by design, item 15) |
| Driver | not applicable |
| Coordination | not applicable |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | will refuse: agy other than 1.5.29 (red case); will test: absent agy -> unavailable |
| Clone shape | not applicable |
| Run location | will test: invoked from the cpp root and from another directory (--root names the repository) |
| Gate target | not applicable |
| Wave role state | not applicable |
