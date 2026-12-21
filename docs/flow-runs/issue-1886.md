# Flow run record - issue #1886

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=95b62bb472c14bc5beca71351369a5b7 -->
## Run 1

- Run-id:            95b62bb472c14bc5beca71351369a5b7
- Run-start:         694520e07dc30ddb8eda259ae6aa30f129ece3b2
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner-delegated Stage 1b GO (ADR 0014 Wave 2.3 stacked on Codex-approved #1929)

### Section B evidence
Issue #1929 established the generic runtime-evidence adapter interface in `lib/counter_model/` (`ClaudeAdapter`, `CodexAdapter`), but no AGY adapter exists yet. Native `agy 1.5.30` persists complete untruncated transcripts at `<app-data>/brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl` (and compact `transcript.jsonl`) with `PLANNER_RESPONSE.model`, `USER_INPUT.content`, `PLANNER_RESPONSE.tool_calls`, and `GENERIC` command results, and exports `ANTIGRAVITY_CONVERSATION_ID` / `ANTIGRAVITY_APP_DATA_DIR`.

### Section C - the approved plan
1. `lib/counter_model/agy.py` - implement `AgyAdapter(RuntimeEvidenceAdapter)` for native `agy` transcripts (`agy_conversation_id` and `agy_transcript`), traversal-safe brain resolution preferring `transcript_full.jsonl`, `PLANNER_RESPONSE.model` `ModelRecordRule`, and `review_inputs`/`review_commands`/`review_report_text`.
2. `lib/counter_model/adapter.py` - support generic `path_selector_kinds` on `RuntimeEvidenceAdapter`/`AdapterRegistry`/`verify_adapter_result` so `agy_transcript` binds `observed_paths[-1].resolve()` without hardcoding.
3. `lib/counter_model/__init__.py` - export `AgyAdapter` and `default_agy_brain_dir`, and register `AgyAdapter` in `build_default_registry()`.
4. `lib/counter_model/MANIFEST.sha256` - add `agy.py` and refresh canonical module digests.
5. `scripts/counter-model-receipt.py` - add `--agy-brain-dir`, support generic `path_selector_kinds` (`type=Path`) and `ANTIGRAVITY_CONVERSATION_ID` ambient/ambiguity checks, pass `agy_brain_dir` option, validate non-path selector keys in `_validate_role_adapter_evidence()`, and declare `controls/counter-model-agy`.
6. `scripts/flow-helpers-install.sh` - add `agy.py` to `COUNTER_MODEL_LIB_FILES`.
7. `controls/counter-model-agy/control.json` - strict negative control covering good AGY-impl+Codex-rev, good Codex-impl+AGY-rev, bad `USER_INPUT` spoof, bad self-review overlap, bad missing model, bad ambiguous reviewer models, bad corrupt transcript, and bad wrong artifact binding.
8. `controls/counter-model-agy/run-case.py` - control runner executing all cases against `scripts/counter-model-receipt.py` and the constructed blind anchor.
9. `controls/counter-model-agy/anchors/blind.py` - constructed blind anchor missing every known-bad AGY case.
10. `controls/counter-model-agy/cases/` - tracked `case.json` definitions for all good and bad control cases.
11. `controls/census.md` - update row 67 to reference `controls/counter-model-agy`.
12. `controls/antigravity-skill-build/codex-baseline.json` - re-derive Codex mirror parity attribution rows under `umask 022`.
13. `docs/agents/counter-model-evidence.md` - document the measured `agy 1.5.30` runtime-evidence contract, selectors, and boundaries.
14. `tests/test_counter_model_agy.py` - comprehensive test suite for `AgyAdapter` in both roles, traversal/symlink refusal, truncation fail-closed handling, ambient env ambiguity, self-review refusal, and `PYTHONOPTIMIZE=1`.
15. `tests/test_counter_model_adapter.py` - update 5-module manifest test and keep synthetic custom-adapter extensibility tests distinct from built-in `AgyAdapter`.
16. `tests/test_flow_helpers_install.py` - update `bundle_source` paired module list to include `agy.py`.
17. `tests/test_codex_skill_sync.py` - update minimal runtime bundle closure assertions to include `lib/counter_model/agy.py` and `MANIFEST.sha256`.
18. `tests/test_counter_model_review.py` - scrub ambient `ANTIGRAVITY_CONVERSATION_ID` alongside `CLAUDE_CODE_SESSION_ID` and `CODEX_THREAD_ID`.
19. `tests/test_counter_model_adapters.py` - scrub ambient `ANTIGRAVITY_CONVERSATION_ID` in subprocess test env.
20. `tests/conftest.py` - scrub ambient `ANTIGRAVITY_CONVERSATION_ID` in global autouse fixture.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and main-checkout fixture repos in pytest and controls |
| Harness | not applicable | no slash-command or skill prompt wording changes |
| Driver | will test | delegated drivers (AGY, Claude, and Codex runtime-evidence adapters in both roles); /flow:auto not tested directly |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from the cpp root and from another directory (isolated temp repos outside checkout) |
| Gate target | not covered | full finish gate held until after Codex review |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | home-account redaction, traversal/symlink refusal, and temp brain dirs |
| Tool discovery | not applicable | no external tool discovery changed |

<!-- flow-run n=2 id=cec986cea27c436590e72004a4b0223f -->
## Run 2

- Run-id:            cec986cea27c436590e72004a4b0223f
- Run-start:         ee18a53dd63cd4f35ed4ef482525ad337907d164
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          coordinator post-finish-gate addendum for 5 test/fixture integration fixes (#1929 + #1886)

### Section B evidence
The full 16,037-test `flow-finish-gate.sh` run on `ee18a53d` passed 16,020 tests with zero production code failures and surfaced 5 test/fixture integration gaps: 3 synthetic test fixtures (`tests/test_codex_review_run.py`, `tests/test_template_enrolment.py`, `tests/test_helper_exit_line.py`) that copy `scripts/counter-model-receipt.py` without its required `lib/counter_model/` package (or match the pre-#1929 `def main() -> int:` signature), plus 11 fixture/test lines using non-placeholder home account path prefixes flagged by `scripts/check-host-account-paths.py`.

### Section C - the approved plan
1. `tests/test_codex_review_run.py` - copy `lib/counter_model/` into synthetic plugin cache in `repair-copy` layout.
2. `tests/test_template_enrolment.py` - copy `lib/counter_model/` into synthetic `trusted-cpp` repo alongside `scripts/`.
3. `tests/test_helper_exit_line.py` - match `def main(argv: list[str] | None = None) -> int:` and provide `lib/counter_model/` alongside `driver.py`.
4. `tests/test_counter_model_adapter.py` - replace non-placeholder home path prefixes with allowed placeholder `user` and construct dynamic home-redaction test inputs so `check-host-account-paths.py` passes cleanly.
5. `controls/counter-model-adapter/run-case.py` - replace non-placeholder encoded home path prefix with allowed placeholder `-home-user-project`.
6. `tests/fixtures/counter_model/parity_1929/claude-codex-ran.json` - update fixture path prefix to allowed placeholder `-home-user-project`.
7. `tests/fixtures/counter_model/parity_1929/codex-claude-ran.json` - update fixture path prefix to allowed placeholder `-home-user-project`.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree and isolated fixture repos in `tests/test_codex_review_run.py` and `tests/test_template_enrolment.py` |
| Harness | not applicable | no slash-command or skill prompt wording changes |
| Driver | not applicable | test/fixture integration adjustments only; runtime-evidence adapters already verified in Run 1 |
| Coordination | not applicable | no kyle-lock coordination changes |
| CI provider | not covered | Woodpecker PR CI runs the full suite after push |
| Project state | not applicable | no project adoption state changes |
| Toolchain version | not covered | host Python 3.11 / uv only; CI pinned image runs on PR |
| Clone shape | not applicable | no git ref/shallow logic changed |
| Run location | will test | invoked from the cpp root (`pytest`, `check-host-account-paths.py`) and from isolated temp directories (`tests/test_helper_exit_line.py`, `tests/test_template_enrolment.py`) |
| Gate target | will test | cpp itself (`make verify` / full `flow-finish-gate.sh`) and a consumer with its own interpreter and path (`tests/test_template_enrolment.py`) |
| Wave role state | not applicable | no flow-wave state touched |
| Home and temporary paths | will test | home-account redaction (`test_home_redaction_covers_extra_adapter_evidence_and_source_fields`) and `scripts/check-host-account-paths.py` (0 findings) |
| Tool discovery | not applicable | no external tool discovery changed |
