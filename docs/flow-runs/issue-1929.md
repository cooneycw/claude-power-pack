# Flow run record - issue #1929

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=3247f71cb0124c1eaf583ace0fb39fd4 -->
## Run 1

- Run-id:            3247f71cb0124c1eaf583ace0fb39fd4
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner-delegated Stage 1b GO (ADR 0014 generic-first order, prerequisite for #1886)

### Section B evidence
No commits or merged PRs on origin/main (25095073) extract a generic runtime-evidence adapter interface for counter-model receipts; lib/counter_model/ does not exist yet. No duplicate or superseding issue.

### Section C - the approved plan
1. `lib/counter_model/__init__.py` - export the minimal runtime-evidence adapter interface, registry, exceptions, and built-in Claude/Codex adapters.
2. `lib/counter_model/adapter.py` - define RuntimeEvidenceAdapter protocol, AdapterRequest, AdapterResult, EvidenceUnknown, EvidenceRefused, fail-closed AdapterRegistry (absent or unavailable adapter raises EvidenceUnknown, never success), and anti-fabrication verification requiring observed runtime artifacts (sources with sha256/bytes, non-empty models, no caller-supplied model claim).
3. `lib/counter_model/claude.py` - move the existing Claude runtime-evidence reader behind RuntimeEvidenceAdapter with zero behavior change.
4. `lib/counter_model/codex.py` - move the existing Codex runtime-evidence reader behind RuntimeEvidenceAdapter with zero behavior change.
5. `scripts/counter-model-receipt.py` - delegate Claude and Codex runtime-evidence selection/derivation and skipped-implementer derivation to lib/counter_model/ (preserving CLI flags, exit codes, error wording, and byte-identical receipts) and declare the negative control marker.
6. `tests/test_counter_model_adapter.py` - committed before/after byte-identical receipt parity tests for Claude and Codex (implementer, reviewer, skipped), absent/unavailable adapter -> UNKNOWN, and fabricated/unobserved identity refusal.
7. `controls/counter-model-adapter/control.json` - negative control registration proving fabricated/unobserved identity is refused and absent/unavailable adapter returns UNKNOWN, with a blind anchor that misses.
8. `controls/counter-model-adapter/run-case.py` - negative control driver executing good, fabricated-identity, and unavailable-adapter cases against the real gate.
9. `controls/counter-model-adapter/anchors/blind.py` - constructed blind anchor accepting fabricated identity and missing the refusal.
10. `controls/census.md` - update row 67 to reference controls/counter-model-adapter.
11. `tests/test_codex_skill_sync.py` - update minimal runtime bundle closure test for lib/counter_model/.
12. `controls/antigravity-skill-build/codex-baseline.json` - attribute Codex mirror input delta for newly bundled lib/counter_model/ modules.

Scope: minimal split-on-touch interface extraction only; scripts/counter-model-receipt.py stays un-split except for delegating the Claude/Codex adapter seam.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and main-checkout fixture repos in pytest/controls |
| Harness | not applicable | no command or skill prompt wording changes |
| Driver | will test | delegated drivers (Claude and Codex runtime-evidence adapter readers); /flow:auto not tested directly |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from the cpp root and from another directory (fixture temp repos outside checkout) |
| Gate target | not covered | full finish gate deferred until after counter-model review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | home-account redaction and fixture-owned temporary paths |
| Tool discovery | not applicable | no external tool discovery changed |
