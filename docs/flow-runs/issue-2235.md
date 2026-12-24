# Flow run record - issue #2235

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=ae2eda261c20479faf8099f3facf95e4 -->
## Run 1

- Run-id:            ae2eda261c20479faf8099f3facf95e4
- Run-start:         a067e9ca25c2bb262c92e5bf5506bc61e175f1a3
- Issue:             #2235
- Base SHA:          a067e9ca25c2bb262c92e5bf5506bc61e175f1a3
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete outbox rev=111, GATE: GO-WITH-CONDITIONS #2235)
- Recorded at:       2026-12-24T18:22:00Z

### Section B evidence
- Created 2026-12-24T16:33:15Z.
- Commits since creation on `scripts/counter-model-receipt.py`, `tests/test_counter_model_facts.py`, `tests/test_codex_review_run.py`, `controls/counter-model-facts`, `controls/counter-model-facts-fetch`: none (most recent on `scripts/counter-model-receipt.py` was `0a402f5a` PR #2229 before creation; #2220 merged at `75a689cb` for `agy-run`/`claude-run`).
- Merged PRs since creation: #2236 (`#2209` merge coordination), #2237 (`#2213` agy-run/claude-run diagnostics); neither touches the facts `cli_version` pin.
- Related open issues: #2230 (`worker-04`, records agy version on receipts in disjoint sections of `scripts/counter-model-receipt.py`; PR #2235 opens after #2230 merges), #2239 (filed by orchestrator for sealed model projection missing `gpt-6.3-astra`; out of scope for #2235).
- Live measurements on host `codex-cli 0.179.0`: 97 real rollouts in `~/.codex/sessions/2026/12/*/*.jsonl` (9 on `0.177.4`, 88 on `0.179.0`) all had `unknown_records == 0`, `session_meta == 1`, `turn_context >= 1`; feeding a real `0.179.0` rollout packet into `rollout_facts_models()` refused at line 1640 on `cli_version`, then refused `codex_model_not_projected` on `gpt-6.3-astra`, and accepted with projected model `gpt-6.1-sol`; both `real_codex` probes in `tests/test_codex_review_run.py` passed directly on `0.179.0`.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - define single-source `FACTS_MEASURED_CLI_VERSIONS = frozenset({"0.167.1"})`, `_FACTS_CLI_VERSION_RE`, `is_facts_cli_version()`, `facts_cli_version_is_measured()`; relax `rollout_facts_models()` from exact `"0.167.1"` to `is_facts_cli_version()` while keeping every reader/schema/binding/projection refusal unchanged; record `cli_version` and `cli_version_measured` on `implementer_evidence` in `_read_implementer_facts()` without mutating `observation`; emit one sanitized single-line `COUNTER_MODEL_FACTS_WARNING:` on stderr (never stdout) for unmeasured versions (reusing `_single_line_status` after #2230 merges); update `_validate_facts_evidence()` for backward-compatible 6-key historical receipts and 8-key receipts enforcing non-forgeable `cli_version_measured` (`true` requires membership in `FACTS_MEASURED_CLI_VERSIONS`, historical `false` stays valid); note unmeasured codex `cli_version` in `render_receipt()`.
2. `tests/test_counter_model_facts.py` - red-first test for `cli_version: "9.9.9"`, tests for malformed versions, unknown record kinds, unlisted reader hash, unprojected model (`codex_model_not_projected`), forged `cli_version_measured: true`, historical `false` on measured version, partial keys, backward-compatible 6-key receipt, real `docs/measurements/counter-model` corpus `validate --dir`, `pin.json` single-source check, and `render --required` unmeasured note.
3. `tests/test_counter_model_facts_fetch.py` - end-to-end authenticated write + offline validate/render/enrolment test for unmeasured `cli_version: "9.9.9"` verifying stderr-only single-line `COUNTER_MODEL_FACTS_WARNING:`, recorded `cli_version` and `cli_version_measured: false`, unmutated `observation`, and refusal of forged `cli_version_measured: true`.
4. `tests/test_codex_review_run.py` - relax `real_codex` fixture so the two live probes run on whatever `codex` is on PATH (keeping a named skip only when `codex` is absent from PATH).
5. `controls/counter-model-facts/control.json` - add `bad-malformed-cli-version` BAD case while retaining all existing BAD cases.
6. `controls/counter-model-facts/cases/bad-malformed-cli-version/case.json` - case definition asserting refusal of malformed `cli_version`.
7. `controls/counter-model-facts/cases/bad-malformed-cli-version/packet.json` - resealed malformed-`cli_version` packet fixture.
8. `controls/counter-model-facts-fetch/control.json` - add `good-unmeasured-cli-version` GOOD case while retaining all existing BAD cases.
9. `controls/counter-model-facts-fetch/run-case.py` - assert single-line stderr-only `COUNTER_MODEL_FACTS_WARNING:` and recorded unmeasured fields when a case declares `expect_unmeasured_cli_version`.
10. `controls/counter-model-facts-fetch/cases/good-unmeasured-cli-version/case.json` - case definition for authenticated write with unmeasured `cli_version: "9.9.9"`.
11. `controls/counter-model-facts-fetch/cases/good-unmeasured-cli-version/packet.json` - resealed unmeasured-`cli_version` (`9.9.9`) packet fixture.
12. `docs/scripts/counter-model-receipt.md` - document the #2235 warn-not-refuse `cli_version` policy, `FACTS_MEASURED_CLI_VERSIONS` as evidence not gate, and the preserved reader/shape/projection refusals.
13. `docs/flow-runs/issue-2235.lanes-demonstrated.md` - record demonstrated lanes (Harness / Toolchain version live `0.179.0`, and CI shape identity pending Woodpecker pipeline recorded in PR body with no post-CI commit).
14. `controls/antigravity-skill-build/codex-baseline.json` - refresh branch-local Codex mirror baseline after #2230 merges and before opening PR #2235.

Scope estimate: Medium (14 files across script, tests, two negative controls, docs, and baseline).
Named risks:
- Overlapping file `scripts/counter-model-receipt.py` with #2230 (`worker-04`) -> mitigated by keeping edits disjoint in facts functions + `render_receipt()`, merging `origin/main` after #2230 lands, reusing `_single_line_status`, and refreshing `codex-baseline.json` before PR.
- Mutating `observation` would break byte-for-byte comparison with Kyle's authenticated endpoint -> mitigated by keeping `observation` verbatim and recording `cli_version` + `cli_version_measured` as sibling keys on `implementer_evidence`.
- Backward compatibility with pre-#2235 receipts and future expansion of `FACTS_MEASURED_CLI_VERSIONS` -> mitigated by allowing both 6-key and 8-key `implementer_evidence`, refusing forged `cli_version_measured: true` outside the constant set, allowing historical `false`, and testing `validate --dir` against real `docs/measurements/counter-model/`.
- Out-of-scope residual: sealed `scripts/counter-model-codex-projection.json` stops at `gpt-6.2-sol` and refuses `gpt-6.3-astra` with `codex_model_not_projected` (tracked separately in #2239; untouched here).

### Lanes for this change

| Lane | Verdict | Plan |
|---|---|---|
| Checkout | not applicable | `rollout_facts_models()` and `verify_rollout_facts_origin()` inspect facts JSON and loopback/Kyle HTTP responses, not checkout topology. |
| Harness | will test | Tests `codex install` (live `real_codex` probes in `tests/test_codex_review_run.py` against host `codex-cli 0.179.0`, plus `controls/counter-model-facts-fetch --strict` and `make codex-skills-check`); does not test `claude install` (facts route is Codex-only). |
| Driver | not applicable | Facts receipt route is invoked directly via `scripts/counter-model-receipt.py`, independent of wave driver. |
| Coordination | not applicable | No wave coordination or locking helper is modified. |
| CI provider | not applicable | Facts validation and negative controls run identically offline in Woodpecker CI; `real_codex` skips with named reason when `codex` is absent on PATH. |
| Project state | will test | Tests both `a repository that has adopted a feature's file or record` (real pre-#2235 corpus in `docs/measurements/counter-model/` plus 6-key historical and 8-key new facts receipts) and `one that has not` (fresh disposable git repos with no prior receipts). |
| Toolchain version | will test | Tests both `the host or container's installed versions` (host `codex-cli 0.179.0` live probes, `proxVMpretest50` full gate) and `ci's pinned uv and python` (Woodpecker CI offline suite + `--strict` controls with synthetic `9.9.9`/`0.167.1` packets and named `codex`-absent skip). |
| Clone shape | not applicable | `rollout_facts` validation does not perform partial-clone git object fetches. |
| Run location | not applicable | Runs locally on host and remotely on `proxVMpretest50` (both with `codex-cli 0.179.0`) and offline in CI image. |
| Gate target | not applicable | Receipt validation does not deploy or target external stacks. |
| Wave role state | not applicable | No wave registry or mailbox state is modified. |

