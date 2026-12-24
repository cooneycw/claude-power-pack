# Flow run record - issue #2211

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=c530be69434d40df939b333908476795 -->
## Run 1

- Run-id:            c530be69434d40df939b333908476795
- Run-start:         10410bc8907456da5502a6e5175b0c2460bfe8bc
- Issue:             #2211
- Base SHA:          10410bc8907456da5502a6e5175b0c2460bfe8bc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          wave orchestrator "Claude Power Pack update" (claude-complete wave, authority-model orchestrator-only), mailbox rev 51 GATE GO-WITH-CONDITIONS
- Recorded at:       2026-12-23T21:20:31Z

### Section B evidence
- Commits since 2026-12-23T12:10:01Z touching lib/claude_run.py, lib/agy_run.py or tests/test_claude_run.py: 10410bc8 (#2205, rate_limit fields) and 083b2212 (#2214, agy trusted versions). Neither touches source_fingerprint.
- Merged PRs since filing: 2219, 2218, 2217, 2216, 2215, 2214, 2210, 2207, 2203, 2201, 2199. None changes the fingerprint.
- Duplicate or superseding issues: #2196, the agy-run twin. It is open and NOT folded (gate ruling: its test file overlaps worker-01's #2189). No others.
- Sibling worktrees on this host: #2189 commit 47ea4022 rewrites tests/test_agy_run.py, not these paths. #2148, #2191 and #2194 carry only origin/main merges.
- Measured in a scratch 3-worktree repository: a sibling's commit, push -u, fetch and gc change refs/, packed-refs, logs/, config (branch.<sib>.*), info/refs, objects and worktrees/<sib>. The sibling's gc also packs this worktree's own loose branch ref and rewrites this worktree's own logs/HEAD.

### Section C - the approved plan
1. `lib/claude_run.py` - source_fingerprint changes:
   - drop the global for-each-ref
   - bind HEAD's symbolic name and its value
   - bind this worktree's own git-dir state minus logs, splitting per-worktree from shared files with git's common-path list in the main-checkout layout
   - bind the shared security subset: config filtered of branch.<other>.* only, hooks, info minus refs/packs, alternates, description, branches, remotes
   - release everything else through a named module-level constant with a one-line reason per entry
   - layer-4 docstring states the narrowed claim
2. `lib/claude_run.MANIFEST.sha256` - recomputed hash line.
3. `tests/test_claude_run.py` - new tests:
   - T1: a sibling's commit, push -u config, fetch-shaped ref update and gc during the run are accepted; red on 10410bc8
   - T2, still refused: own tracked file, own branch moved by update-ref from the sibling, own index, hooks/pre-commit, a non-branch config key set by the sibling
   - T3: main-checkout layout, both directions
   - a dotted branch name in the config filter
   - a pin of the released-set constant
4. `docs/scripts/claude-run.md` - the Observation paragraph states what is bound and what is released, that an escaped child writing an unrelated ref or a reflog is no longer detected, and why that is acceptable.
5. `controls/antigravity-skill-build/codex-baseline.json` - re-derived with attribute-input-delta.py, from a fresh 0022 clone at PR time, queued after #2221, #2148 and #2209.

Scope: 5 files, about +260/-45 lines.
Risks:
- This narrows a security observation layer. Mitigated by the bound shared subset and the documented claim; the Codex review is binding and the agy review advisory.
- Misclassifying per-worktree vs shared files in the main-checkout layout (T3 covers both layouts).
- Branch names containing dots in the config filter (tested).
### Lanes for this change

| Lane | Status | Values / notes |
|---|---|---|
| Checkout | will test | main checkout / linked worktree: T1 and T2 use a linked worktree with a linked sibling; T3 uses the main checkout with a linked sibling, in both directions |
| Harness | will test | Claude install: a live `scripts/claude-run.py code-review` of this branch, run from this linked worktree while sibling workers are active. Codex install is not covered: the mirror bytes are checked by baseline re-derivation and parity, and the mirror is not executed as a runner |
| Driver | not applicable | the runner behaves the same under every driver; no driver logic changed |
| Coordination | not applicable | no coordination logic changed |
| CI provider | not applicable | no CI provider logic changed |
| Project state | not applicable | no adopted-file or record detection changed |
| Toolchain version | not covered | host git and the CI image's git only; no git-version matrix |
| Clone shape | not covered | tests build full-history temporary repositories; `shallow` is in the released set and is not exercised |
| Run location | not applicable | the runner takes `--root`; cwd handling is unchanged |
| Gate target | not applicable | no consumer-toolchain logic changed |
| Wave role state | not applicable | no wave registry logic changed |
| CI shape identity | will test | non-root local / real uid 0 pinned image: local targeted tests and the slotted gate run as non-root; PR CI runs the same tests as root in the pinned image |
| Source permissions | not applicable | no permission-sensitive logic changed; the baseline is derived under umask 022 per the wave rule |
| Home and temporary paths | not applicable | HOME and TMPDIR handling is unchanged; the pre-launch TMPDIR-in-git-metadata refusal is untouched |
| Tool discovery | not applicable | claude resolution is unchanged |
| CI environment | not applicable | no CI-env-dependent behaviour changed |

Readers:
- _judge's before/after comparison, through the real run() with the fake claude
- operators reading the refusal text, which is unchanged
- check-negative-controls on controls/claude-run
- the Codex mirrors, through parity tests
- docs/scripts/claude-run.md readers
