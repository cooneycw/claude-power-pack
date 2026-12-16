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
