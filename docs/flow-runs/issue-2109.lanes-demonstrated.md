# Lanes demonstrated - issue #2109

The implementation commit (87b674a7) is an Antigravity (Gemini) session's; the
commits after the plan record are a Claude session's.

## Scope narrowing amendment, Run 1 (orchestrator ruling)

The Codex review (pass 1, gpt-6.3-astra, scope full) of 6fb34714 found four
HIGH defects that come from the shared flow helpers, not from the packaging:
`flow-preflight --harness auto`, `flow-worktree-claim.sh` and
`flow-plan-record.py` `run_identity()` do not recognise an AGY session. A
packaged `flow-auto` therefore fails its mandatory preflight, its worktree
claim reads stale at once, and a resume can delete an approved, uncommitted
plan section. By the orchestrator's (kyle-cli-helper_v4) ruling, this run is
narrowed. The approved Run 1 section is unchanged; this amendment records what
the run delivers against it.

- Section C item 1 delivers `codex/ask` and `codex/code_review` only.
  `flow/auto`, `flow/start` and `flow/finish` stay unavailable, with a reason
  that names #2115, which carries the four findings verbatim.
- `flow/merge` stays unavailable too. Its first step releases the worktree
  claim through `flow-worktree-claim.sh`, which cannot tell that an AGY session
  owns a claim, so it has the same identity dependency.
- Section C item 2 lists the two Codex skills and explains why the four flow
  commands are absent.
- Section C item 3 asserts the narrowed set. Every unavailable flow command
  must name #2115, and the install test refuses a `flow-auto` package.
- Section C item 4 is dropped. Only `flow/auto` links `charters/`, so the
  control snapshot needs no new path and its `PATHS` edit is reverted.
- Two review findings no longer apply because they concern only the
  `flow/auto` acknowledgements (TodoWrite, EnterWorktree, WebFetch/WebSearch)
  and the missing AGY web capability: MEDIUM 1 (class-wide construct
  acknowledgements) and MEDIUM 2 (AGY web capability not in the generated
  skill). Neither packaged Codex skill carries those constructs. `codex/ask`
  keeps only the existing `claude-plugin-root` fallback acknowledgement, the
  same one `flow/check` already carries.
- LOW 1 (the command-build control's topic-only GOOD signal) is a limit of the
  existing control, and this run no longer changes that control. It is
  recorded in the Nit Store rather than fixed here.
- LOW 2 (readers) is answered by the reader rows below.

Red/green: on the pre-narrowing inventory (6fb34714's
`lib/antigravity_commands.py`), the narrowed `tests/test_antigravity_command_skills.py`
reports 4 failed and 32 passed. On 57857875 it reports 36 passed.

## Second narrowing amendment, Run 1 (orchestrator ruling after Codex pass 2)

Codex pass 2 (gpt-6.3-astra, scope full) of 76218e37 found two MEDIUM defects
in `codex/ask`:
- Its procedure cannot attribute the answering model. The default `codex exec`
  captures no `--json` stream, yet the attribution step reads `$STREAM`.
- Its `claude-plugin-root` acknowledgement exempts every `CLAUDE_PLUGIN_ROOT`
  use, and the fallback at `ask.md:123` expands an unset root to
  `/scripts/counter-model-receipt.py`.

The first amendment above was wrong to say the class-wide acknowledgement
finding lapsed: `codex/ask` still carried one. By the orchestrator's ruling,
this run is narrowed again, to `codex/code_review` only:
- `codex/ask` is unavailable on AGY with a reason that names #2117. That issue
  is the canonical-procedure defect, which Claude-side `/codex:ask` also has.
- The class-wide acknowledgement granularity is in the Nit Store:
  https://github.com/cooneycw/claude-power-pack/issues/1957#issuecomment-7768885636
- Red/green: on 57857875's inventory, the narrowed
  `tests/test_antigravity_command_skills.py` reports 4 failed and 32 passed.
  After the narrowing it reports 36 passed. The command-build control reports
  PASS.
- The pass-2 LOW findings are answered in the reader table: the three Qwen
  modules are separated by what each one shows, and rows are added for the
  builder, the store and legacy migration.

The rows below were measured on the two-skill set and re-run on the one-skill
set. They hold for `codex-code_review`; `codex-ask` is no longer installed.

<!-- lanes-demonstrated run=902ab467e5df46f4b25d4f0305f65b78 plan=7c97559ca343893e58b01f3f721298996bd4ff1d2b1d88d2ddf5c7d816eb256c -->

| Lane | What was demonstrated |
|---|---|
| Checkout | passed - linked worktree: `tests/test_antigravity_command_skills.py` (36 passed) and the `antigravity-command-skill-build` control (PASS) ran from it. Main checkout: not covered (no install path changes). |
| Harness | passed - AGY packaging: the real build packages `codex-code_review`, and the shared updater installs it under a fixture home without `codex-ask`, `flow-auto`, `flow-register` or `codex-auto`. Codex install: not covered - no Codex mirror change. Claude install: not covered - AGY packaging only. Native AGY invocation of the new skills: not run. |
| Toolchain version | passed - the host's installed Python and uv ran the tests and controls above. CI's pinned uv and Python: not covered until PR CI. |
| Run location | passed - every command above was invoked from the CPP root of the linked worktree. Another directory: not covered. |
| Source permissions | passed - the tests and controls ran under umask 022. umask 000: not covered. |

## Readers of the changed output

Searched with `grep -rln "antigravity_commands"` over `scripts/ lib/ tests/ controls/ Makefile .claude/`, and checked `scripts/install-drift.sh` for its AGY skills directory. Codex pass 2 added the generic consumers that never name the module: the command-skill builder, the host-update store and the legacy-migration path in the host adapter.

| Reader | Answer |
|---|---|
| Reader: `lib/antigravity_skills.py` (build/check adapter that reads `PACKAGED`/`UNAVAILABLE`) | tested against real output - `tests/test_antigravity_command_skills.py` builds the real inventory deterministically (36 passed) |
| Reader: `scripts/antigravity-skill-sync.py` (thin CLI gate) | tested against real output - the `antigravity-command-skill-build` control drives it on the real inventory: PASS, BAD cases still refused |
| Reader: `lib/host_update/antigravity.py` (shared installer) | tested against real output - `test_shared_updater_installs_command_skills_and_preserves_a_user_skill` installs the real packages; the `antigravity-skill-install-fidelity` control reported PASS |
| Reader: `scripts/install-drift.sh` (installed AGY skills drift reporter) | tested against real output - the `antigravity-install-drift` control reported PASS |
| Reader: `tests/test_cross_harness_update.py`, `tests/test_host_update_ci_shape.py` (cross-harness update over the built packages) | tested against real output - 7 passed and 26 passed |
| Reader: `tests/test_qwen_command_skills.py` (imports the AGY inventory and compares dispositions with Qwen's) | tested against real output - 11 passed against the narrowed inventory |
| Reader: `tests/test_qwen_skill_sync.py` (combined AGY, Codex and Qwen install; compares Qwen's own inventory) | tested against real output for the combined install only - 21 passed; it does not compare the AGY dispositions |
| Reader: `tests/test_qwen_capability_integration.py` (copies the AGY module into a fixture but selects Qwen alone) | reader unchanged - a Qwen-only isolation test; 8 passed, but it would pass with the two new AGY entries missing, so it is no evidence for them |
| Reader: `lib/skill_command_builder.py` (generic builder: turns `PACKAGED`/`UNAVAILABLE` into the packages and every command's availability list) | tested against real output - every real build above goes through it, and `test_real_build_is_deterministic_and_marks_provenance` checks its output |
| Reader: `lib/host_update/store.py` (validates and reconciles the built packages into the ownership ledger) | tested against real output - `test_shared_updater_installs_command_skills_and_preserves_a_user_skill` reconciles the real packages into a fresh fixture home |
| Reader: `lib/host_update/host.py` legacy-ownership migration (package membership decides what an unowned existing directory may be adopted as) | tested against real output - `tests/test_host_update_adapters.py` (`test_legacy_exact_match_bootstrap_or_stale_unknown`, around line 182) installs the real inventory, deletes the ownership ledger and runs legacy bootstrap over every installed package; 20 passed on the one-skill set after pass 3 (an earlier version of this row said no test covered it, which was wrong) |
| Reader: `lib/host_update/models.py` `build_manifest_sha256` (hashes the expected package membership, bytes and modes) | tested against real output - `test_the_manifest_digest_covers_the_packaged_command_skill` shows the real build's digest changes when `codex-code_review` is dropped or its bytes change. Red: a digest that skips the package fails it. Both installer sides share this function, so their agreement alone could not show this |
| Reader: `tests/test_antigravity_skill_sync.py` (build and manifest over the AGY package population) | tested against real output for build and manifest coverage only - 19 passed. Its real-inventory test skips command packages during member validation, so it is no evidence that `codex-code_review` is included. CLI coverage of command members is `tests/test_antigravity_command_skills.py::test_cli_check_covers_command_members`, which passes (an earlier version of this row overstated it) |
| Reader: `tests/test_host_update_integration.py` (end-to-end host update over the real packages) | tested against real output - 2 passed on the one-skill set |
| Reader: `tests/test_host_update_adapter_transactions.py` (compares complete installed bytes across transactions) | tested against real output - 10 passed on the one-skill set |
| Reader: every generated skill's preamble (lists the packaged AGY commands a session may route to) | tested against real output - `test_every_generated_preamble_lists_exactly_the_ruled_skills` parses each preamble's list against `RULED`; a renderer substituting `codex-ask` fails it |
| Reader: `antigravity/skills/README.md` (packaged list) | tested against real output - `test_readme_lists_exactly_the_packaged_commands` |
| Reader: `unavailable_table` consumers (the inventory tests and each generated skill's unavailable notes) | tested against real output - `test_wave_command_reasons_state_the_measured_capability_and_the_missing_mapping` requires both wave reasons to cite the #2057 measurement and the missing mapping. Red: the obsolete reasons fail it |
| Reader: native AGY skill loader | not run - no native model run of the new skills |

## Post-pass-3 fixes (accepted by the orchestrator, kyle-cli-helper_v4)

Codex pass 3 (the last, gpt-6.3-astra, scope full) of 854999c2 found three
LOW and nothing MEDIUM or above. They are fixed after the reviewed head,
with no 4th receipt pass. A delta-only `/codex:ask` advisory covers them;
it is not a receipt.
- LOW 1: `test_every_generated_preamble_lists_exactly_the_ruled_skills` parses
  each generated preamble's packaged-command list. Red: a renderer that
  substitutes `codex-ask` for `codex-code_review` fails it. A committed
  known-bad check does the same substitution on a real preamble.
- LOW 2: the reader rows above. The legacy-migration row is corrected, and
  the four whole-package consumers are added with their results on the
  one-skill set.
- LOW 3: the README and the `flow/register` and `flow/wave` reasons now say
  that #2057 measured AGY messaging and background `run_command`, but no
  approved AGY mapping of the wave procedures exists yet.

The advisory (`/codex:ask`, gpt-6.3-astra, `git diff 854999c2..c35dc406`) found
all three LOW closed and one new LOW, nothing MEDIUM or above. The preamble
check compared only the backticked names as a set, so an unquoted extra
`codex-ask` or a duplicate passed. The following commit compares the whole
captured list string, and the known-bad inputs now include both. Red: the
c35dc406 helper fails the strengthened test. That one-line test tightening
comes after the advisory and has no further review.

## Final-head pass fixes (orchestrator ruling: fix once, then bind)

The final-head pass found 4 LOW, fixed once. The next pass binds the receipt if it is LOW-only.
- **Preamble check:** now reads only the generated preamble, from the marker through `render_preamble`'s fixed last bullet. A body example quoting the sentence neither breaks an intact preamble nor stands in for a missing one. Red: the whole-file search fails.
- **Digest-change test:** a test now changes the package and checks the digest changes (row above). Red: a digest that skips the package.
- **Skill-sync row:** relabelled to what it covers.
- **Wave reasons:** both wave reasons are asserted, with a new reader row. Red: the obsolete reasons.

## Run 2 - full promotion after #2115 and #2117 landed on `main`

With `#2115` (`6221a709`, PR `#2142`: AGY session identity across `flow-preflight`, `flow-worktree-claim.sh`, `flow-plan-record.py`, and explicit `--implementer-agy-conversation-id`) and `#2117` (`ed311600`, PR `#2143`: stream-attributed `codex-ask-relay` and closed `${CLAUDE_PLUGIN_ROOT:+...}` fallbacks) merged on `main`, Run 2 promotes `codex/ask`, `flow/auto`, `flow/start`, `flow/finish`, and `flow/merge` to `PACKAGED` (41 AGY packages: 18 topic + 23 command-derived, 55 members).

Red/green demonstrations:
- `tests/test_antigravity_command_skills.py`: **11 failed, 35 passed** on `ed311600`'s pre-promotion inventory; **46 passed** after promoting the 5 commands (`73df1dc4`); **3 failed** on `571b032a` for the Pass-1 regression tests (`49 passed` at `80b0780a`); **4 failed** on `80b0780a` for the Pass-2 regression tests (`51 passed` at `dd763d33`); **2 failed** on `dd763d33` for the Pass-3 regression tests (PR lookup stdout emission across fresh shells, reconciled AGY `cd <WT_PATH> &&` invocation/path rules, anchored leading `^issue-([0-9]+)(-|$)` extraction on `issue-42-fix-issue-17` ignoring ambient `BRANCH=main`, bare-CI-runner `HOME` population via `flow-helpers-install.sh`, `-u CLAUDE_PID` claim liveness isolation, verified-checkout `flow-helpers-install.sh` remedy, and `PYTHONSAFEPATH=1` / `python -P` decoy `lib/cicd.py` import isolation) before fixing Pass 3 H1–H6/M1–M3/L1–L3, then **51 passed** after.
- `controls/antigravity-command-skill-build`: **RED (`UNSIGNALLED`, exit 4)** at `73df1dc4` before adding `"charters"` to `PATHS` in `controls/antigravity-command-skill-build/run-case.py` (`good-real-inventory` failed resolving `../../../charters/flow/auto/CHARTER.md`); **GREEN (`NEGATIVE_CONTROL_VERDICT: PASS`)** at `b1257138` after adding `"charters"`, with `bad-unmapped-background`, `bad-unmapped-ask-user`, and `unknown-undeclared-command` still detected and missed by `anchors/constructed-always-current.py`. (Note: `controls/antigravity-command-skill-build` shares its `^AGY_SKILLS: current` GOOD contract with `anchors/constructed-always-current.py`, which writes no output files by design; CLI command-package publication of all 5 newly promoted skills is enforced directly by `test_cli_check_covers_command_members`.)

<!-- lanes-demonstrated run=4d9b975799d04ef0ab43460b30b3a223 plan=e042778c515bfa130b0e9bf7aa755f40b300c35f56ebc8a08cedef245bab2f85 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree (`claude-power-pack-issue-2109-agy-flow-and-codex-ask-skills`): `make antigravity-skills && make antigravity-skills-check` (`AGY_SKILLS: current; expected=41`), new regression tests in `tests/test_antigravity_command_skills.py` (51 passed), and all 4 AGY controls (`PASS`). Main checkout not exercised separately (no checkout-layout branching in `lib/antigravity_commands.py`). |
| Harness | passed | New regression coverage in `tests/test_antigravity_command_skills.py` verifies all 23 command skills + 18 topic skills (41 packages, 55 members), AGY-adapted `flow-auto`, `flow-start`, `flow-finish`, `flow-merge`, and real `codex-ask` (`test_real_packaged_codex_ask_skill_renders_agy_readiness_relay_and_background_wakeup` + Step 3 no-plugin fallback execution); reused cross-harness suites (`tests/test_cross_harness_update.py`, `tests/test_qwen_skill_sync.py`) passed on the 41-package build, while `tests/test_antigravity_codex_parity.py` verified Codex generators remain unaffected. Native live AGY model invocation of the newly promoted skills: not run. |
| Driver | passed | New regression coverage in `tests/test_antigravity_command_skills.py` verifies `flow-auto`, `flow-start`, `flow-finish`, `flow-merge`, and `codex-ask` from the real default inventory across fresh Bash subshells, while confirming delegated drivers (`codex-auto`, `codex-exec`) and wave skills (`flow-register`, `flow-wave`) remain unpackaged. |
| Project state | passed | New regression coverage in `test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics` installs a genuine 36-package (50-member) prior-revision inventory and verifies deferred-MCP upgrade reports `examined_members=50` against `expected_members=55` while preserving all installed bytes and `ownership.json`, alongside fresh 41-package install (`test_shared_updater_installs_command_skills_and_preserves_a_user_skill`) and reused `tests/test_host_update_adapters.py` + `tests/test_antigravity_docs_1894.py`. |
| Toolchain version | passed | Host Python 3.11.16, Git, tar, `ruff check` (`All checks passed!`), and `mypy lib/antigravity_commands.py` (`Success: no issues found in 1 source file`) passed on all modified files; CI's pinned `uv` / Python covered on PR Woodpecker CI. |
| Clone shape | passed | Full clone/worktree tested directly; externally covered by reused `tests/test_host_update_ci_shape.py` (`expected_packages == len(TOPICS) + len(PACKAGED) == 41`) and pre-review `make ci-shape-check CI_SHAPE_TIER=local` (`CI_SHAPE_LANE: depth-1 GOOD`, `CI_SHAPE_LANE: depth-1-tree-0 GOOD`). |
| Run location | passed | Invoked from the CPP linked-worktree root and from consumer/target repositories in `test_flow_auto_and_merge_generated_blocks_execute_across_fresh_subshells_and_mixed_env` (including starting `--verify` from `target` main checkout and decoy `lib/cicd.py` isolation) plus reused `tests/test_antigravity_docs_1894.py`. |
| Gate target | passed | CPP itself via `scripts/antigravity-skill-sync.py` against updated `controls/antigravity-command-skill-build` (`PASS`, command-inventory control) and `controls/antigravity-skill-build` (`PASS`, topic-only fixture regression check). |
| CI shape identity | passed | Non-root local identity externally covered by `make ci-shape-check CI_SHAPE_TIER=local` (`CI_SHAPE: GOOD: tier=local`, `CI_SHAPE_ROOT: UNKNOWN: not examined: needs real uid 0`) and reused `tests/test_host_update_ci_shape.py`. |
| Source permissions | passed | `tests/test_antigravity_command_skills.py` passed under both `umask 0022` and `umask 0002`; checkout `umask 000` externally covered by `make ci-shape-check CI_SHAPE_TIER=local` (`GOOD`). |
| Home and temporary paths | passed | Hermetic `tmp_path` `HOME` (including empty bare-runner `HOME` vs `flow-helpers-install.sh`-populated `HOME`) and isolated `disposable_git` fixtures (`test_disposable_git_helpers_ignore_caller_git_routing`) exercised across `tests/test_antigravity_command_skills.py` and `controls/antigravity-skill-install-fidelity` (`PASS`). |
| Reader: `lib/antigravity_skills.py` and `scripts/antigravity-skill-sync.py` | passed | `make antigravity-skills && make antigravity-skills-check` (`expected=41`), `tests/test_antigravity_command_skills.py` (`test_cli_check_covers_command_members` explicitly verifies all 5 newly promoted `SKILL.md` outputs), and `controls/antigravity-command-skill-build` (`PASS`); `controls/antigravity-skill-build` (`PASS`) verifies topic-only build regressions remain unaffected. |
| Reader: `lib/host_update/antigravity.py` and `lib/host_update/store.py` | passed | `test_shared_updater_installs_command_skills_and_preserves_a_user_skill` and `test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics` directly exercise the 41-package / 55-member build and genuine 36->41 deferred upgrade; reused `tests/test_host_update_adapters.py`, `tests/test_host_update_adapter_transactions.py`, `tests/test_host_update_integration.py`, `tests/test_host_update_command.py`, `tests/test_cross_harness_update.py`, `tests/test_host_update_ci_shape.py`, `controls/antigravity-skill-install-fidelity` (`PASS`), and `controls/antigravity-install-drift` (`PASS`) all passed. |
| Reader: `antigravity/skills/README.md` | passed | `test_readme_lists_exactly_the_packaged_commands` verified exact 23-command equality with `commands.PACKAGED`. |
| Reader: `docs/ANTIGRAVITY_SETUP.md` and `docs/measurements/antigravity-walkthrough-1894.md` | passed | New `test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics` asserts `docs/ANTIGRAVITY_SETUP.md`'s package/member counts equal `build(head())` (`41`, `18`, `23`, `55`); `tests/test_antigravity_docs_1894.py` executed all 13 walkthrough blocks against the 41-package build, and `scripts/check-md-relative-links.py` verified all 608 tracked relative links. |
| Reader: `tests/test_codex_ask.py` and `tests/test_antigravity_codex_parity.py` | passed | New `test_real_packaged_codex_ask_skill_renders_agy_readiness_relay_and_background_wakeup` inspects and executes the fallback of `codex-ask/SKILL.md` from `build(head())`; reused `tests/test_codex_ask.py` (single-command isolation fixture) and `tests/test_antigravity_codex_parity.py` (Codex-generator parity, non-AGY-inventory check) passed without regression. |

## Readers of the changed output (Run 2 inventory audit & plan-table reconciliation)

Note on plan-table omissions: Run 2's frozen approved plan table (`docs/flow-runs/issue-2109.md`, preserved immutable for `PLAN_RECORD_STABILITY`) grouped host-update and parity readers into five `Reader:` rows and did not list separate rows for `lib/skill_command_builder.py`, `lib/host_update/host.py` legacy bootstrap, `lib/host_update/models.py::build_manifest_sha256`, `scripts/install-drift.sh`, the Qwen/cross-harness/CI-shape test consumers, or the native AGY runtime skill loader. Those supplemental reader dispositions are recorded explicitly below:

| Reader | Answer |
|---|---|
| Reader: `lib/antigravity_skills.py` & `lib/skill_command_builder.py` | tested against real output - `build(head())` deterministically builds 41 packages (18 topic + 23 command, 55 members) with production `_bounded_acknowledgement_errors` and `_adapt_agy_package` (`tests/test_antigravity_command_skills.py`, 51 passed) |
| Reader: `scripts/antigravity-skill-sync.py` | tested against real output - `make antigravity-skills && make antigravity-skills-check` (`expected=41`), `controls/antigravity-command-skill-build` (`PASS`), and `test_cli_check_covers_command_members` (verifies all 5 promoted `SKILL.md` outputs on disk) |
| Reader: `lib/host_update/antigravity.py`, `lib/host_update/store.py`, and `lib/host_update/host.py` legacy migration | tested against real output - 41-package fresh install, genuine 36->41 deferred-MCP upgrade (`examined_members=50`, `expected_members=55`, prior bytes + ledger preserved), legacy bootstrap (`tests/test_host_update_adapters.py`), `tests/test_host_update_adapter_transactions.py`, `tests/test_host_update_integration.py`, and `controls/antigravity-skill-install-fidelity` (`PASS`) |
| Reader: `lib/host_update/models.py` `build_manifest_sha256` | tested against real output - `test_the_manifest_digest_covers_the_packaged_command_skill` parameterized across `codex-code_review`, `codex-ask`, `flow-auto`, `flow-start`, `flow-finish`, and `flow-merge` |
| Reader: `scripts/install-drift.sh` | tested against real output - `controls/antigravity-install-drift` (`PASS`) and `tests/test_antigravity_docs_1894.py` |
| Reader: generated skill availability preambles & `unavailable_table` consumers | tested against real output - `test_every_generated_preamble_lists_exactly_the_ruled_skills` (23-skill exact list; `codex-exec` substitution refused), `test_real_inventory_packages_exactly_the_ruled_set_and_declares_every_other_command` (`codex/ask and codex/code_review` family reason), and `test_wave_command_reasons_state_the_measured_capability_and_the_missing_mapping` |
| Reader: `antigravity/skills/README.md` & `docs/ANTIGRAVITY_SETUP.md` | tested against real output - `test_readme_lists_exactly_the_packaged_commands` and `test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics` |
| Reader: `tests/test_antigravity_skill_sync.py`, `tests/test_qwen_command_skills.py`, `tests/test_qwen_skill_sync.py`, `tests/test_cross_harness_update.py`, `tests/test_host_update_ci_shape.py` | tested against real output - `test_qwen_command_skills.py` compares Qwen's starter set as a subset of AGY's 23-command `PACKAGED`; `test_host_update_ci_shape.py` asserts `expected_packages == len(TOPICS) + len(PACKAGED) == 41`; `test_antigravity_skill_sync.py` (topic member + manifest build checks), `test_qwen_skill_sync.py`, and `test_cross_harness_update.py` passed on the 41-package build |
| Reader: `tests/test_codex_ask.py` & `tests/test_antigravity_codex_parity.py` | isolation/non-inventory readers unchanged (`test_codex_ask.py` uses its own single-command fixture; `test_antigravity_codex_parity.py` compares Codex generators); real shipped `codex-ask/SKILL.md` verified directly by `test_real_packaged_codex_ask_skill_renders_agy_readiness_relay_and_background_wakeup` |
| Reader: native AGY skill loader | not run - offline packaging, host install, fresh-subshell bash execution, and negative controls verified; no nested live AGY runtime model invocation of the newly promoted skills was executed in this run |
