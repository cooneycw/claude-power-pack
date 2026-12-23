# Flow run record - issue #2194

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=06a4779c9c5f4a558930b98c24e3596a -->
## Run 1

- Run-id:            06a4779c9c5f4a558930b98c24e3596a
- Run-start:         c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Issue:             #2194
- Base SHA:          c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator revision 32 GO-WITH-CONDITIONS
- Recorded at:       2026-12-23T00:56:54Z

### Section B evidence
Filed 2026-12-22T16:31:06Z. Since filing only c76d91ec / PR #2177 (#2175) merged on main, touching baseline attribution but neither the runner nor these tests. Inspected dbcc728a (#1980 qualification), eeafeb53 (#2174) and eb3809ea (#2147). Search for CODEX_HOME and qualification found #2194 and nit stores #1957, #1725, #864, no duplicate or superseder. All worktrees readable. #2199 a285f94b changes tests/test_codex_review_run.py for process exit, not qualification. Unpushed overlap on baseline only: #2188 668e573a/b24edd21 and #2192 50d0ead2. Will rebase after #2199 and respect #2170 -> #2192 -> #2188 -> #2194. No generated context block. Lane file fresh (38 days).
Runner lines 944-947 invoke CLI preflight, diff, qualification and then review_run. The login checks are at 323-334. Lines 865-871 route --qualify-only directly to qualification. A read-only order probe sourced the real main and preflight with fake CLI, diff, qualification and launch stages. Unset home, nonexistent home and empty auth.json all reached the qualification stub, then the launch sentinel (97). With no home, --qualify-only reached qualification once and returned 0. No real login used, suite or reviewer launched. Existing tests at 1274-1328 check refusal before Codex launch but do not observe qualification.

### Section C - the approved plan
1. `scripts/codex-review-run.sh` - factor out the three file checks and call them in review_preflight after CLI discovery, before collecting a diff or qualifying. Keep stderr wording and exit 3. The early check must never remove a caller-supplied DIFF_FILE. Repeat the same validation at the existing review_run boundary, with normal patch cleanup, to catch changes during qualification. Keep --qualify-only independent and do not copy or parse login contents early.
2. `tests/test_codex_review_run.py` - give extracted review_run stages the shared function just as they get review_effective_scope. Use a sourced main with a recording qualification stub and explicit negative preconditions for unset, missing directory and empty auth file. Require the exact diagnostic, status 3, no qualification or reviewer. Exercise --qualify-only without CODEX_HOME and a positive control proving qualification is observable. Keep existing real-entry refusal tests, add a post-qualification disappearance case.
3. `controls/antigravity-skill-build/codex-baseline.json` - DEFERRED until your explicit signal and lane expansion. The tracked baseline already names flow-auto/scripts/codex-review-run.sh. Rebuild flow-auto helper and SHA256SUMS with the generator, then re-derive affected attribution rows with the tool under umask 022 only when released. Never hand-merge. The two generated copies are ignored build outputs.
Scope two source and test files, 70-110 lines, plus generated attribution and evidence. Missing login now takes precedence over diff errors, as approved. Do not copy or parse login data in preflight. Nonempty malformed files remain the existing parser's responsibility. Rebase after #2199 merges.

### Lanes for this change

| Lane | Plan |
|---|---|
| Checkout | will test linked worktree and main checkout in temporary fixtures |
| Harness | will test Claude install helper source and Codex install bundle parity |
| Driver | not covered live, fixture reviewer only |
| Coordination | not applicable |
| CI provider | not applicable |
| Project state | will test a repository that has adopted a feature's file or record and one that has not (CPP identity present and absent) |
| Toolchain version | will test the host or container's installed versions |
| Clone shape | will test a full clone with all refs and shallow fixtures |
| Run location | will test invoked from the CPP root and from another directory |
| Gate target | will test CPP itself and a consumer with its own interpreter and PATH |
| Wave role state | not applicable |
| CI shape identity | will test non-root local, real uid 0 pinned image not covered |
| Source permissions | will test ordinary umask and unreadable fixture login |
| Home and temporary paths | will test private HOME and direct TMPDIR |
| Tool discovery | will test host PATH and minimal runtime PATH with stub Codex |
| CI environment | will test CI unset and CI=true |
| Reader: normal review callers | will test unavailable text, stderr and exit 3 before qualification |
| Reader: alternate reviewer | will test --qualify-only without login and no Codex execution |
| Reader: extracted review stages | will test scope and network stage fixtures using actual helper definitions |
| Reader: bundle and attribution | will test generated parity and later approved attribution |
