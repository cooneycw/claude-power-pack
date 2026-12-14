# Flow run record - issue #2062

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=d6683b4465bb40d6a392a77895c7ec74 -->
## Run 1

- Run-id:            d6683b4465bb40d6a392a77895c7ec74
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #2062
- Base SHA: 2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2062
- Recorded at: 2026-12-14T04:24:00+00:00

### Section B evidence
Inspected issue `#2062`, `lib/agy_run.py`, `scripts/agy-run.py`, `.claude/commands/agy/{ask,code_review}.md`, `controls/agy-run/`, `docs/scripts/agy-run.md`, `.claude/commands/qwen/{exec,help,status}.md`, `.claude/command-word-budgets.tsv`, `scripts/counter-model-receipt.py`, `Makefile`, `docs/scripts.md`, and `controls/census.md` at `2509507392cab32c720ee938dd0d77bc5d5c0240`. Confirmed live on host that `qwen 0.15.10` (`/usr/bin/qwen`) and local Ollama `0.40.21` serving `qwen4-code:latest` are reachable, and measured `qwen --bare --chat-recording=false --approval-mode plan --output-format stream-json` event stream shape (`system/init`, `assistant`, `user`, `result`).

Scope decision on item 5 (Gemma): Explicitly scoping `#2062` to `/qwen:ask` and `/qwen:code_review` backed by `lib/qwen_run.py` and `scripts/qwen-run.py` (driving Qwen Code CLI against Ollama). `/gemma:ask` and `/gemma:code_review` use OpenCode (`opencode`), a distinct CLI and stream schema, so they are explicitly deferred rather than silently included or excluded. Advisory provenance (`local-ollama-advisory`, `--receipt` refused by name) is kept distinct from counter-model receipts until a Qwen runtime-evidence adapter lands under `#1929`, while `/qwen:code_review` emits the exact `## Findings` schema of `/codex:code_review`.

### Section C - the approved plan
1. `lib/qwen_run.py` - hardened five-layer read-only runner driving Qwen Code CLI against `QWEN_OLLAMA_URL` / `QWEN_MODEL` (fast 5s server/model health refusal withholding raw URL, `--bare --chat-recording=false --approval-mode plan` + read-only tool allowlist & deny exclusions + empty MCP config, private `0444`/`0500` committed snapshot outside checkout/git metadata with physical-first + lexical scratch guard, automatic local/remote sandbox selection, pre/post source and snapshot fingerprinting, strict JSONL stream inspection surviving `PYTHONOPTIMIZE=1`, and `O_NOFOLLOW`/`O_EXCL` `0600` packet writer).
2. `scripts/qwen-run.py` - executable CLI (`ask`, `code-review`, `validate`; `--receipt` refused by name; `#: NEGATIVE-CONTROL: controls/qwen-run`).
3. `.claude/commands/qwen/ask.md` - read-only `/qwen:ask` command with optional `--file` context, verbatim answer attribution, withheld endpoint wording, `no-web` notice, and shared-server contention note.
4. `.claude/commands/qwen/code_review.md` - read-only `/qwen:code_review` command producing `/codex:code_review`'s exact `## Findings` schema with advisory provenance and triage steps.
5. `.claude/commands/qwen/help.md` - add `/qwen:ask` and `/qwen:code_review` to the Qwen command overview within its existing 1,521-word budget.
6. `.claude/command-word-budgets.tsv` - register word budgets for `qwen/ask.md` and `qwen/code_review.md`.
7. `docs/scripts.md` - register `qwen-run` in the scripts inventory.
8. `docs/scripts/qwen-run.md` - document runner usage, five read-only layers, server/model fail-closed checks, endpoint withholding, shared-server contention, and advisory provenance boundary.
9. `Makefile` - add `qwen-run-check` target with `verify-coverage: excluded` classification mirroring `agy-run-check`.
10. `controls/census.md` - register row 154 for `qwen-run.py` (`controls/qwen-run`).
11. `controls/qwen-run/control.json` - register 10 discriminating negative-control cases plus constructed blind anchor.
12. `controls/qwen-run/fake-qwen.py.tmpl` - fake `qwen` CLI modeling measured `0.15.10` `stream-json` behavior.
13. `controls/qwen-run/run-case.py` - runner executing `scripts/qwen-run.py` or blind anchor against each case with runtime (non-`assert`) checks.
14. `controls/qwen-run/anchors/blind.py` - constructed layer-free blind anchor answering all BAD cases.
15. `controls/qwen-run/cases/good/case.fixture` - clean read-only answer case.
16. `controls/qwen-run/cases/good-denied-write/case.fixture` - denied write attempt (`is_error: true` tool result) with unchanged tree.
17. `controls/qwen-run/cases/bad-planted-write/case.fixture` - broken qwen mutating source file refused by observation layer.
18. `controls/qwen-run/cases/bad-unreachable-server/case.fixture` - unreachable Ollama server refused fast by name.
19. `controls/qwen-run/cases/bad-missing-model/case.fixture` - missing configured model tag refused fast by name.
20. `controls/qwen-run/cases/bad-permission-mode/case.fixture` - non-`plan` permission mode refused.
21. `controls/qwen-run/cases/bad-non-read-tool/case.fixture` - completed non-read tool (`write_file` / `run_shell_command`) refused.
22. `controls/qwen-run/cases/bad-unknown-tool/case.fixture` - unknown/unmeasured tool refused.
23. `controls/qwen-run/cases/bad-incomplete-stream/case.fixture` - truncated stream without final `result` refused.
24. `controls/qwen-run/cases/bad-receipt-request/case.fixture` - `--receipt` refused by name.
25. `tests/test_qwen_run.py` - comprehensive pytest suite covering all 5 layers independently, physical-first + lexical scratch/output guards, `PYTHONOPTIMIZE=1` validation, fast unreachable-server/missing-model refusals with withheld URL, `## Findings` schema validation against `counter-model-receipt.py`, env allowlist, and command doc checks.
26. `docs/measurements/qwen-run/2026-12-14-live.md` - bounded live evidence log (max 3 calls against local `qwen 0.15.10` + Ollama `0.40.21` `qwen4-code:latest`, withholding raw server URL).

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree and disposable committed git fixtures |
| Harness | not applicable - Claude-only `/qwen:ask` and `/qwen:code_review` commands (no codex install / claude install surface changes) |
| Driver | will test - delegated drivers (`lib/qwen_run.py` / `scripts/qwen-run.py` read-only runner); /flow:auto not covered |
| Coordination | not applicable - standalone local second-opinion runner |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no install receipt schema changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - no shallow/treeless clone behavior changes |
| Run location | will test - invoked from the cpp root and from another directory via `--root` |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - `0444`/`0500` read-only snapshot, `0600` `O_NOFOLLOW`/`O_EXCL` packet output, symlink refusal |
| Home and temporary paths | will test - physical-first + lexical scratch guard (`alias/../repo`), isolated `HOME`, `GIT_CONFIG_NOSYSTEM=1` |
| Tool discovery | will test - allowlisted `PATH` resolution and missing-`qwen` refusal with precondition assert |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/qwen:ask`, `/qwen:code_review`, `/qwen:help`, `make qwen-run-check`, and `counter-model-receipt.py` schema consumers read this runner and its packets.
