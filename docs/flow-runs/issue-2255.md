# Flow run record - issue #2255

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=a56cc8c69c7449c5a70bc20a3b389cbc -->
## Run 1

- Run-id:            a56cc8c69c7449c5a70bc20a3b389cbc
- Run-start:         f9faf4698f8b8a6566a7219caee841671c24553c
- Issue:             #2255
- Base SHA:          f9faf469
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          wave orchestrator (claude-power-pack wave, authority model orchestrator-only), GATE: GO-WITH-CONDITIONS, mailbox rev 15, 2027-01-01T04:07:32-05:00
- Recorded at:       2027-01-01T09:10:00Z

### Section B evidence
Commits since filing (2026-12-31T23:05:37Z): f9faf469 only (#2254's document, helpers and fixtures; touches no runner path). Merged PRs: #2263. Duplicate or superseding issues inspected: #2253, #2254, #2256, #2257, #2258, #2259, #2260, #2261, #2262, #2063 - none supersede. Sibling worktrees: none with unpushed commits on the runner paths.

### Section C - the approved plan
1. `lib/glimmer_run.py` - the read-only runner library: GLIMMER_BASE_URL, loopback check, /v1/models preflight, snapshot and fingerprints imported from lib.claude_run, environment built from empty, stream validation, findings validation, glimmer-run/1 packet
2. `scripts/glimmer-run.py` - CLI with ask, code-review and validate; prompt on stdin; named refusals
3. `.claude/commands/glimmer/ask.md` - the /glimmer:ask command document
4. `.claude/commands/glimmer/code_review.md` - the /glimmer:code_review command document; advisory, no receipt
5. `tests/test_glimmer_run.py` - offline tests against the committed #2254 fixtures, a stub endpoint and a fake claude; the import-contract test for lib.claude_run
6. `controls/glimmer-run/control.json` - the negative control's declaration
7. `controls/glimmer-run/run-case.py` - runs one control case
8. `controls/glimmer-run/fake-claude.py.tmpl` - the fake child the cases use
9. `controls/glimmer-run/anchors/blind.py` - the constructed blind anchor with the write guard removed
10. `controls/glimmer-run/cases` - one case.fixture per case
11. `docs/scripts/glimmer-run.md` - reference for the script, including the dependency on lib/claude_run.py
12. `docs/measurements/glimmer/2027-01-01-runner-live.md` - the bounded live evidence, graded
13. `tests/fixtures/delegated-streams/glimmer-runner-live-request-log.jsonl` - scrubbed per-run log of the live batch
14. `scripts/codex-skill-sync.py` - add glimmer to UNPACKAGED_FAMILIES
15. `tests/test_codex_skill_sync.py` - add glimmer to the approved list
16. `controls/antigravity-skill-build/codex-baseline.json` - refresh four digests, in a later commit
17. `lib/antigravity_commands.py` - one FAMILY_UNAVAILABLE entry
18. `lib/qwen_commands.py` - one FAMILY_UNAVAILABLE entry
19. `.claude/command-word-budgets.tsv` - two lines
20. `.claude/verify-coverage.json` - one entry
21. `docs/scripts.md` - one bullet
22. `controls/census.md` - row 161
23. `tests/test_review_circuit_breakers.py` - add the runner's REVIEW_POLICY copy to the parity list

Scope: 13 new files or directories and 10 small edits; about 900 lines of library, 250 of CLI, 1200 of tests, 400 of control, 250 of documents.
Conditions of approval: import from lib.claude_run unchanged and edit nothing in it, with a test naming every imported function; nothing Claude-specific imported; glimmer added to the approved list citing the owner's direction and epic #2253, baseline refresh as a separate later commit; the refusal is named not-ready and graded stub-only; the non-loopback override is a flag only and is recorded in the packet; a per-run random token, confirmed live; refuse on a completed non-read tool and record attempted ones; API-error and thrashing shapes recognised before the model-id check; the packet states both read-only layers and their limit; the control fails when the guard is removed; the planted-environment test plants ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL and one more; at most 20 live runs in 45 minutes, each through the runner; nothing else taken from #2260; the command documents say the commands run from a CPP checkout only until #2259.
Risks: the generator line is byte-frozen and the baseline needs a two-commit order; a loopback URL is not proof of a local model; bandit may flag the preflight's HTTP call; the repo is public, so live evidence is scrubbed and the per-run secrets are grepped for before they are discarded.

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test - linked worktree and main checkout (tests build both) |
| Harness | not covered - Claude install only; the family is declared unavailable to Codex, AGY and Qwen |
| Driver | not applicable - no driver surface |
| Coordination | not applicable - no coordination path |
| CI provider | not applicable - nothing reads CI |
| Project state | not applicable - no adopted file involved |
| Toolchain version | not covered - Claude Code 2.1.358 only; a fake claude in CI |
| Clone shape | not covered - full clone only |
| Run location | will test - invoked from the CPP root and from another directory |
| Gate target | not applicable - no gate changes |
| Wave role state | not applicable - no registry changes |
| CI shape identity | not covered - non-root local only |
| Source permissions | not covered - ordinary umask only |
| Home and temporary paths | will test - private HOME (the child never sees the caller's HOME) |
| Tool discovery | will test - minimal runtime PATH holding only a staged fake claude, and the refusal when claude is absent |
| CI environment | not covered - CI unset locally |

### Readers
- Reader: `.claude/commands/glimmer/ask.md` and `code_review.md` (the script's flags and refusal lines)
- Reader: `tests/test_glimmer_run.py` and `controls/glimmer-run` (the packet and exit codes, as the real file)
- Reader: #2258's receipt adapter (the packet's provenance fields), not yet written
