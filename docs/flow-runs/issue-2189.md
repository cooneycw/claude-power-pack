# Flow run record - issue #2189

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=a83411a3e9ed420cbfe43b290500bba5 -->
## Run 1

- Run-id:            a83411a3e9ed420cbfe43b290500bba5
- Run-start:         1666d6941dca9ebb5b375f1e0a58aaed9fd3c5f9
ELI5 Gate: Issue #2189

== A. What this issue actually wants (ELI5) ==
Today, the trusted Antigravity CLI (`agy`) version number (`1.6.2`) is written out by hand in more than twenty places across command guides, documentation, negative-control fixtures (test cases that prove our safety checks reject bad inputs), and unit tests, even though `lib/agy_run.py` already holds the official measured-version list (`AGY_MEASURED_VERSIONS`). Because every copy has to be updated manually whenever a new `agy` version is measured, copies routinely drift out of date (for example, `README.md`, `controls/census.md`, and `docs/ANTIGRAVITY_SETUP.md` were still left citing `1.5.30` after earlier updates) and routine version updates create large, noisy diffs.

After this change, `lib/agy_run.py`'s `AGY_MEASURED_VERSIONS` list is the single source of truth for trusted `agy` versions. Docs and command guides point readers to `lib/agy_run.py` (and `agy-run.py status`) instead of hard-coding a version number, tests and negative-control fixtures derive accepted and rejected versions directly from that list, and a new automated test fails if any non-historical doc, command, control, or test re-introduces a hard-coded current version pin.

== B. Is it still needed? ==
Verdict: Still needed

Evidence (since 2026-12-22T12:02:01Z):
  - commits: c76d91ec (#2175, PR #2177 re-pinned agy to 1.6.2 across 24+ files), 083b2212 (#2188, PR #2214 replaced single pin with AGY_MEASURED_VERSIONS tuple in lib/agy_run.py), 06bc70a9 (#2193), f507fa78 (#2201), bd2acab2 (#2203), 545c074c (#2207), bfd75cc3 (#2199), 786805ff (#2210), 558ec4b4 (#2215), 6c693792 (#2216), bd446942 (#2217), 1666d694 (#2218).
  - PRs: #2177 (blocker #2175 merged), #2214 (blocker #2188 merged), #2181-#2218 (none single-source the docs/controls/tests).
  - dup/super: #2190 (open follow-up for one-command live re-pin; depends on #2189); #2175 and #2188 are the closed prerequisites.
  - sibling worktrees: checked all worktrees via `git worktree list --porcelain` - #2148, #2191, #2192, #2194 have only `origin/main` merges touching none of #2189's files (none).
Reasoning: Both blockers (#2175 and #2188) are now merged, so `lib/agy_run.py` already exposes `AGY_MEASURED_VERSIONS`, but 26 tracked files outside historical records still hard-code `1.6.2` (or stale `1.5.30` as a current pin) and no test guards against stale version literals returning.

### Section C: Proposed changes (pending approval)

Challenge check (#859): No material concern found. Notably, because `lib/agy_run.py` already holds `AGY_MEASURED_VERSIONS` and `measured_versions_label()` from #2188, and `.claude/commands/agy/*.md` are NOT mirrored into `codex/skills/` or packaged into AGY skills (verified via `scripts/codex-skill-sync.py --list-mirrors` and `controls/antigravity-skill-build/codex-baseline.json`), #2189 does NOT need to touch `lib/agy_run.py`, `lib/agy_run.MANIFEST.sha256`, `codex/skills/**`, or `controls/antigravity-skill-build/codex-baseline.json` - completely avoiding the `codex-baseline.json` serialization hazard with #2148 and #2192+#2206.

RED-FIRST evidence (recorded on pre-change tree `1666d694` before editing any tracked file):
- `uv run --extra dev pytest -q -o addopts= tests/test_agy_version_single_source.py` -> `2 failed, 24 passed in 3.88s`
- `test_no_stale_agy_version_literals_in_tracked_docs_controls_or_tests` FAILED naming all 22 offending tracked files on `1666d694`: `.claude/commands/agy/{ask,code_review,exec,help,status}.md`, `README.md:295`, `docs/ANTIGRAVITY_SETUP.md:3`, `docs/commands-reference.md:547/551/557`, `docs/scripts/agy-native-probe.md:15`, `docs/scripts/agy-run.md:36/114`, `controls/agy-run/{anchors/blind.py,fake-agy.py.tmpl}` + 5 `controls/agy-run/cases/*/case.fixture` files, `tests/{test_agy_run,test_agy_native_probe_callbacks,test_agy_native_probe_gate,test_antigravity_capability_integration,test_cpp_harness_probe}.py`.
- `test_agy_run_control_refuses_unknown_symbolic_token_loudly` FAILED RED because `controls/agy-run/run-case.py` did not yet parse or reject unknown `@token` placeholders.
- All 24 detector self-tests (pin claims, stale 1.5.30 claims, wrapped paragraphs, excluded paths, historical anchors, unrelated `pi 1.6.0`/`starlette 1.6.0` tools, Rule B fixtures/tests) PASSED GREEN.

Exact file list (27 implementation files + 3 flow-runs + 1 counter-model receipt = 31 lane paths):
  1. `.claude/commands/agy/ask.md` - replace `pinned agy 1.6.2` and `non-1.6.2 agy` with references to `AGY_MEASURED_VERSIONS` in `lib/agy_run.py` (see `agy-run.py status`); frame L26 live L2 note clearly as historical measurement record (`docs/measurements/agy-run/`).
  2. `.claude/commands/agy/code_review.md` - replace `pinned Antigravity CLI (agy 1.6.2)` with the measured version set in `lib/agy_run.py` (see `agy-run.py status`).
  3. `.claude/commands/agy/exec.md` - replace `pinned Antigravity CLI (agy 1.6.2)` with the measured version set in `lib/agy_run.py` (see `agy-run.py status`).
  4. `.claude/commands/agy/help.md` - replace `agy 1.6.2` (L7, L19, L50) with the measured version set in `lib/agy_run.py` (see `agy-run.py status`); keep L36 historical `#2057` measurement citation.
  5. `.claude/commands/agy/status.md` - replace `pinned version (1.6.2)` (L9, L33) with the measured version set in `lib/agy_run.py` (see `agy-run.py status`).
  6. `README.md` - L295: replace `pinned to agy 1.6.2` with `restricted to the measured version set in lib/agy_run.py (see agy-run.py status)`.
  7. `docs/commands-reference.md` - L547, L551, L557: replace `(agy 1.6.2)` / `(`1.6.2`)` with the measured version set in `lib/agy_run.py` (see `agy-run.py status`).
  8. `docs/scripts/agy-run.md` - L114: replace `("1.6.2",)` literal with pointer to `lib/agy_run.py` / `agy-run.py status`; keep dated measurement citations (`2026-12-12-live-1.5.30.md`, `2026-12-22-live-1.6.2.md`) clearly as historical records.
  9. `docs/scripts/agy-native-probe.md` - L15: replace `anything but 1.6.2 fails` with `anything outside AGY_MEASURED_VERSIONS in lib/agy_run.py (see agy-run.py status) fails`.
  10. `controls/census.md` - L179: verify row 151 states the runner checks `AGY_MEASURED_VERSIONS` in `lib/agy_run.py` and frames `1.5.29/1.5.30/1.6.2` strictly as historical live-measurement evidence.
  11. `docs/ANTIGRAVITY_SETUP.md` - L3: drop stale `agy 1.5.30` pin claim in favor of `lib/agy_run.py` (`agy-run.py status`); L96 stays intact as a dated `#2112` measurement record per orchestrator `rev=57`.
  12. `controls/agy-run/fake-agy.py.tmpl` - replace hardcoded `"1.6.2"` default with `{default_version}` template placeholder injected from `agy_run.AGY_MEASURED_VERSIONS[-1]`.
  13. `controls/agy-run/anchors/blind.py` - derive `version`, `pinned_version`, `measured_versions`, and `agy_version` dynamically from `lib.agy_run.AGY_MEASURED_VERSIONS`.
  14. `controls/agy-run/control.json` - update `anchors[0].sha256` for updated `controls/agy-run/anchors/blind.py`.
  15. `controls/agy-run/run-case.py` - resolve symbolic tokens (`@oldest`, `@newest`, `@next_patch`, `@next_patch_2`, `@measured_set`) in `case.fixture` dynamically from `agy_run.AGY_MEASURED_VERSIONS` and pass `default_version=agy_run.AGY_MEASURED_VERSIONS[-1]` into `fake-agy.py.tmpl`.
  16. `controls/agy-run/cases/version-mismatch/case.fixture` - use `@next_patch` and `@measured_set`.
  17. `controls/agy-run/cases/bad-exec-version-mismatch/case.fixture` - use `@measured_set`.
  18. `controls/agy-run/cases/bad-status-version-mismatch/case.fixture` - use `@measured_set`.
  19. `controls/agy-run/cases/good-in-set-multi-member/case.fixture` - use `@next_patch`.
  20. `controls/agy-run/cases/good-in-set-older-member/case.fixture` - use `@next_patch` and `@oldest`.
  21. `controls/agy-run/cases/bad-version-mismatch-multi-member/case.fixture` - use `@next_patch`, `@next_patch_2`, and `@measured_set`.
  22. `tests/test_agy_run.py` - derive all accepted/refused/multi-member/log test versions from `agy_run.AGY_MEASURED_VERSIONS` (newest, oldest, patch+1, patch+2, synthetic older/unmeasured), default `make_fake(..., version=None)` to `AGY_MEASURED_VERSIONS[-1]`, and remove hardcoded `== ("1.6.2",)` equality assertion in favor of structural + membership verification.
  23. `tests/test_agy_native_probe_callbacks.py` - derive accepted, multi-member, and refused versions from `pn.agy_run.AGY_MEASURED_VERSIONS`.
  24. `tests/test_agy_native_probe_gate.py` - derive expected refusal label from `agy_run.measured_versions_label()` and refused version from patch+1 above newest.
  25. `tests/test_antigravity_capability_integration.py` - derive fake `agy --version` output (L825) from `agy_run.AGY_MEASURED_VERSIONS[-1]`.
  26. `tests/test_cpp_harness_probe.py` - derive monkeypatched multi-member tuple (L375-384) from `agy_run.AGY_MEASURED_VERSIONS`.
  27. `tests/test_agy_version_single_source.py` - new stale-literal detector test over tracked docs/commands + agy control fixtures/tests, plus self-tests proving red/green discrimination (verified RED-FIRST on the pre-change tree).
  28. `docs/flow-runs/issue-2189.md` - approved plan record for this run.
  29. `docs/flow-runs/issue-2189.as-read.md` - issue-as-read snapshot for drift verification.
  30. `docs/flow-runs/issue-2189.lanes-demonstrated.md` - lane demonstration ledger for this run.

Scope: 27 implementation/test/doc files (~300 lines changed/added) + 4 flow-run/receipt paths.

Risks:
- Updating `controls/agy-run/anchors/blind.py` changes its SHA-256, so `controls/agy-run/control.json` must be updated in lockstep and verified with `scripts/check-negative-controls.py --control controls/agy-run --strict`.
- `controls/agy-run/anchors/blind.py` runs as a standalone subprocess from `controls/agy-run/run-case.py`; its `sys.path` import of `lib.agy_run` must resolve from `Path(__file__).resolve().parents[3]` cleanly regardless of `cwd` or `PYTHONPATH` (and with `sys.dont_write_bytecode = True`).
- Stale-literal detector regexes must catch both current-set members and stale historical pins (e.g. `pinned to agy 1.5.30`) without false-positives on dated measurement citations (`Measured on agy 1.5.30 (#2057)`, `2026-12-22-live-1.6.2.md`) or unrelated tools (`pi 1.6.0`, `starlette 1.6.0`).

### Lanes for this change

`LANE_FILE_AGE: fresh - last reviewed 39 days ago`

| Lane | Answer | Reason / Values |
|---|---|---|
| Checkout | will test | main checkout / linked worktree (`linked worktree` via this flow run; `main checkout` via `git ls-files` and temp-repo fixtures in `tests/test_agy_version_single_source.py`) |
| Harness | not applicable | `lib/agy_run.py` and mirrored Codex/AGY skills are unchanged (`codex-skill-sync.py --list-mirrors` confirms 0 affected mirrors) |
| Driver | not applicable | No driver mechanics or delegated helper scripts changed |
| Coordination | not applicable | No Kyle or coordination code touched |
| CI provider | will test | Woodpecker (PR pipeline) |
| Project state | not applicable | No consumer project opt-in file changed |
| Toolchain version | not applicable | No uv/Python version matrix behavior changed |
| Clone shape | will test | a full clone with all refs / depth-1 / depth-1 with filter=tree:0 (full clone locally; depth-1 and depth-1 with filter=tree:0 via `make ci-shape-check` and Woodpecker `ci-shape`) |
| Run location | not applicable | No bootstrap wrapper or external-cwd runner changed |
| Gate target | not applicable | No consumer interpreter/PATH gate behavior changed |
| Wave role state | not applicable | No flow-wave registry state logic changed |
| CI shape identity | not applicable | No uid-0/container-only behavior introduced |
| Source permissions | will test | ordinary umask / umask 000 (`umask 022` locally; `umask 000` in Woodpecker `ci-shape`) |
| Home and temporary paths | not applicable | No HOME/TMPDIR routing changed |
| Tool discovery | not applicable | No PATH/binary stager changed |
| CI environment | will test | CI unset / CI=true (`CI unset` locally; `CI=true` on Woodpecker PR pipeline) |
| Reader: scripts/check-negative-controls.py (controls/agy-run) | will test | Run `--control controls/agy-run --strict` against updated `run-case.py`, `fake-agy.py.tmpl`, `anchors/blind.py`, `control.json`, and all 6 version fixtures |
| Reader: pytest (agy runner, native probe, harness probe, capability integration, stale-literal guard) | will test | Run all targeted pytest suites + RED-FIRST stale-literal verification + full slotted `flow-finish-gate.sh` |

Approval: GRANTED (orchestrator rev=57 GATE: GO-WITH-CONDITIONS #2189)
