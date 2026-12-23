# Flow run record - issue #2197

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=9776c550e2674dca9a7876f17b1b0f5e -->
## Run 1

- Run-id:            9776c550e2674dca9a7876f17b1b0f5e
- Run-start:         f507fa78c43878abd48c0857f97f93e140d5f26d
- Issue:             #2197 (one run that also closes #2198)
- Base SHA:          f507fa78c43878abd48c0857f97f93e140d5f26d
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete wave orchestrator (owner-delegated), GATE: GO-WITH-CONDITIONS #2197, mailbox rev 33
- Recorded at:       2026-12-23T05:44:21Z

### Section B evidence
Reproduced on f507fa78 with crafted receipts. Full scope accepts a forged tree_observation.default_ref and tree_observation.merge_base (#2197). Partial scope accepts a wrong reviewed_artifact.patch_sha256 and default_ref (#2198), and an observed merge_base that is a real ancestor but not the merge base (extra finding). Commits since filing touching the verifier: f507fa78 only. Merged PRs inspected: #2201, #2177, #2181, #2182, #2183, #2184, #2185, #2186, #2187, #2193 (none covers this). Duplicates: none (#2138 is delegated drivers; #2202 is separate test-strength work). Sibling worktrees: none with unpushed commits on the verifier.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - shared observation-identity check called from both scope paths (tree_observation.default_ref equals the authoritative default and reviewed_artifact.default_ref; tree_observation.merge_base equals the recomputed merge base); partial scope recomputes the canonical patch with the full path's legacy fallback and checks reviewed_artifact.default_ref; CI materialization adds partial (merge_base, target_head) pairs under the #2170 rc-1-only and cumulative-deadline rules
2. `tests/test_counter_model_schema_versions.py` - red-first matrix: each forged field alone per scope with the others true, preconditions asserted, genuine control on both scopes, delta (--since) partial case
3. `tests/test_counter_model_review.py` - red-first treeless partial clone: a partial receipt's patch recomputes only after prepare-default-ref --fetch
4. `controls/counter-model-required-review` - BAD cases: full receipt with a forged tree_observation.default_ref, partial receipt with a forged patch_sha256
5. `docs/scripts/counter-model-receipt.md` - both scopes verify every identity a receipt carries
6. `docs/agents/counter-model-evidence.md` - live-verification description updated for both scopes
7. `controls/antigravity-skill-build/codex-baseline.json` - re-derived with attribute-input-delta.py under umask 022 on the then-current main

Scope: 7 files, about 150 lines of code and 250 of tests. Tier 2, security class.
Risks: committed receipts recorded with an older canonical-diff form (the legacy fallback covers them; any census verdict change stops the run); CI treeless clone missing partial diff objects (materialization plus the treeless test); delta partial reviews (pinned by a test).

### Lanes for this change

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (this run: targeted pytest and the gate) and fixture-built temporary repositories; main checkout not run directly |
| Harness | will test | Claude install (canonical script) and Codex install via `make codex-skills` regenerating the flow-* skill script mirrors |
| Driver | not applicable | no driver command verb changes; the receipt verifier is driver-neutral |
| Coordination | not applicable | no Kyle path touched |
| CI provider | will test | Woodpecker PR CI runs counter-model-enrolment and negative-controls on this branch; GitHub Actions not exercised |
| Project state | will test | a repository that has adopted a feature's file or record (receipts directory with receipts) and one that has not (no receipts: stays not-enrolled, unchanged); within adopted, receipts with and without the optional tree_observation.default_ref / merge_base and reviewed_artifact.default_ref fields; absent fields stay unchecked, not refused |
| Toolchain version | will test | host-installed versions (local pytest and gate) and CI's pinned uv and Python (Woodpecker PR CI) |
| Clone shape | will test | full clone and depth-1 with filter=tree:0 (treeless partial clone test of the partial-pair materialization); depth-1 alone not covered |
| Run location | will test | invoked from the CPP root (gate) and with repo_root pointing at fixture repositories |
| Gate target | not applicable | CPP itself |
| Wave role state | not applicable | no wave registry or mailbox change |
| CI shape identity | not covered | no uid-dependent behaviour added; the pinned root image is exercised only by PR CI |
| Source permissions | not applicable | no file-mode handling changes |
| Home and temporary paths | not applicable | no HOME or TMPDIR handling changes |
| Tool discovery | not applicable | git is reached exactly as before |
| CI environment | not covered | no CI-variable-dependent branch added; PR CI is the CI=true run |
