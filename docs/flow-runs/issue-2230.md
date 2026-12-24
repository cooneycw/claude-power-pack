# Flow run record - issue #2230

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=631babe4605841069a8d8b79890f9906 -->
## Run 1

- Run-id:            631babe4605841069a8d8b79890f9906
- Run-start:         75a689cbabb41275431ee9d9eb69ad9af3b48760
- Issue:             #2230
- Base SHA:          75a689cbabb41275431ee9d9eb69ad9af3b48760
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (GATE: GO-WITH-CONDITIONS #2230, outbox-worker-04.md rev 57, effective on #2220 merge rev 58)
- Recorded at:       2026-12-24T16:33:00Z

### Section B evidence
- Base `75a689cb` (`#2220` merged): `lib/agy_run.py` records `agy_version` and `agy_version_measured` in `agy-run/1` and `agy-run-exec/1` packets, and `lib/claude_run.py` records `cli_version` in `claude-run/1` packets.
- `lib/counter_model/agy.py` and `lib/counter_model/claude.py` read only native JSONL transcripts, which carry no CLI version; committed receipts record no bound CLI version or AGY `measured` flag.
- Documented callers traced: `.claude/commands/claude/code_review.md` (budget 227) passes `--reviewer-session-id` manually; `.claude/commands/agy/code_review.md` (budget 268) carries stale pre-`#1886` prose; `flow/auto.md` and `flow/finish.md` use `codex-review-run.sh` (Codex reviewer).

### Section C - the approved plan
1. `lib/counter_model/adapter.py` - shared strict JSON run-packet snapshot/loading helper (symlink-refusing, single-read sha256/bytes, duplicate-key and nesting-depth guarded) keeping `verify_adapter_result` anti-fabrication intact (transcript remains last source).
2. `lib/counter_model/agy.py` - optional bound `agy_packet` handling in `AgyAdapter.derive()` (validates via `agy_run.validate_packet` / `validate_exec_packet`, cross-checks conversation_id, role/command, and `source.head` when present; prepends packet to `sources[0]`; emits `run_packet`, `cli_version`, `cli_version_measured`).
3. `lib/counter_model/claude.py` - optional bound `claude_packet` handling in `ClaudeAdapter.derive()` (validates via `claude_run.validate_packet`, cross-checks `session_id`, `command`, `provenance`, `model`, and `source.head` when present; prepends packet to `sources[0]`; emits `run_packet`, `cli_version`).
4. `lib/counter_model/MANIFEST.sha256` - recomputed sha256 hashes for modified modules.
5. `scripts/counter-model-receipt.py` - add `--reviewer-agy-packet`, `--implementer-agy-packet`, `--reviewer-claude-packet` on `write` (usable standalone by auto-resolving conversation/session id + `claude_projects_dir`, or alongside existing selectors with cross-check) and on `validate` (re-reads packet and refuses sha256/version/measured/id mismatch); update `_validate_role_adapter_evidence` (optional all-or-nothing in schema 5, `len(sources) == 2` when bound, no retroactive `AGY_MEASURED_VERSIONS` re-judging offline, refuse `cli_version_measured` on non-AGY); surface `cli_version` / `cli_version_measured` in `render` when present.
6. `.claude/commands/agy/code_review.md` - update documented receipt-write path to pass `--reviewer-agy-packet` within existing `.claude/command-word-budgets.tsv` cap (before/after word counts reported before commit).
7. `.claude/commands/claude/code_review.md` - update documented receipt-write path to pass `--reviewer-claude-packet` within existing `.claude/command-word-budgets.tsv` cap (before/after word counts reported before commit).
8. `docs/agents/counter-model-evidence.md` - document bound run-packet fields, trust boundary, and why offline `validate` does not re-judge historical `cli_version_measured` against future `AGY_MEASURED_VERSIONS`.
9. `docs/scripts/counter-model-receipt.md` - document `--reviewer-agy-packet`, `--implementer-agy-packet`, and `--reviewer-claude-packet` on `write` and `validate`.
10. `tests/test_counter_model_packet_version.py` - RED-first tests for AGY `9.9.9` unmeasured & measured, Claude packet binding, offline & live `validate` disagreement refusals, symlink/corrupt/mismatched-id/head refusals, and `validate --dir` over all 665+ committed receipts.
11. `controls/counter-model-agy/control.json` - add packet-bound GOOD/BAD cases without modifying any existing anchor.
12. `controls/counter-model-agy/run-case.py` - exercise packet-bound GOOD/BAD cases in `controls/counter-model-agy`.
13. `controls/antigravity-skill-build/codex-baseline.json` - branch-local for review; cleanly re-derived at queue turn.

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test - main checkout and linked worktree |
| Harness | will test - claude install and codex install (AGY, Claude, and Codex receipt paths) |
| Driver | not applicable - no wave/lifecycle driver semantics changed |
| Coordination | not applicable - no Kyle or wave registry code touched |
| CI provider | will test - Woodpecker PR pipeline |
| Project state | will test - a repository that has adopted a feature's file or record (665+ committed receipts) and one that has not (fresh disposable fixture repo) |
| Toolchain version | will test - the host or container's installed versions (stdlib Python + stub AGY `9.9.9` and Claude CLI) and ci's pinned uv and python in Woodpecker CI |
| Clone shape | will test - a full clone with all refs, depth-1, and depth-1 with filter=tree:0 (CI shape lanes) |
| Run location | will test - invoked from the cpp root and from another directory (`--dir` / `--file`) |
| Gate target | not applicable - no consumer gate runner change |
| Wave role state | not applicable - no wave registry change |
| CI shape identity | will test - demonstrated by the PR pipeline, recorded in the PR body (rev 53) |
| Source permissions | will test - umask 0022 and 0002 |
| Home and temporary paths | will test - disposable `tmp_path` homes and packet paths outside checkout |
| Tool discovery | not applicable - offline stdlib Python receipt writer/validator |
| CI environment | will test - CI unset and CI=true |

### Readers
- Reader: `lib/counter_model/adapter.py` (`verify_adapter_result` verifies all `sources`/`observed_paths` bytes/sha256 and grounds served models in `sources[-1]` transcript while packet stays at `sources[0]`)
- Reader: `lib/counter_model/agy.py` (`AgyAdapter.derive` and `load_bound_agy_packet` consume preloaded packet snapshots, validate AGY version/measured/patch bindings, and keep transcript last)
- Reader: `lib/counter_model/claude.py` (`ClaudeAdapter.derive` and `load_bound_claude_packet` consume preloaded packet snapshots, enforce trusted projects root + model/patch bindings, and keep transcript last)
- Reader: `scripts/counter-model-receipt.py` (`write`, `validate`, `render`, `enrolment`)
- Reader: `scripts/flow-finish-gate.sh` (`--enrolment-only`)
- Reader: `scripts/flow-helpers-install.sh` (`lib/counter_model/MANIFEST.sha256` verification)
- Reader: `tests/test_counter_model_packet_version.py`, `tests/test_counter_model_adapter.py`, `tests/test_counter_model_agy.py`, `tests/test_counter_model_agy_unmeasured.py`, `tests/test_counter_model_schema_versions.py`, `tests/test_counter_model_review.py`, `tests/test_counter_model_delta_base.py`
- Reader: `controls/counter-model-*` (all 15 controls), `controls/pinned-enrolment*`, `controls/flow-helpers-install`, `controls/antigravity-skill-build`
