# Lanes demonstrated - issue #2105

The implementation commits (2c2bc489, d380ad7a) are an Antigravity (Gemini)
session's; the review-fix commits after the plan record are a Claude session's.
Live rows were measured against claude 2.1.322 on the code after the second
counter-model pass (shape allowlist for `rate_limit_info`). No credential,
account, host name or answer text is recorded here; values are recorded as
their types.

<!-- lanes-demonstrated run=a77554e79ccf4945a2e2d3b3f36d3e53 plan=b24dad7b02eed2df5ac97fff0fface4058a8186f978166d04bdeeab9e0a8e055 -->

| Lane | What was demonstrated |
|---|---|
| Checkout | passed - linked worktree: the `good-rate-limit-event` control case runs with `linked_worktree: true` and an emission witness (`expect_rate_limit_events: 1`); with its frames removed the case reports ERROR, not GOOD. The live `ask` below also ran from a linked worktree. Main checkout: not covered (no install path changes). |
| Harness | passed - Claude install: live `claude-run.py ask --root .` exited 0 (`CLAUDE_RUN: answered; model claude/claude-opus-5-5; provenance stream-verified`, tools `Read DONE`), and `claude-run.py validate` on that packet exited 0 (`CLAUDE_RUN: valid`). A direct `claude -p --output-format stream-json --verbose` run of the same CLI emitted `system x4, assistant, rate_limit_event, result`; the event's keys were `rate_limit_info, session_id, type, uuid` and its info shape was `status:str, resetsAt:int, rateLimitType:str, overageStatus:str, overageDisabledReason:str, isUsingOverage:bool, unifiedWindows:{seven_day:{utilization:float, resetsAt:int, status:str}}`, which `_rate_limit_info_ok` accepts (re-checked against the captured frame after the post-pass-4 window-container fix). Codex install: not covered - no skill text changes. |
| Toolchain version | passed - the host's installed Python and uv ran `tests/test_claude_run.py` (87 passed) and the `claude-run` negative control (PASS). CI's pinned uv and Python: not covered until PR CI. |
| Run location | passed - every command above was invoked from the CPP root of the linked worktree. Another directory: not covered (no path resolution changes). |

## Readers of the changed output

Searched with `grep -rln "parse_stream\|stream_violations\|claude_run\b\|claude-run.py"` over `scripts/ lib/ tests/ controls/ .claude/commands/`; it finds the known readers `scripts/claude-run.py` and the two `/claude:*` command documents. The hits in `lib/agy_run.py`, `lib/qwen_run.py` and `lib/host_update/probe_native.py` are their own same-named parsers and do not import `claude_run`.

| Reader | Answer |
|---|---|
| Reader: `_judge()` / `stream_violations()` in `lib/claude_run.py` (consume the parser's tool facts) | tested against real output - `test_parse_stream_omitted_tool_result_is_error_defaults_to_done` feeds `parse_stream` facts to `stream_violations` (Read passes, Bash violates) |
| Reader: `validate_packet()` and the `claude-run.py` CLI (`ask`, `validate`) | tested against real output - the live `ask` and `validate` rows above; the `claude-run` control drives the real CLI against the fake |
| Reader: `/claude:ask` and `/claude:code_review` command documents (branch on `CLAUDE_RUN:` answered/refused) | reader unchanged - the verdict lines and exit codes are the same; only which streams reach `answered` widened |
| Reader: `controls/claude-run/run-case.py` | tested against real output - the control runs the real runner; its new emission witness is shown failing with zero frames |
| Reader: `scripts/flow-helpers-install.sh` (bundles `lib/claude_run.py` and checks `claude_run.MANIFEST.sha256`) | tested against real output - `tests/test_claude_run.py` installs the bundle and checks the re-pinned digest |
| Reader: `scripts/codex-skill-sync.py`, `tests/test_antigravity_codex_parity.py` (codex baseline attribution of the changed bundle) | tested against real output - re-attributed in `controls/antigravity-skill-build/codex-baseline.json`; `tests/test_antigravity_codex_parity.py` passed and the `antigravity-skill-build` control reported PASS |
| Reader: `tests/test_host_update_command.py` (compares the built Codex candidate inventory, which carries `lib/claude_run.py`, against the attributed `codex-baseline.json` rows) | tested against real output - it builds the real candidates and requires every changed member to equal its attributed `candidate`; passed under umask 022 after the re-attribution at each `lib/claude_run.py` change |
| Reader: `scripts/check-negative-controls.py` (reads `controls/claude-run/control.json` and each case's verdict line) | tested against real output - `--strict --control controls/claude-run` reported REGISTERED 1, PASS with the two rate-limit cases |
| Reader: `controls/claude-run/fake-claude.py.tmpl` (reads the new `rate_limit_events` scenario field and writes the emission witness) | tested against real output - `test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames` runs the real control: GOOD intact, ERROR with the frame retyped to `system` or removed |
| Reader: `tests/test_flow_helpers_install.py` (installs the bundle with `lib/claude_run.py` and `claude_run.MANIFEST.sha256`) | tested against real output - it copies the changed module and checks the re-pinned manifest; passed |
| Reader: `controls/antigravity-skill-build/tools/attribute-input-delta.py` (reads the baseline's candidate rows and the built members) | tested against real output - it derived the 4 changed rows from the real build at each `lib/claude_run.py` change and wrote them |
| Reader: `tests/test_helper_exit_line.py` (the `CLAUDE_RUN_EXIT=` line) | reader unchanged - the exit line is not touched |
| Reader: `tests/test_claude_run.py` (mutates the `good-rate-limit-event` fixture's `rate_limit_events` and `expect_rate_limit_events` fields) | tested against real output - `test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames` reads the committed fixture, asserts its fields, and runs the real control on GOOD, retyped and removed variants |
| Reader: `Makefile` `claude-run-check` smoke (branches on `CLAUDE_RUN: refused (` and exit 3) | reader unchanged - the smoke drives the inside-checkout refusal, which is raised before any stream is parsed, so the rate-limit path never reaches it; its verdict line and exit code are untouched |

## Post-pass-4 fix (accepted by the orchestrator, kyle-cli-helper_v4)

The Codex pass-4 MEDIUM: `rate_limit_info` accepted a dict under any identifier key. It is fixed in 5281415a, so dicts may nest only under `unifiedWindows.<window>`, and a window holds leaves only. Red/green for `test_rate_limit_info_refuses_containers_outside_the_window_allowlist`:
- On 6b30cdad's validator: 4 failed. These are `{"tool_result":{"content":{"status":...}}}`, `{"message":{"content":{"status":...}}}`, an unnamed container, and a second container.
- On a mutant without the container-name check: 4 failed.
- After the fix: passed.

The live 2.1.322 shape still passes, both in `test_rate_limit_info_accepts_the_live_2_1_322_shape` and against the captured frame. The codex baseline is re-attributed (4 rows). The pass-4 LOW is answered by the two reader rows above.

## Final-head pass (orchestrator-escalated) fixes

Codex's final-head pass at d3bbf63f found two LOW and nothing MEDIUM or above. By the orchestrator's ruling both are answered here, and a further pass binds the receipt to the new head.
- **LOW, schema tests:** no test refused an invalid window name or a scalar window. `test_rate_limit_window_names_and_window_objects_are_validated` now does, and each case has an accepted twin that differs only in that property. Red: a validator relaxed to skip window-name checks and non-object windows passes both refused shapes, and both tests fail.
- **LOW, bookkeeping deviation:** the reader rows for `tests/test_claude_run.py` (fixture fields) and the Makefile `claude-run-check` smoke were added after approval. They are not in the approved plan's table, which is digest-pinned and append-only. This record lists them; it cannot show they were considered at approval time.
