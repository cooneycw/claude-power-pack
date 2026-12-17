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
- `tests/test_antigravity_command_skills.py`: **11 failed, 35 passed** on `ed311600`'s pre-promotion inventory; **46 passed** after promoting the 5 commands (`73df1dc4`), including `test_promoted_commands_pin_exact_acknowledged_construct_sites` (known-bad injected `TodoWrite`, unguarded `${CLAUDE_PLUGIN_ROOT}/`, and non-prohibition `EnterWorktree` each fail closed).
- `controls/antigravity-command-skill-build`: **RED (`UNSIGNALLED`, exit 4)** at `73df1dc4` before adding `"charters"` to `PATHS` in `controls/antigravity-command-skill-build/run-case.py` (`good-real-inventory` failed resolving `../../../charters/flow/auto/CHARTER.md`); **GREEN (`NEGATIVE_CONTROL_VERDICT: PASS`)** at `b1257138` after adding `"charters"`, with `bad-unmapped-background`, `bad-unmapped-ask-user`, and `unknown-undeclared-command` still detected and missed by `anchors/constructed-always-current.py`.

<!-- lanes-demonstrated run=4d9b975799d04ef0ab43460b30b3a223 plan=e042778c515bfa130b0e9bf7aa755f40b300c35f56ebc8a08cedef245bab2f85 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree (`claude-power-pack-issue-2109-agy-flow-and-codex-ask-skills`): `make antigravity-skills && make antigravity-skills-check` (`AGY_SKILLS: current; expected=41`), `tests/test_antigravity_command_skills.py` (46 passed), and all 4 AGY controls (`PASS`). |
| Harness | passed | Antigravity Option B build/install packages all 23 command skills + 18 topic skills (41 packages, 55 members); Claude and Codex parity verified unaffected via `tests/test_antigravity_codex_parity.py`, `tests/test_cross_harness_update.py`, and `tests/test_qwen_skill_sync.py`. |
| Driver | passed | `/flow:auto` packaged as `flow-auto` alongside `flow-start`, `flow-finish`, `flow-merge`, and `codex-ask` (`test_flow_auto_and_finish_render_agy_review_and_receipt_instructions_and_override_inherited_claude_env`, `test_every_generated_preamble_lists_exactly_the_ruled_skills`); delegated `*/auto` drivers remain unpackaged (`codex-auto`, `codex-exec` verified absent). |
| Project state | passed | Fresh and already-adopted `~/.gemini/config/skills/` trees verified in `test_shared_updater_installs_command_skills_and_preserves_a_user_skill`, `tests/test_host_update_adapters.py`, and `tests/test_antigravity_docs_1894.py`. |
| Toolchain version | passed | Host Python 3.11.16, Git, tar, and shared project venv ran all 4 AGY controls and 278 reader tests cleanly. |
| Clone shape | passed | Full clone/worktree tested directly; isolated archive/shallow/filtered clone shapes exercised by `tests/test_host_update_ci_shape.py` and pre-review `make ci-shape-check CI_SHAPE_TIER=local` (`depth-1` and `depth-1-tree-0`). |
| Run location | passed | Invoked from CPP linked-worktree root and from an unrelated scratch git repository in `tests/test_antigravity_docs_1894.py::test_bounded_walkthrough_executes_actual_fenced_blocks_and_rejects_failures`. |
| Gate target | passed | CPP itself via `scripts/antigravity-skill-sync.py` against `controls/antigravity-command-skill-build` (`PASS`) and `controls/antigravity-skill-build` (`PASS`). |
| CI shape identity | passed | Non-root local identity exercised across `tests/test_host_update_ci_shape.py` and `make ci-shape-check CI_SHAPE_TIER=local` (`codex-review-run.sh` pre-review qualification). |
| Source permissions | passed | `tests/test_antigravity_command_skills.py` passed under both `umask 0022` (46 passed) and `umask 0002` (46 passed); checkout `umask 000` covered by `ci-shape-check`. |
| Home and temporary paths | passed | Hermetic `tmp_path` `HOME` and scratch output directories in `tests/test_antigravity_command_skills.py`, `tests/test_antigravity_docs_1894.py`, and `controls/antigravity-skill-install-fidelity` (`PASS`). |
| Reader: `lib/antigravity_skills.py` and `scripts/antigravity-skill-sync.py` | passed | `make antigravity-skills && make antigravity-skills-check` (`expected=41`), `tests/test_antigravity_command_skills.py` (46 passed), `tests/test_antigravity_skill_sync.py`, `controls/antigravity-command-skill-build` (`PASS`), and `controls/antigravity-skill-build` (`PASS`). |
| Reader: `lib/host_update/antigravity.py` and `lib/host_update/store.py` | passed | `tests/test_host_update_adapters.py` (including legacy-ownership bootstrap), `tests/test_host_update_adapter_transactions.py`, `tests/test_host_update_integration.py`, `tests/test_host_update_command.py`, `tests/test_cross_harness_update.py`, `tests/test_host_update_ci_shape.py`, `controls/antigravity-skill-install-fidelity` (`PASS`), and `controls/antigravity-install-drift` (`PASS`). |
| Reader: `antigravity/skills/README.md` | passed | `test_readme_lists_exactly_the_packaged_commands` verified exact 23-command equality with `commands.PACKAGED`. |
| Reader: `docs/ANTIGRAVITY_SETUP.md` and `docs/measurements/antigravity-walkthrough-1894.md` | passed | `tests/test_antigravity_docs_1894.py` (all 13 walkthrough blocks + setup assertions passed on the 41-package / 55-member build) and `scripts/check-md-relative-links.py` (`608` links across `419` files ok). |
| Reader: `tests/test_codex_ask.py` and `tests/test_antigravity_codex_parity.py` | passed | Both pytest suites plus `tests/test_qwen_command_skills.py` and `tests/test_qwen_skill_sync.py` passed (`232 passed` across the 12 reader suites, `0 failed`). |
