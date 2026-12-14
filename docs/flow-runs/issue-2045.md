# Flow run record - issue #2045

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=a08ee6450c1d4abba222eef80c4379be -->
## Run 1

- Run-id:            a08ee6450c1d4abba222eef80c4379be
- Run-start:         2509507392cab32c720ee938dd0d77bc5d5c0240
- Issue: #2045
- Base SHA: 2509507392cab32c720ee938dd0d77bc5d5c0240
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2045
- Recorded at: 2026-12-14T03:00:00+00:00

### Section B evidence
Inspected `.claude/commands/cpp/update.md` (5d.2 lines 1036-1061), `.claude/commands/cpp/init.md` (Tier 6 disclosure lines 764-775 and 6b lines 2263-2296), `.claude/commands/cpp/status.md` (Step 7 lines 571-593), `.claude/commands/qwen/status.md` (Step 2 lines 55-64), `.claude/commands/qwen/auto.md` (Step 4 preflight lines 545-558), `.claude/commands/qwen/help.md` (lines 38-43), `templates/delegated-driver-values/qwen.md`, and `tests/test_model_presence_check.py` at `2509507392cab32c720ee938dd0d77bc5d5c0240`. The default tag in these commands is already `qwen4-code:latest` (kept unchanged per issue constraints), but every missing-model branch still omits served `/api/tags` models and hard-codes version-specific `ollama pull`/`ollama create` remedies; `cpp/status.md`, `qwen/status.md`, and `qwen/auto.md` also conflate unreadable `/api/tags` with a missing model instead of reporting `[?] unknown`. `qwen/auto.md` lines 545-558 sit outside the `delegated-core` vendored blocks.

### Section C - the approved plan
1. `.claude/commands/cpp/update.md` - in Step 5d.2 (Tier 6 refresh), validate `/api/tags` JSON `models` list, preserve `[?] unknown` on unreadable/invalid tags, and when `$QWEN_MODEL` is absent list served models (preferring `qwen*` matches or all served models if none match) with `set QWEN_MODEL=<one of these>` instead of hard-coded `ollama pull`/`create`, staying within word budget and keeping Step 2/3/10 untouched.
2. `.claude/commands/cpp/init.md` - mirror the exact Tier 6b Qwen `/api/tags` check, diagnosis, and dynamic served-model listing from `cpp/update.md` (retaining `configured QWEN_OLLAMA_URL (value withheld)` privacy), remove hard-coded `ollama pull` from Tier 6 disclosure prose, and stay within declared word budget.
3. `.claude/commands/cpp/status.md` - update Step 7 Qwen model check to validate readable `/api/tags` JSON (`[?] unknown` on unreadable/unreachable), print `[x] Model present` when present, and list served models with `set QWEN_MODEL=<one of these>` when absent, staying within declared word budget.
4. `.claude/commands/qwen/status.md` - add `Bash(python3:*)` to `allowed-tools`, bind `QWEN_ENDPOINT` in Step 2, validate readable `/api/tags` JSON (`[?] unknown` on unreadable), report `[x] Model present` when present, and list served models with `set QWEN_MODEL=<one of these>` instead of hard-coded `ollama pull`, staying within declared word budget.
5. `.claude/commands/qwen/auto.md` - update Step 4 Qwen `/api/tags` preflight (outside `delegated-core` markers) to distinguish unreadable `/api/tags` (`[?] unknown`) from absent model and list served models with `set QWEN_MODEL=<one of these>`, staying within declared word budget and delegated-core/driver parity.
6. `.claude/commands/qwen/help.md` - mark the `ollama pull`/`ollama create` recipe under Serving Stack explicitly as an example for creating a tuned tag and point operators to setting `QWEN_MODEL` to any served model, staying within declared word budget.
7. `tests/test_model_presence_check.py` - add committed stub `/api/tags` regression tests across all five Qwen model-presence blocks (configured model present -> `[x] Model present`, absent with other served qwen or non-qwen models -> `[ ]` listing served models + `set QWEN_MODEL=`, unreadable/invalid JSON tags -> `[?] unknown`), plus a negative control on pre-change text and `/cpp:update` <-> `/cpp:init` Tier-6 parity assertion.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree and local stub HTTP server fixtures |
| Harness | not applicable - command documentation and stub HTTP tests only |
| Driver | will test - delegated drivers (`delegated-core-check` and `driver-parity-check` for `/qwen:auto`); /flow:auto not covered |
| Coordination | not applicable - standalone CPP command docs |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no install receipt schema changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - no git clone-shape behavior changes |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - no filesystem permission checks modified |
| Home and temporary paths | will test - isolated HOME and GIT_CONFIG_NOSYSTEM=1 pytest runs |
| Tool discovery | not applicable - uses standard bash, curl, grep, and python3 |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/cpp:update`, `/cpp:init`, `/cpp:status`, `/qwen:status`, `/qwen:auto`, and `/qwen:help` operators and parity/budget checks consume these command documents.
