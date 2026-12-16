# Lanes demonstrated - issue #2111

The implementation commits before the plan record are an Antigravity (Gemini)
session's; the review-fix commits after it are a Claude session's.

## Plan supplement, Run 1 (orchestrator ruling on review HIGH-3)

The Codex review (pass 1, gpt-6.3-astra, scope full) found that the Codex 5f,
Qwen 6f and Gemma 7a/7c execution blocks still write after a declined or
absent CLI, and that Gemma 7a runs npm. An `absent` receipt row for those
harnesses would therefore claim a skip the blocks do not perform. This PR
covers agy and Copilot. By the orchestrator's (kyle-cli-helper_v4) ruling, the
run is narrowed. The approved Run 1 section is unchanged; this supplement
records how the run delivers against it.

- Section C item 2: the closed absent list holds only `agy-cli` and
  `copilot-gateway`. `qwen-status` and `gemma-status` are dropped because no
  block produces them. The probe still detects every harness, ready for #2116.
- Section C item 3: the absent rule names `agy-cli` and `copilot-gateway`
  only, and points the rest to #2116. The "absent recording for the
  codex/qwen/gemma CLI steps" part of this item is not delivered here.
- Section C item 7: G1 and R1 run for antigravity and copilot. A new test
  refuses an absent claim for codex, qwen and gemma even when the probe would
  agree. On the previous writer it fails 3 of 3.
- #2116 carries the Codex, Qwen and Gemma absent/declined branches (no writes
  and no npm on decline) and the pre-existing Qwen Step 3c `~/.qwen` branch.
- The placeholder risk named in the plan is closed. The owner's agy install
  text replaces `AGY_INSTALL_GUIDANCE` verbatim (9ae1e4b1). Its qualified
  version is formatted in from `AGY_PINNED_VERSION` in `lib/agy_run.py`.

<!-- lanes-demonstrated run=0ec9e40c2d14496b9b08a14bc6977058 plan=a3018e6ea6c815df9e29af2386c0c37c55af8d560ff88c92e3149c21f15fc7b7 -->

| Lane | What was demonstrated |
|---|---|
| Checkout | passed - every test, control and extracted init.md block below ran from a linked worktree. Installing CPP into a linked-worktree target project: not covered - the integration fixture installs into an ordinary clone. Main checkout: not covered. |
| Harness | passed - Claude install: `tests/test_antigravity_capability_integration.py` (18 passed) runs the real Antigravity block. agy present with a signed-in status records `installed`; signed out records `skipped`; agy absent records `absent` and leaves the managed skills unwritten. `tests/test_cpp_harness_probe.py` (50 passed) runs the real Copilot block against the existing fake gateway, using the verified checkout's runner and never a copy under HOME. Codex install: not covered beyond the parity check of the changed help content. |
| Project state | passed - adopted state: a schema-2 antigravity receipt written by the pre-2111 writer (`tests/fixtures/cpp-install-receipt/pre-2111-antigravity.json`) is read without `agy-cli`, and five bounded mutations of it are refused. Not adopted: `no receipt` is reported for a project without one. Both are in `tests/test_cpp_install_receipt.py` (80 passed). |
| Toolchain version | passed - the host's installed Python and uv ran the tests and controls listed here. CI's pinned uv and Python: not covered until PR CI. |
| Run location | passed - invoked from the CPP root of the linked worktree. Another directory: not covered. |
| Home and temporary paths | passed - the probe, receipt and integration tests run with a private HOME under the test's temporary directory. A foreign `copilot-run.py` placed under that HOME is never executed. Only TMPDIR was tested directly. |
| Tool discovery | partly passed - the probe and the receipt writer run on a hermetic PATH that holds only the fake harness binaries and the fake installers (`curl`, `wget`, `npm`, `npx`, `sh`, `bash`), and the writer's own probe decides absent under that PATH. Staged Git/Make not run: the approved row promised a minimal runtime PATH with staged Git and Make for the wizard-to-receipt path, and no such run was made. The AGY integration fixture filters inherited PATH directories instead, which can also drop unrelated tools installed beside `agy`. |

## Readers of the changed output

Searched with `git grep -ln "cpp-install-receipt.py\|cpp-harness-probe\|cpp-install.json\|CPP_INSTALL_HARNESS"` over `scripts/ lib/ .claude/ tests/ controls/ Makefile`, then grouped the hits by what each one consumes.

| Reader | Answer |
|---|---|
| Reader: Antigravity and Copilot execution blocks in `cpp/init.md` (consume `HARNESS_PROBE:`/`HARNESS_INSTALL:` lines) | tested against real output - extracted and run by `tests/test_antigravity_capability_integration.py` and `tests/test_cpp_harness_probe.py` |
| Reader: `probe_absent()` in `scripts/cpp-install-receipt.py` (consumes the probe's verdict line) | tested against real output - the G1/R1 tests run the real probe under the writer's PATH |
| Reader: `validate()`, `complete()`, `report()`, `summary` and `harness` in `scripts/cpp-install-receipt.py` (consume receipts) | tested against real output - `tests/test_cpp_install_receipt.py`, including the pre-2111 fixture and the six harness-line states |
| Reader: `/cpp:status` Steps 1c and 8b (consume `harness` lines and the receipt verdict) | Step 1c: tested against real output - the status exit-code tests read the real receipt verdict. Step 8b: reader unchanged - the narrowing left it byte-identical to `main`; the drift-selection test that fed it real `harness` output was removed with that change (now #2124) |
| Reader: Step 7 receipt hand-off and the offered-steps merge in `cpp/init.md` (consume `STEP_RESULTS_JSON`) | tested against real output - the integration tests write a real receipt through the Step 7 block |
| Reader: capability wizard and `plan` JSON consumers (`cpp/init.md` Step 4, the `cpp-capability-selection` control) | tested against real output - `tests/test_cpp_capability_plan.py` (37 passed); the control reported PASS |
| Reader: `controls/cpp-install-receipt`, `controls/cpp-host-install-receipt`, `controls/cpp-init-promises` | tested against real output - all three report PASS under `--strict`; the absent-agy BAD case requires a FAILED `agy-cli` with no probe line and the other rows unchanged |
| Reader: `tests/test_cpp_host_install_receipt.py` (compares the changed writer with the `cpp-host-install-receipt` anchor; only `host_ci_results` may differ) | tested against real output - 33 passed after the anchor was regenerated; it failed at b17703c1, when the anchor still held the pre-pass-5 parser (pass 6 HIGH) |
| Reader: `tests/test_cpp_init_no_makefile.py` (reads a receipt the writer produces) | tested against real output - see the per-file counts in the pass 6 record below |
| Reader: `tests/test_negative_control_structure.py` (pins control case populations) | tested against real output - 13 passed with the two new cases pinned |
| Reader: `lib/cicd/enrolment.py` (reads the receipt's CPP revision) | reader unchanged - the revision field is untouched; `tests/test_template_enrolment.py` (42) and `tests/test_enrolment_main_provenance.py` (26) passed |
| Reader: executable Antigravity walkthrough (`docs/measurements/antigravity-walkthrough-1894.md`) | tested against real output - `tests/test_antigravity_docs_1894.py` (4 passed) runs its blocks, which now observe `agy-cli` |
| Reader: Codex skill generator and parity check (bundles the changed `cpp/help.md`; `scripts/codex-skill-sync.py` excludes `cpp/init.md`) | tested against real output - re-attributed in `controls/antigravity-skill-build/codex-baseline.json`; `tests/test_antigravity_codex_parity.py` passed. It is no evidence for the generated init procedures (an earlier version of this row said it bundled both documents, which was wrong) |
| Reader: AGY command-skill builder (`lib/antigravity_commands.py` packages `cpp/init`; `cpp/help` falls under the unavailable `cpp` family, so it is not AGY-packaged) | tested against real output - `tests/test_antigravity_command_skills.py` builds the real changed `cpp/init` into its package (36 passed) |
| Reader: `scripts/flow-helpers-install.sh` (verifies the bundled helpers against the generated `SHA256SUMS`, which changed with `agy-run.py`) | tested against real output - `tests/test_flow_helpers_install.py` (89 passed) installs the real bundle and checks its sums |
| Reader: full Step 3c consumers `tests/test_cpp_init_verdicts.py` and `tests/test_mcp_json_override.py` | tested against real output - 81 passed with the host's `agy` made unreachable (`tests.isolated_env.path_without`), so the changed Step 3c probe runs hermetically |
| Reader: `tests/test_cpp_init_consent.py` (reads the changed consent fixture) | tested against real output - 44 passed |
| Reader: `scripts/check-cpp-init-cicd-args.py`, `scripts/check-cpp-host-writes.py` (scan the changed wizard fences and helper references) | tested against real output - both exit 0 on this tree |
| Reader: `scripts/verify-coverage-check.py`, `scripts/instrument-census-check.py` (consume the changed coverage manifest and census) | tested against real output - both exit 0 |
| Reader: `tests/test_qwen_capability_integration.py`, `tests/test_cpp_init_mcp_registration.py`, `tests/test_cpp_host_link_preservation.py`, `tests/test_cpp_host_write_defer_coverage.py`, `tests/test_cpp_host_writes.py` (read receipts, the Step 3c fence or the scripts loop) | tested against real output - 8, 61, 11, 14 and 44 passed |
| Reader: `scripts/host-surface-check.py` (reads the new `HOST-SURFACE` declarations and derives the scripts reachable from init) | tested against real output - `make host-surface-check` reports all 26 reachable scripts declared; at HEAD before the fix it failed with `agy-run.py` and `copilot-run.py` undeclared |
| Reader: `scripts/host-surface-observe.py` (consumes that population and the declarations) | tested against real output - the observer ran with no UNCLASSIFIED member. It observes the probe's name-only `detect copilot` and the read-only `runner-links` (`copilot-endpoint` was removed in the pass-6 narrowing) |
| Reader: Qwen command-skill builder (`lib/qwen_commands.py` packages `cpp/init`) | tested against real output - `tests/test_qwen_command_skills.py` builds the real changed document (11 passed) |
| Reader: `scripts/check-claude-md-budget.py --commands` (word caps) | tested against real output - `ok - 116 command documents within their declared budgets` after the cap rise |
| Reader: AGY MCP registration (`tests/test_antigravity_mcp.py`, Step 3c gate) | tested against real output - 45 passed, including the gate matrix in `tests/test_cpp_harness_probe.py` |

## Pass 2 fixes (Codex pass 2, 5 HIGH, 8 MEDIUM, 3 LOW; fixed in place by the orchestrator's ruling)

Each fix carries its red/green in its commit message. This file changes for
two findings:
- (g): the Tool discovery row above now records staged Git/Make as not run,
  instead of marking the lane passed.
- LOW: the Codex reader row is corrected, and the AGY and Qwen command-skill
  builders, the real init packagers, are added.

By the orchestrator's ruling, (c) adds `scripts` as a prerequisite of
`antigravity`, as Copilot already has, because the installed `/agy:*`
commands run `~/.claude/scripts/agy-run.py`. Receipts written before #2111
are still read under the commands-only graph. Pass 2 also made the host
surfaces reachable from init explicit:
- `agy-run.py` and `copilot-run.py` now carry HOST-SURFACE declarations.
- The observer classifies them and the probe.
- `make host-surface-check` and `host-surface-observe.py` both report ok.

## Pass 3 fixes (Codex pass 3, 2 HIGH, 8 MEDIUM, 4 LOW; orchestrator ruling A)

Each fix carries its red/green in its commit message.
- H1: Copilot per-host confirmation is deleted, not patched. A non-https,
  non-loopback endpoint is shown and records `copilot-status` skipped; the
  runner is never called.
- H2: every schema-2 receipt from the current writer carries
  `"writer": "2111"`. The historical reader applies only to unmarked
  receipts and is never inferred from missing steps.
- M1: a failed Step 3c probe records unverified. M2: Step 1c keeps the
  status exit code. M4: the writer says contradicted or unchecked. M6: the
  preset-8 negative starts from a real preset-8 receipt. M7: Step 8b forwards
  an explicit selection and is tested with the real drift checker.
- M3 (skills-only consent before Step 3c) and M8 (present-agy Step 7 round
  trip) move to #2120.
- M5 (staged Git/Make) is recorded as not run, as in the Tool discovery row.
- LOWs: the relative agy path, the hermetic walkthrough, and the two reader
  rows above.

## Pass 4 fixes (escalated pass 4: 1 HIGH, 8 MEDIUM, 5 LOW; the owner held v16.0.1 for #2111)

Each fix carries its red/green in its commit message.
- HIGH: test fixtures keep CI's staged git through `tests.isolated_env.ISOLATED_PATH`. A CI-shaped PATH test shows the writer resolves the revision only when the staged git is present.
- MEDIUM (1): the AGY and Copilot blocks fail closed without an explicit probe verdict.
- MEDIUM (2): implemented the orchestrator-approved design for the shared HOME, with one approved variation.
  - With any CPP ownership evidence in the HOME, the live checkers run in `auto` and judge drift from the HOME: the skills ledger `~/.gemini/config/skills/.cpp-managed/ownership.json`, the MCP ledger `~/.gemini/config/.cpp-managed/mcp-ownership.json`, or a CPP-managed `GEMINI.md`.
  - Variation: with no such evidence the harness reads `no` rather than `auto`. Nothing CPP-managed exists there to drift, and the global-rules reader in `auto` still reports a leftover empty config directory as drift.
  - Both reds are kept: project B's damaged managed `GEMINI.md` is reported from project A, and an empty directory with no evidence stays quiet.
- MEDIUM (3): harness lines let a status row refine only a present CLI.
- MEDIUM (4): tier receipts refuse the #2111 steps.
- MEDIUM (5): the contradicted-absent control case requires the writer's "found the harness" message.
- MEDIUM (8): the scripts prerequisite is tested through init's own Scripts Execution fence.
- MEDIUM (6) and (7) remain in #2120, by Codex's own reading. The fail-closed fix for (1) does not make them trivial: (6) needs a consent question before Step 3c, and (7) needs a present-agy Step 7 round trip.
- LOWs:
  - negatives isolated to their named condition;
  - older Step 3c tests made hermetic;
  - the reader rows above;
  - the baseline reasons corrected.
- The relative-PATH and walkthrough LOWs were already fixed in the pass-3 round.

## Pass 5 and the narrowing (orchestrator plan, with a fresh reviewer to follow)

Pass 5 found 1 HIGH, 8 MEDIUM and 7 LOW. Every round since pass 3 had produced new MEDIUMs in the lines the previous fixes added, so the orchestrator narrowed the slice.
- **Dropped:** (2), the receipt-driven shared-HOME drift selection, together with its earlier pass-2 (a) and pass-3 M7 forwarding. `/cpp:status` Step 8b is byte-identical to `main`'s again. The design and its three open MEDIUMs, plus the original pass-1 drift finding, are #2124. Step 1c's exit-code fix and the harness lines stay.
- **Kept:** (c), `scripts` as an `antigravity` prerequisite. Its HIGH is fixed at the source: the Scripts Execution fence ended with `[ ... ] && echo`, so success exited 1 and a preserved conflict exited 0. It now ends with an explicit `if`/`exit 1`. It also fails when the `agy-run.py` or `copilot-run.py` link does not resolve to this checkout, whether stale or dangling. The (8) test's exit-code workaround is removed.
- **Fixed in scope:**
  - one exact, whole-line probe verdict for the exact label, in the writer and in every gate (no prefix match, no absent-anywhere);
  - the GOOD absent control checks that absence was persisted;
  - the in-scope LOWs.
- **Still deferred:** M5 (staged Git/Make, recorded as not run) and #2120's (6) and (7), by Codex's own reading.

## Advisory fresh-eyes review (Antigravity, unattested)

The orchestrator ran `/agy:code_review` at 0bb99747. It is advisory, not a receipt. The orchestrator agreed with its three MEDIUMs and two LOWs, all in the narrowed scope, and each is fixed with red/green in 1018cd26:
- **M1, the Copilot endpoint:** the verdict takes exactly one whole line, and an unknown verdict records `unverified` without running the runner.
- **M2, the runner links:** they use `readlink -e` and require executability.
- **M3, a deferred scripts surface:** it reports deferred, not FAILED.
- **The LOWs:** the agy-absent fixtures use the fixture bin alone, and the #1894 walkthrough uses the exact parse.

## Review pass 6 (escalated) and the second narrowing

Pass 6 found 2 HIGH, 7 MEDIUM and 4 LOW. Two of the new MEDIUMs, and HIGH 2, sat in lines the fresh-eyes fixes had added. The orchestrator narrowed the slice again and made pass 7 the last escalated pass. Each fix has red/green in its commit.

**Narrowed out:** the Copilot endpoint auto-probe.
- `/cpp:init` no longer contacts a Copilot gateway: `copilot-status` is recorded skipped, and the user runs `/copilot:status`.
- `cpp-harness-probe.py copilot-endpoint` is removed.
- The auto-probe, with pass 6's endpoint MEDIUM, its no-DNS LOW and the fresh-eyes M1, is #2127.

**HIGH 1, anchor parity:**
- The `cpp-host-install-receipt` anchor was not regenerated after the pass-5 writer edits. `tests/test_cpp_host_install_receipt.py` failed its parity case at b17703c1; it is regenerated now.
- The earlier "28 files passed" report missed this failure. Its filter dropped every summary line containing ` passed in `, which includes `1 failed, 32 passed in`. Test results are now reported as per-file failed/error counts.

**HIGH 2, macOS:**
- The runner check is now one Python implementation, `cpp-harness-probe.py runner-links`, which uses `Path.resolve(strict=True)` on both sides, a non-empty expected path, and executability. It does not depend on GNU `readlink`.
- Red: with a readlink that refuses `-e`, as macOS's does, first on PATH, the previous fence failed a correct install.

**MEDIUM fixes:**
- **(b) and (c), one verdict grammar:** `cpp-harness-probe.py classify` reads `detect` output and accepts only the producer's own forms: `present agy unknown` or `present agy <version token>`, a bare `present copilot-gateway`, and `absent <label>`. Step 3c, the AGY and Copilot blocks, the receipt writer and the walkthrough all call it. A probe that exits nonzero is `unverified`, and the block continues to its step-results handoff.
- **(d), permission profile:** the step creates `.claude/` on a fresh project, and exits nonzero when the profile cannot be written or is missing.
- **(e), absent control:** only the named `always-complete` anchor is exempt from the row check. The same code at another path, standing in for a production writer, is refused.
- **(f), stale-runner test:** the stale runner is executable, so only the checkout-identity comparison can refuse it.
- **(g), walkthrough:** it calls the same `runner-links` check as the fence, and a test pins that both call it.

**LOWs:**
- `path_without` dropping neighbouring tools is in the Nit Store.
- The no-DNS LOW went to #2127 with the endpoint code.
- The reader rows, `docs/ANTIGRAVITY_SETUP.md` and `README.md` are corrected in place.

## Review pass 7 (the last pass) - shipped with known limitations

Pass 7 found 0 HIGH, 8 MEDIUM and 4 LOW at d8601ae4. The owner ruled "ship as is, defer 8" (relayed by kyle-cli-helper_v4), so nothing after d8601ae4 changes code. The MEDIUMs are filed, grouped, and named in `docs/scripts/cpp-harness-probe.md`:
- #2128, probe-grammar hardening: findings 1 (a marker without its space hides a contradictory verdict), 2 (command substitution drops NUL bytes) and 5 (the Copilot "configured" wording);
- #2129, test isolation: findings 6 (`/bin/bash`), 7 (the failing-probe fixture) and 8 (gateway traffic is never checked);
- #2130, finding 3: Step 7 accepts an invalid `settings.local.json`;
- #2131, finding 4: Step 7's offered steps depend on the observed status rows.

The four LOWs, including the stale endpoint text in `.claude/verify-coverage.json` and this file's reader inventory, are in the Nit Store (#1957).
