# Flow run record - issue #2175

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=62cfd33b131d46d087cfeba6fb5a94bd -->
## Run 1

- Run-id:            62cfd33b131d46d087cfeba6fb5a94bd
- Run-start:         d5a2829681466db59f3367168edad74499ecbdd5
- Issue:             #2175
- Base SHA:          d5a2829681466db59f3367168edad74499ecbdd5
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          orchestrator (wave claude-complete, GATE: GO-WITH-CONDITIONS #2175, mailbox rev 3)
- Recorded at:       2026-12-22T11:41:00Z

### Section B evidence
- commits (since 2026-12-21T14:20:40Z): eeafeb53 (PR #2174, REVIEW_POLICY in lib/agy_run.py + MANIFEST + codex-baseline.json), acca3af6 (PR #2181, codex-baseline.json), 4ff858df (PR #2183, codex-baseline.json), d5a28296 (PR #2187, codex-baseline.json). None moved AGY_PINNED_VERSION.
- PRs (merged since 2026-12-21): #2171, #2172, #2174, #2178, #2179, #2180, #2181, #2182, #2183, #2184, #2185, #2186, #2187. Open PR #2177 targets 1.6.1 and is DIRTY against origin/main.
- dup/super: #2068 (closed, 1.5.29 -> 1.5.30 pin recipe); #2144 (open, held behind #2175, not observed in 1.6.2 L1/L2).
- host sibling worktrees: none touching #2175 lane paths.

### Section C - the approved plan
1. `lib/agy_run.py` - set AGY_PINNED_VERSION = "1.6.2" and update pin/measurement comments only (no safety layer relaxed; preserve eeafeb53 REVIEW_POLICY).
2. `lib/agy_run.MANIFEST.sha256` - regenerate SHA-256 checksum for lib/agy_run.py (never hand-edited).
3. `lib/host_update/probe_native.py` - update measured CLI version comments to include 1.6.2 (2026-12-22).
4. `.claude/commands/agy/ask.md` - update pinned agy version references to 1.6.2.
5. `.claude/commands/agy/code_review.md` - update pinned agy version reference to 1.6.2.
6. `.claude/commands/agy/exec.md` - update pinned agy version reference to 1.6.2.
7. `.claude/commands/agy/help.md` - update pinned agy version references and prerequisites to 1.6.2.
8. `.claude/commands/agy/status.md` - update pinned agy version references to 1.6.2.
9. `controls/agy-run/fake-agy.py.tmpl` - change default fake agy version to 1.6.2.
10. `controls/agy-run/anchors/blind.py` - update blind anchor version, pinned_version, and agy_version to 1.6.2.
11. `controls/agy-run/cases/version-mismatch/case.fixture` - set unmeasured mismatch version to 1.6.3 expecting "'1.6.3' is not the pinned 1.6.2".
12. `controls/agy-run/cases/bad-exec-version-mismatch/case.fixture` - update expected refusal to "not the pinned 1.6.2".
13. `controls/agy-run/cases/bad-status-version-mismatch/case.fixture` - update expected status check to "not the pinned 1.6.2".
14. `controls/agy-run/run-case.py` - update measured behaviour comment to 1.5.29/1.5.30/1.6.2.
15. `controls/agy-run/control.json` - update limits wording for 1.6.2 / 2026-12-22-live-1.6.2.md and refresh anchors/blind.py sha256.
16. `controls/antigravity-skill-build/codex-baseline.json` - regenerate via make codex-skills under umask 022 and re-attribute only the 4 flow-doctor/flow-repair agy_run rows.
17. `docs/commands-reference.md` - update /agy:ask, /agy:status, and /agy summary pin references to 1.6.2.
18. `docs/scripts/agy-run.md` - update pinned version (1.6.2 since #2175; previously 1.5.30 since #2068) and measurement log reference to 2026-12-22-live-1.6.2.md.
19. `docs/scripts/agy-native-probe.md` - update measured version and version probe expectation to 1.6.2.
20. `docs/measurements/agy-run/2026-12-22-live-1.6.2.md` - record local/static checks and live L1-L5 plus status --json on agy 1.6.2 (dropping unshipped 2026-12-21-live-1.6.1.md).
21. `tests/test_agy_run.py` - red-first pin tests (1.5.30, 1.6.1, 1.6.3 refused by name; 1.6.2 accepted) and update fake-agy fixtures to 1.6.2.
22. `tests/test_agy_native_probe_callbacks.py` - update fake agy version (1.6.2) and mismatch test (1.6.3 refused against pinned 1.6.2).
23. `tests/test_agy_native_probe_gate.py` - update expected mismatch failure text to "not the pinned 1.6.2".
24. `tests/test_antigravity_capability_integration.py` - update fake agy --version stub to 1.6.2.
25. `README.md` - update stale 1.5.30 pin claim on line 295 to 1.6.2 (stale pin line only).
26. `controls/census.md` - update stale 1.5.29/1.5.30 behaviour line at row 151 (line 179) to include 1.6.2 (stale pin line only).

Scope: 26 files (~230 lines changed/added).
Risks: Live L5 code-review may surface #2144's unrecognised step_type (if so, stop and escalate); egress tools stay unmeasured live by policy and covered by controls/agy-run; codex-baseline.json may require refresh on rebase if another PR lands first.

### Lanes for this change
| Lane | Decision | Values / Reason |
|---|---|---|
| Checkout | will test | main checkout and linked worktree (`tests/test_agy_run.py`, linked worktree flow run) |
| Harness | will test | Claude install (`tests/test_flow_helpers_install.py`) and Codex install (`make codex-skills` + `codex-skills-check`) |
| Driver | not applicable | pin change is in `agy-run` / `probe_native`, not delegated driver command parity |
| Coordination | not applicable | `agy-run` has no Kyle coordination path |
| CI provider | not applicable | no CI provider detection logic changed |
| Project state | not applicable | no per-project adoption file changed |
| Toolchain version | will test | the host or container's installed versions locally via `test-slot.sh` full gate; CI's pinned uv and Python on Woodpecker after push |
| Clone shape | not applicable | no git clone-shape handling changed |
| Run location | will test | invoked from the CPP root and from another directory (`tests/test_agy_run.py`) |
| Gate target | not applicable | does not change consumer-runtime target routing |
| Wave role state | not applicable | does not touch `flow-wave-registry.sh` |
| CI shape identity | not covered | non-root local gate runs here; uid 0 pinned image is opt-in `make ci-shape-check` |
| Source permissions | will test | ordinary `umask 022` for `make codex-skills` and `codex-baseline.json` attribution |
| Home and temporary paths | will test | ordinary/private HOME and direct/symlink TMPDIR (`tests/test_agy_run.py`) |
| Tool discovery | will test | host PATH (live probes) and minimal staged PATH (`tests/test_agy_run.py`, `controls/agy-run`) |
| CI environment | not applicable | no pytest rich-diff or CI-env branching changed |
