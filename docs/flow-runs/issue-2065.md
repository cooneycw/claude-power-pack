# Flow run record - issue #2065

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=d35784eb629b42b987861183bee125f9 -->
## Run 1

- Run-id:            d35784eb629b42b987861183bee125f9
- Run-start:         f20b7fcc66699f77d7d2e8c52405e0e3cb04f606
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065

### Section B evidence
Inspected `lib/copilot.py`, `scripts/copilot-run.py`, `scripts/flow-driver-capability.sh`, `.claude/commands/copilot/{ask,code_review}.md`, `.claude/commands/codex/{auto,exec,status,help}.md`, `.claude/command-word-budgets.tsv`, `docs/scripts/copilot-run.md`, `docs/commands-reference.md`, `controls/census.md`, `controls/copilot-run/{control.json,run-case.py,anchors/blind.py}`, `controls/flow-driver-capability/control.json`, `controls/antigravity-skill-build/codex-baseline.json`, `tests/fixtures/copilot/producer-kyle.fixture`, `tests/test_copilot.py`, `tests/test_driver_capability.py`, `scripts/codex-skill-sync.py`, `lib/antigravity_commands.py`, and `tests/test_antigravity_command_skills.py` at `f20b7fcc66699f77d7d2e8c52405e0e3cb04f606`. Confirmed `copilot` is already in `UNPACKAGED_FAMILIES` and `FAMILY_UNAVAILABLE`, `lib/copilot.py` and `scripts/flow-driver-capability.sh` are bundled into `codex/skills/`, and `tests/fixtures/copilot/producer-kyle.fixture` pins the committed Kyle `#3082` `/v1/status` shape. Zero live gateway calls will be made.

### Section C - the approved plan
1. `lib/copilot.py` - add strict unique-key JSON parsing (`strict_json_loads`), strict `/v1/status` schema/enabled/quota check (`validate_status_reply`, `check_status`), env-scrubbed one-shot execution in cwd (`exec_argv`, `parse_exec_stream`, `_run_child_process`, `run_exec`) with bounded non-blocking stdin prompt transport, process-group SIGTERM/SIGKILL cleanup independent of leader liveness, closed non-echoing diagnostics, and sealed gateway identity verification while preserving existing read-only `ask`/`code-review` guarantees untouched.
2. `scripts/copilot-run.py` - add `status` (plain + `--json`) and `exec` subcommands, unified exit-3 `--timeout` validation (duplicate/negative/non-finite/flag-swallowing), strict unique-key JSON in `validate_packet` preserving exit-4 ERROR semantics for missing keys, and zero token or raw stderr/response-body echoes.
3. `scripts/flow-driver-capability.sh` - declare `copilot:auto` (`implementation-only`, `web=no`, `container=no`, `meta=no`) cleanly separated for easy `#2057` merge.
4. `.claude/commands/copilot/status.md` - thin `/copilot:status` command invoking `copilot-run.py status`.
5. `.claude/commands/copilot/exec.md` - thin `/copilot:exec` one-shot command invoking `copilot-run.py exec` with stdin prompt and JSONL monitoring.
6. `.claude/commands/copilot/auto.md` - thin `/copilot:auto` delegated lifecycle driver with `#783`/`#877` capability contract, Step 2 `flow-driver-capability.sh check` preflight, non-bypassable Step 3 gate, `#735` execution fence, and `copilot-run.py exec` delegation.
7. `.claude/commands/copilot/help.md` - `/copilot:help` family overview covering all 6 commands with `#758` precondition split before `#783` capability note.
8. `.claude/command-word-budgets.tsv` - add exact word budgets for `copilot/{auto,exec,help,status}.md`.
9. `docs/scripts/copilot-run.md` - document `status`, `exec`, strict `/v1/status` validation, stdin transport, process-group cleanup, exit-3 timeout validation, and pending live Kyle `#3009` gateway capture.
10. `docs/commands-reference.md` - update Copilot section to list all 6 verbs (`ask`, `code_review`, `exec`, `auto`, `status`, `help`).
11. `controls/census.md` - update `copilot-run.py` (`controls/copilot-run`) row to cover `status`, `exec`, and `validate`.
12. `controls/copilot-run/control.json` - register new `status` and `exec` GOOD/BAD cases and updated constructed blind anchor digest.
13. `controls/copilot-run/run-case.py` - support `status` and `exec` local fake-gateway + fake-claude modes under `PYTHONOPTIMIZE=1` with stdout+stderr `forbid_refusal`, packet absence on `BAD`, full validation on `GOOD`, and explicit precondition checks without `assert`.
14. `controls/copilot-run/anchors/blind.py` - extend constructed blind anchor to answer `status` and `exec` as fake-success so it misses every new BAD case.
15. `controls/copilot-run/cases/good-status/case.fixture` - GOOD status case with fake gateway + fake claude.
16. `controls/copilot-run/cases/good-exec/case.fixture` - GOOD exec case verifying full packet & gateway identity.
17. `controls/copilot-run/cases/status-missing-env/case.fixture` - BAD status case refusing missing gateway env.
18. `controls/copilot-run/cases/status-disabled/case.fixture` - BAD status case refusing disabled gateway without echoing body.
19. `controls/copilot-run/cases/status-quota-exhausted/case.fixture` - BAD status case refusing `remainingRequests == 0` without echoing body.
20. `controls/copilot-run/cases/status-schema-unverified/case.fixture` - BAD status case refusing unverified/duplicate-key status schema without echoing body.
21. `controls/copilot-run/cases/exec-token-leak/case.fixture` - BAD exec case refusing child token echo on stdout/stderr with packet absent.
22. `controls/copilot-run/cases/exec-web-tool/case.fixture` - BAD exec case refusing WebFetch/WebSearch tool use with packet absent.
23. `controls/copilot-run/cases/exec-bad-timeout/case.fixture` - BAD exec case refusing invalid `--timeout` exit 3 before launch with packet absent.
24. `controls/copilot-run/cases/exec-generic-failure-no-raw-stderr/case.fixture` - BAD exec case refusing non-zero child exit without echoing raw stderr and with packet absent.
25. `controls/antigravity-skill-build/codex-baseline.json` - update `attributed_input_delta` for bundled `lib/copilot.py` and `scripts/flow-driver-capability.sh` outputs.
26. `tests/test_copilot.py` - unit, fake-gateway, stdin large-prompt (>185 KB), process-group cleanup, strict JSON/status/exec, and CLI `--timeout` tests.
27. `tests/test_driver_capability.py` - extend capability derivation, list/json, roster annotation, and copilot-specific checks to `copilot:auto`.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos, non-repo cwd for exec, and linked worktree fixtures |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) in `scripts/flow-driver-capability.sh`, `tests/test_driver_capability.py`, and `controls/flow-driver-capability` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (git checkout with existing Copilot/receipt fixtures) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | will test - a fresh role registered with `--driver copilot:auto` in `flow-wave-registry.sh`; a released role returning to work not covered here |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 temp home and existing read-only snapshot controls |
| Home and temporary paths | will test - env-scrubbed private temp home, `TMPDIR` inside git refusal, and self-cleaning disposable `TMPDIR` pytest execution |
| Tool discovery | will test - fake `claude` on PATH and missing `claude` refusal |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/{ask,code_review,exec,auto,status,help}.md`, `scripts/copilot-run.py`, `scripts/flow-driver-capability.sh`, `scripts/flow-wave-registry.sh`, `scripts/counter-model-receipt.py`, and `controls/copilot-run` consume `lib/copilot.py` and `scripts/flow-driver-capability.sh`.

<!-- flow-run n=2 id=c2523f996157484782c7738a0d0b4739 -->
## Run 2

- Run-id:            c2523f996157484782c7738a0d0b4739
- Run-start:         96aa194e8a313815d6e30e3215b8d88b03dbd16a
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-2

### Section B evidence
Inspected all 9 Host Codex Pass 1 review findings against `96aa194e8a313815d6e30e3215b8d88b03dbd16a` in `lib/copilot.py`, `scripts/copilot-run.py`, `scripts/delegated-core-vendor.py`, `scripts/check-driver-parity.py`, `templates/delegated-driver-values/codex.md`, `docs/agents/driver-parity.json`, `.claude/commands/copilot/auto.md`, `controls/copilot-run/{run-case.py,anchors/blind.py,control.json}`, `controls/delegated-core-vendor/`, `controls/driver-parity/`, `tests/test_copilot.py`, `tests/test_driver_capability.py`, and `tests/test_driver_parity.py`. Zero live gateway calls will be made.

### Section C - the approved plan
1. `lib/copilot.py` - address Pass 1 findings 1, 2, 4, 5, 8: restrict `premium.state` to closed vocabulary (`{"known", "unknown", "exhausted"}`), enforce closed event and content-block allowlists rejecting `web_search_tool_result`/`web_fetch_tool_result`/object-valued types in `parse_exec_stream` and `parse_child_stream`, catch `OverflowError` in `validate_timeout`, inspect raw candidate temp env vars (`TMPDIR`/`TEMP`/`TMP`/`tempfile.tempdir`) lexically and physically BEFORE probing any directory in `private_temporary`, and bound all quota/scope integer fields and sums before formatting or serialization.
2. `scripts/copilot-run.py` - set `allow_abbrev=False` on every parser, unify `--timeout` validation (catching `--timeout --help` as exit 3), and enforce credential-free status output.
3. `scripts/delegated-core-vendor.py` - enroll `copilot` in `DRIVERS`.
4. `scripts/check-driver-parity.py` - enroll `copilot` in `DRIVERS`.
5. `templates/delegated-driver-values/copilot.md` - Copilot slot values for canonical delegated lifecycle rendering (`reconcile` -> `read-issue` -> `begin-run` -> `approve`, `copilot-run.py exec`, gateway-log receipt, quality gates).
6. `.claude/commands/copilot/auto.md` - rendered from `templates/delegated-driver-core.md` + `templates/delegated-driver-values/copilot.md` so plan approval and full 8-step parity hold.
7. `.claude/command-word-budgets.tsv` - update word budget for rendered `copilot/auto.md`.
8. `docs/agents/driver-parity.json` - add all 24 `copilot` parity entries matching the canonical lifecycle.
9. `controls/copilot-run/run-case.py` - enforce full type-sensitive `copilot-status/1` projection (rejecting bool-as-int and missing keys) and full `copilot-exec/1` version/records/stream/tool/answer agreement on `GOOD` verdicts under `PYTHONOPTIMIZE=1`.
10. `controls/copilot-run/anchors/blind.py` - emit matching `records` in constructed blind exec output so it agrees on `good-exec` while missing all `BAD` cases.
11. `controls/copilot-run/control.json` - update constructed anchor SHA-256.
12. `controls/delegated-core-vendor/cases/good-matching/templates/delegated-driver-values/copilot.md` - add `copilot` miniature fixture values for good control.
13. `controls/delegated-core-vendor/cases/good-matching/.claude/commands/copilot/auto.md` - add `copilot` miniature fixture doc for good control.
14. `controls/delegated-core-vendor/cases/bad-drifted/templates/delegated-driver-values/copilot.md` - add `copilot` miniature fixture values for bad control.
15. `controls/delegated-core-vendor/cases/bad-drifted/.claude/commands/copilot/auto.md` - add `copilot` miniature fixture doc for bad control.
16. `controls/driver-parity/run-case.py` - include `copilot` in `DRIVERS`.
17. `controls/driver-parity/base-tree/.claude/commands/copilot/auto.md` - add `copilot` fixture doc in driver-parity base tree.
18. `controls/driver-parity/base-tree/docs/agents/driver-parity.json` - add `copilot` fixture entries in driver-parity base tree.
19. `controls/driver-parity/base-tree/scripts/delegated-core-vendor.py` - include `copilot` in base-tree `DRIVERS`.
20. `controls/driver-parity/base-tree/scripts/codex-skill-sync.py` - include `copilot` in base-tree `UNPACKAGED_FAMILIES`.
21. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `lib/copilot.py` hashes in `attributed_input_delta`.
22. `tests/test_copilot.py` - add Pass 2 regression tests for all findings (closed `premium.state`, web-result block refusal, executable `/copilot:auto` plan-approval lifecycle sequence, `--time` / `--timeout --help` / `10**400` overflow, zero-probe `TMPDIR` `st_mtime_ns` preservation, GOOD control strictness under `PYTHONOPTIMIZE=1`, oversized 4300-digit quota refusal).
23. `tests/test_driver_capability.py` - tighten `test_copilot_driver_spellings_canonicalize` to require `FLOW_DRIVER: known` and expected capability fields.
24. `tests/test_driver_parity.py` - include `copilot` in explicit parametrized driver tests.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos, non-repo cwd for exec, zero-probe TMPDIR in protected git worktrees, and linked worktree fixtures |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) across `flow-driver-capability.sh`, `delegated-core-vendor.py`, and `check-driver-parity.py` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (git checkout with flow-plan-record + Copilot fixtures) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | will test - a fresh role registered with `--driver copilot:auto` in `flow-wave-registry.sh`; a released role returning to work not covered here |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 temp home, zero-probe git metadata mtime preservation, and read-only snapshot controls |
| Home and temporary paths | will test - env-scrubbed private temp home, lexical+physical TMPDIR refusal before probe, and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | will test - fake `claude` on PATH and missing `claude` refusal |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/{ask,code_review,exec,auto,status,help}.md`, `scripts/copilot-run.py`, `scripts/flow-driver-capability.sh`, `scripts/delegated-core-vendor.py`, `scripts/check-driver-parity.py`, `controls/copilot-run`, `controls/driver-parity`, and `controls/delegated-core-vendor` consume these changes.

<!-- flow-run n=3 id=dab7528e116d4147af0fd70e066cc0b9 -->
## Run 3

- Run-id:            dab7528e116d4147af0fd70e066cc0b9
- Run-start:         32e0cacd99ead598cee635fde457b776c51745c6
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-3

### Section B evidence
Inspected all 5 Host Codex Pass 2 findings against `32e0cacd99ead598cee635fde457b776c51745c6` in `scripts/counter-model-receipt.py`, `templates/delegated-driver-values/copilot.md`, `.claude/commands/copilot/auto.md`, `lib/copilot.py`, `controls/copilot-run/run-case.py`, and `tests/test_copilot.py`. Zero live gateway calls will be made.

### Section C - the approved plan
1. `lib/copilot.py` - address Pass 2 findings 2 and 3: resolve raw temp paths physically BEFORE lexical normalization (catching symlink-loop `RuntimeError`/`OSError` into `CopilotUnavailable`) and inspect fallback default temp dirs without probing/writing; validate nested `tool_result.content` list items against a closed schema (`text`, `image`, `document`) refusing `server_tool_use`/`web_search_tool_result`/`web_fetch_tool_result`/object-valued types.
2. `scripts/counter-model-receipt.py` - add `--implementer-gateway-log` accepting verified `copilot-exec/1` packets (`verb == "exec"`, `version == 1`, live own-session gateway refetch + `parse_exec_stream` + `gateway_identity`) while refusing `code-review` packets as implementer and `exec` packets as reviewer.
3. `templates/delegated-driver-values/copilot.md` - pass `--implementer-gateway-log "$COPILOT_OUTPUT" --reviewer-session-id "$CLAUDE_CODE_SESSION_ID"` in Step 5.
4. `.claude/commands/copilot/auto.md` - regenerate from `templates/delegated-driver-core.md` + `templates/delegated-driver-values/copilot.md`.
5. `.claude/command-word-budgets.tsv` - update word budget for regenerated `copilot/auto.md`.
6. `controls/copilot-run/run-case.py` - apply production bounds (`MAX_SCOPE_INT`/`MAX_QUOTA_INT`), strict `str` type guard before `in PREMIUM_STATES` (preventing `TypeError` on list), and `premium_state != "exhausted"` consistency on `GOOD` status verdicts under `PYTHONOPTIMIZE=1`.
7. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `lib/copilot.py` and `scripts/counter-model-receipt.py` (+ derived `SHA256SUMS`) hashes in `attributed_input_delta`.
8. `tests/test_copilot.py` - add Pass 3 regression tests for all 5 findings (end-to-end Step 5 `copilot-run.py exec` -> `counter-model-receipt.py write --implementer-gateway-log ... --reviewer-session-id ...` -> `validate`; physical-before-lexical symlink + looping symlink `TMPDIR` + zero-probe fallback; nested `tool_result.content` prohibited/malformed blocks; GOOD status control bounds/exhausted/list `premium_state`; executable `compliance` agreement + divergence).

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including `<symlink>/../scratch` physical-before-lexical `TMPDIR` and symlink loop refusal) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) across `delegated-core-vendor.py` and `check-driver-parity.py` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (end-to-end Step 5 counter-model receipt write + validate and `flow-plan-record.py compliance` agreement/divergence) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes in Pass 3 |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 temp home and zero-probe temp selection |
| Home and temporary paths | will test - physical-before-lexical `TMPDIR` resolution, symlink-loop refusal, zero-probe fallback dirs, and self-cleaning disposable `TMPDIR` pytest execution |
| Tool discovery | will test - fake `claude` on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/auto.md`, `scripts/counter-model-receipt.py`, `scripts/copilot-run.py`, and `controls/copilot-run` consume these changes.

<!-- flow-run n=4 id=c280463b8b544a358819d305e45081f8 -->
## Run 4

- Run-id:            c280463b8b544a358819d305e45081f8
- Run-start:         bfebce2b6915cad0b96ae693001c9ac85591478a
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-4

### Section B evidence
Inspected all 5 remaining Host Codex Pass 3 findings against `bfebce2b6915cad0b96ae693001c9ac85591478a` in `templates/delegated-driver-values/copilot.md`, `.claude/commands/copilot/auto.md`, `scripts/counter-model-receipt.py`, `lib/copilot.py`, and `tests/test_copilot.py`. Zero live gateway calls will be made.

### Section C - the approved plan
1. `lib/copilot.py` - address Pass 3 findings 2, 3, 4, and 5: record git checkout context (`source: {root, head_before}`) in `run_exec` packets when executed inside a git repository; enforce iterative `MAX_JSON_DEPTH = 128` inside `strict_json_loads`; unconditionally check BOTH physical and normalized lexical paths in `_check_temp_candidate` (catching checkout-local `alias/../scratch`); and strictly validate `image`/`document` `source` payload variants in `_validate_user_part` (exact allowed source types/keys, string fields, and nested `document.source.content` item validation refusing embedded `server_tool_use`/`web_*` blocks).
2. `scripts/counter-model-receipt.py` - address Pass 3 findings 2 and 3: parse gateway packets with `copilot.strict_json_loads()` (rejecting duplicate keys, nonstandard constants, `RecursionError`, and >128 nesting cleanly); bind `--implementer-gateway-log` to the implementing checkout by verifying packet-level `identity` matches authenticated `gateway_identity`, physical `cwd` lives inside the implementing worktree (`git rev-parse --show-toplevel`), `source.root` matches the worktree root, and `source.head_before` is an ancestor of the reviewed HEAD; record host-path-free `cwd_rel` + `head_before` in `implementer_evidence` and validate them structurally in `_validate_adapters`.
3. `templates/delegated-driver-values/copilot.md` - bind `COPILOT_OUTPUT` in `FIX_REEXEC`/`FIX_PAYLOAD_CHECK` and update `STEP5_RECEIPT` to capture before/after `review-tree` observations and invoke `write` with `--head "$(git rev-parse HEAD)"`, `--review-tree`, `--review-limitation network-unprobed`, followed by `validate --dir docs/measurements/counter-model --required`.
4. `.claude/commands/copilot/auto.md` - bind `COPILOT_OUTPUT` in Step 4 and regenerate canonical Step 5/6 slots via `scripts/delegated-core-vendor.py --write`.
5. `.claude/command-word-budgets.tsv` - update word budget for regenerated `copilot/auto.md`.
6. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `lib/copilot.py` and `scripts/counter-model-receipt.py` (+ derived `SHA256SUMS`) hashes in `attributed_input_delta`.
7. `tests/test_copilot.py` - add red-on-`bfebce2b` regression tests for all 5 findings: execute the actual documented Step 5 bash block from `.claude/commands/copilot/auto.md` through `validate --required`; refuse cross-checkout exec packet reuse, contradictory packet `identity`, and non-ancestor `head_before`; refuse duplicate `verb` keys and 1,500-level nesting without `RecursionError`; refuse checkout-local `alias/../scratch` resolving outside checkout; refuse empty `image.source`, list-valued `source.type`, and nested `server_tool_use` inside `document.source`.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including checkout-local `alias/../scratch` lexical+physical containment and cross-checkout exec packet refusal) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) across `delegated-core-vendor.py` and `check-driver-parity.py` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (actual documented Step 5 bash receipt write + `validate --required`) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes in Pass 4 |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 temp home and zero-probe temp selection |
| Home and temporary paths | will test - unconditional physical+lexical `TMPDIR` containment, symlink-loop refusal, and self-cleaning disposable `TMPDIR` pytest execution |
| Tool discovery | will test - fake `claude` on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/auto.md`, `scripts/counter-model-receipt.py`, `scripts/copilot-run.py`, and `controls/copilot-run` consume these changes.

<!-- flow-run n=5 id=89a111c82a40429f9eb7af2611283670 -->
## Run 5

- Run-id:            89a111c82a40429f9eb7af2611283670
- Run-start:         f9d0f18216435474a314985d68b604bc7a68c639
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-5

### Section B evidence
Inspected all 6 remaining Host Codex Pass 4 findings against `f9d0f18216435474a314985d68b604bc7a68c639` in `.claude/commands/copilot/auto.md`, `templates/delegated-driver-values/copilot.md`, `scripts/counter-model-receipt.py`, `lib/copilot.py`, and `tests/test_copilot.py`. Zero live gateway calls will be made.

### Section C - the approved plan
1. `lib/copilot.py` - address Pass 4 findings 4 and 6: capture post-exec worktree tree OID (`source.tree_after`) using a disposable `GIT_INDEX_FILE` inside `run_exec` so unrelated commits on another branch from the same base cannot reuse the packet; enforce closed allowed-key sets on outer `text`/`image`/`document` blocks and nested `document.source.content` `text`/`image` blocks inside `_validate_user_part`.
2. `scripts/counter-model-receipt.py` - address Pass 4 findings 2, 4, and 5: add `--file` to `validate` so a single new receipt can be checked with `--required` without failing on historical enrolled receipts; require `source.tree_after` to match `git rev-parse <target_head>^{tree}` in `_gateway_implementer_checkout_binding` and record/validate `tree_after` in `implementer_evidence`; require `packet_cwd` to be an existing directory strictly inside the worktree (`--is-inside-work-tree == true`, never a regular file, nonexistent path, or `.git` descendant); enforce strict bounded relative POSIX path syntax (no leading `/`, no `..`, no backslashes or drive letters) on `cwd_rel`.
3. `templates/delegated-driver-values/copilot.md` - address Pass 4 findings 1, 2, and 3: move pre-review `review-tree --output` into `STEP5_EMPHASIS` (BEFORE review starts), persist handoff paths under a deterministic external state dir `${TMPDIR:-/tmp}/copilot-auto-issue-${ISSUE_NUM}` with explicit per-shell variable bindings, pass `--required` on `write`, fail fast with `set -euo pipefail`, validate only `$NEW_RECEIPT` with `validate --file "$NEW_RECEIPT" --required`, validate the full directory without `--required`, and stage `$NEW_RECEIPT` only after validation succeeds; update `FIX_REEXEC`/`FIX_PAYLOAD_CHECK` with explicit per-shell bindings and `latest-exec.path` handoff.
4. `.claude/commands/copilot/auto.md` - bind explicit per-shell variables and persist `latest-exec.path` in Step 4, and regenerate canonical Step 5/6 slots via `scripts/delegated-core-vendor.py --write`.
5. `.claude/command-word-budgets.tsv` - update word budget for regenerated `copilot/auto.md`.
6. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `lib/copilot.py` and `scripts/counter-model-receipt.py` (+ derived `SHA256SUMS`) candidate digests in `attributed_input_delta`.
7. `tests/test_copilot.py` - add red-on-`f9d0f182` regression tests for all 6 findings: execute Step 4, Step 5 pre-review, and Step 5 post-review in **separate fresh shells** with an existing historical receipt in `docs/measurements/counter-model/`; refuse branch-switch unrelated-commit packet reuse; refuse regular-file/nonexistent/`.git`-descendant `cwd` and Windows-path `cwd_rel`; refuse unexpected extra keys on outer `image`/`document` and nested `document` `text`/`image` blocks.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including branch-switch unrelated-commit refusal, invalid `cwd` file/nonexistent/`.git` refusal, and Windows-path `cwd_rel` refusal) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) across `delegated-core-vendor.py` and `check-driver-parity.py` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (separate-shell Step 4 + Step 5 pre-review + Step 5 post-review with a pre-existing historical receipt in `docs/measurements/counter-model/`) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes in Pass 5 |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 temp state dir and disposable GIT_INDEX_FILE tree capture |
| Home and temporary paths | will test - separate-shell external state dir handoff, unconditional physical+lexical TMPDIR containment, and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | will test - fake `claude` on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/auto.md`, `scripts/counter-model-receipt.py`, `scripts/copilot-run.py`, and `controls/copilot-run` consume these changes.

<!-- flow-run n=6 id=8cde72fc59d14e5fb0a99bae0ae4f282 -->
## Run 6

- Run-id:            8cde72fc59d14e5fb0a99bae0ae4f282
- Run-start:         40cf535a30350b17d3a0a745f9017d1df54f553e
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-6

### Section B evidence
Inspected all 3 remaining Host Codex Pass 5 findings against `40cf535a30350b17d3a0a745f9017d1df54f553e` in `scripts/counter-model-receipt.py`, `lib/copilot.py`, `templates/delegated-driver-values/copilot.md`, `.claude/commands/copilot/auto.md`, and `tests/test_copilot.py`. Zero live gateway calls will be made.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - in `_validate_adapters`, require `implementer_evidence.tree_after` to match the recorded reviewed artifact `tree_observation` (`before.tree` and `after.tree`, plus `before.head` / `after.head == target_head` when no `plan_record_move` is present) so replacing `tree_after` with an unrelated 40-hex digest fails validation.
2. `lib/copilot.py` - in `run_exec`, refuse (`CopilotUnavailable`, exit 3, no packet written) when an implementing Git checkout was established (`git_context is not None`) and `_exec_git_tree_snapshot` fails to capture `tree_after`, while preserving greenfield non-repo `exec` support.
3. `templates/delegated-driver-values/copilot.md` - in both Step 5 pre-review (`STEP5_EMPHASIS`) and Step 5 post-review (`STEP5_RECEIPT`), fail closed with an explicit stderr message and `exit 1` when `docs/measurements/counter-model` exists (enrolled repo) and `counter-model-receipt.py` is absent at both candidate paths.
4. `.claude/commands/copilot/auto.md` - regenerate canonical Step 5 blocks via `scripts/delegated-core-vendor.py --write`.
5. `.claude/command-word-budgets.tsv` - update word budget for regenerated `copilot/auto.md`.
6. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `lib/copilot.py` and `scripts/counter-model-receipt.py` (+ derived `SHA256SUMS`) candidate digests in `attributed_input_delta`.
7. `tests/test_copilot.py` - add red-on-`40cf535a` regression tests for all 3 findings: tampered unrelated 40-hex `implementer_evidence.tree_after` fails `validate --file --required`; failed post-exec git tree snapshot in a Git checkout exits 3 with no packet written (while greenfield non-repo `exec` still passes); and both Step 5 bash blocks exit non-zero in an enrolled repo lacking `counter-model-receipt.py`.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures (including failed git tree snapshot refusal in Git checkout vs greenfield non-repo exec) |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`tests/test_antigravity_command_skills.py`, `make antigravity-skills-check`); claude install not covered until live host install |
| Driver | will test - /flow:auto and delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`) across `delegated-core-vendor.py` and `check-driver-parity.py` |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (tampered `tree_after` validation refusal and missing-helper enrolled-repo refusal in both Step 5 blocks) and one that has not (greenfield non-repo cwd for `exec`) |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes in Pass 6 |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - private 0700 state dir and disposable GIT_INDEX_FILE tree snapshot |
| Home and temporary paths | will test - separate-shell external state dir handoff and self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | will test - fake `claude` on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `.claude/commands/copilot/auto.md`, `scripts/counter-model-receipt.py`, `scripts/copilot-run.py`, and `controls/copilot-run` consume these changes.

<!-- flow-run n=7 id=258fe014a0d94a0aba2294084e323eb8 -->
## Run 7

- Run-id:            258fe014a0d94a0aba2294084e323eb8
- Run-start:         61d58e14eec5ac65a13707fcd68f288726fe406a
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2065 pass-7

### Section B evidence
Inspected the single remaining Host Codex Pass 6 finding against `61d58e14eec5ac65a13707fcd68f288726fe406a` in `scripts/counter-model-receipt.py` (`_validate_adapters` lines 3098-3120). Zero live gateway calls will be made.

### Section C - the approved plan
1. `scripts/counter-model-receipt.py` - move the gateway implementer `tree_after` vs `tree_observation` check outside `if "tree_observation" in artifact:` so `tree_observation` matching `target_head` and `tree_after` is unconditionally required on gateway implementer receipts without `plan_record_move` in both required and non-required `validate`.
2. `controls/antigravity-skill-build/codex-baseline.json` - refresh bundled `scripts/counter-model-receipt.py` (+ derived `SHA256SUMS`) candidate digests in `attributed_input_delta`.
3. `tests/test_copilot.py` - add a red-on-`61d58e14` regression case stripping `tree_observation` and substituting an unrelated 40-hex `tree_after`, asserting ordinary `validate --file` (without `--required`) fails nonzero.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - main checkout and linked worktree fixtures |
| Harness | will test - codex install (`make codex-skills-check`, `tests/test_antigravity_codex_parity.py`) and AGY inventory (`make antigravity-skills-check`); claude install not covered until live host install |
| Driver | not applicable - no delegated driver template changes in Pass 7 |
| Coordination | not applicable - no wave coordination protocol changes |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | will test - a repository that has adopted a feature's file or record (`validate --dir docs/measurements/counter-model` across all committed historical receipts plus non-required `validate --file` refusal when `tree_observation` is stripped) and one that has not |
| Toolchain version | will test - the host or container's installed versions (`pytest`, `ruff`, `mypy`, `validate --dir`); ci's pinned uv and python not covered until PR |
| Clone shape | not applicable - local repos and temp directories only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - no file permission changes |
| Home and temporary paths | will test - self-cleaning disposable TMPDIR pytest execution |
| Tool discovery | will test - fake `claude` on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `scripts/counter-model-receipt.py` and `.claude/commands/copilot/auto.md` consume these changes.
