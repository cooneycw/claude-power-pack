# Flow run record - issue #2079

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=6cb61a645b754e2b84c67b4aeb0d1949 -->
## Run 1

- Run-id:            6cb61a645b754e2b84c67b4aeb0d1949
- Run-start:         329ed9ccfdab3a0ed8bc220486d102efce921c8b
- Issue: #2079
- Base SHA: 329ed9ccfdab3a0ed8bc220486d102efce921c8b
- Necessity verdict: Still needed
- Approval: granted
- Approver: coordinator scope authorization #2079
- Recorded at: 2026-12-14T12:55:00+00:00

### Section B evidence
Inspected issue `#2079`, `lib/qwen_run.py`, `scripts/qwen-run.py`, `.claude/commands/qwen/{exec,auto,status,help}.md`, `.claude/command-word-budgets.tsv`, `docs/scripts/qwen-run.md`, `docs/commands-reference.md`, `controls/census.md`, `controls/qwen-run/`, `tests/test_qwen_run.py`, `tests/test_model_presence_check.py`, `tests/test_lane_serveability.py`, and `tests/test_delegated_lane_failure_detection.py` at `329ed9ccfdab3a0ed8bc220486d102efce921c8b`. Confirmed that `#2045` (dynamic `/api/tags` model discovery) and `#2062` (`lib/qwen_run.py`, `scripts/qwen-run.py` for `/qwen:ask` and `/qwen:code_review`) are already on `origin/main`, and `.claude/commands/qwen/{exec,auto,status,help}.md` exist, leaving the exact remaining gaps: adding `status` and `exec` subcommands to `lib/qwen_run.py` / `scripts/qwen-run.py`, upgrading `/qwen:exec` (eliminating raw `$QWEN_ENDPOINT` leak and hardcoded model assumptions, adopting `#2045` `/api/tags` and managed `qwen-run.py exec`), wiring `qwen-run.py status` into `/qwen:status`, updating docs and `controls/qwen-run/` negative controls, and expanding `tests/test_qwen_run.py` and `tests/test_model_presence_check.py`. Keeping `qwen` in frozen `UNPACKAGED_FAMILIES` / `FAMILY_UNAVAILABLE` so Codex/AGY parity stays unchanged (no `~/.qwen/skills/` edits).

### Section C - the approved plan
1. `lib/qwen_run.py` - add `status` (`collect_status`, `format_status_text`, `STATUS_SCHEMA = "qwen-run-status/1"`, reusing `_DeadlineSocket`, `max_bytes + 1`, `strict_json_loads`, URL withholding, zero raw stderr echo) and `exec` (`ExecPlan`, `ExecResult`, `run_exec`, `validate_exec_packet`, `write_exec_packet`, `EXEC_PACKET_SCHEMA = "qwen-run-exec/1"`, env allowlist scrubbing, `#2045` `/api/tags` check, bounded stdin prompt transport without `MAX_ARG_STRLEN`, pre-`Popen` setup, `start_new_session=True` + process-group `SIGTERM`/`SIGKILL` cleanup independent of leader liveness, bounded stdout/stderr capture, optional `O_NOFOLLOW | O_EXCL` `0600` redacted stream artifact, closed non-echoing stderr diagnostics) while keeping `ask`/`code-review`/`validate` guarantees untouched.
2. `scripts/qwen-run.py` - add `status [--json]` and `exec` subcommands with `allow_abbrev=False`, unified exit-3 CLI `--timeout` / `--health-timeout` validation without flag swallowing, strict JSON output on `status --json`, and strict read-only `validate` separation.
3. `.claude/commands/qwen/exec.md` - remove raw `$QWEN_ENDPOINT` leak and hardcoded model assumption, add `#2045` dynamic `/api/tags` JSON check, route execution through `scripts/qwen-run.py exec`, preserve literal `delegated-run-check.sh` payload check, and remove unreachable bash `timeout` exit-124 branch.
4. `.claude/commands/qwen/status.md` - wire `scripts/qwen-run.py status` / `status --json` while preserving Steps 1-5 (`#2045` `/api/version` + `/api/tags` and `#895` `lane-serveability-check.sh` + `READY`/`UNVERIFIED`/`NOT READY` summary) and updating Step 5's available commands list.
5. `.claude/commands/qwen/help.md` - update `/qwen:exec` and `/qwen:status` descriptions to reflect `scripts/qwen-run.py`, env scrubbing, bounded artifacts, and dynamic `/api/tags` discovery.
6. `docs/scripts/qwen-run.md` - document `status` and `exec` subcommands, exit codes, stdin prompt transport, process-group cleanup, bounded output/artifacts, closed non-echoing stderr diagnostics, and read-only vs exec packet separation.
7. `docs/commands-reference.md` - update `/qwen:exec`, `/qwen:status`, and document `/qwen:ask` & `/qwen:code_review` in the Qwen command family summary.
8. `controls/census.md` - update row 155 (`qwen-run.py`) to reflect `status` and `exec` negative controls alongside `ask`/`code-review`/`validate`.
9. `controls/qwen-run/control.json` - add `exec` and `status` GOOD/BAD cases and update `limits` and blind anchor `sha256`.
10. `controls/qwen-run/fake-qwen.py.tmpl` - support `--help`, stdin prompt capture, `yolo` mode, hidden `[API Error: ...]` stream results, and oversized output simulation for `exec`/`status` controls and tests.
11. `controls/qwen-run/run-case.py` - support `ask`, `exec`, and `status` control cases enforcing stdout+stderr `forbid_refusal`/URL withholding, packet absence on BAD, and complete schema validation on GOOD under `PYTHONOPTIMIZE=1`.
12. `controls/qwen-run/anchors/blind.py` - extend constructed blind anchor to answer `exec` and `status` BAD cases blindly.
13. `controls/qwen-run/cases/good-exec/case.fixture` - clean `exec` case.
14. `controls/qwen-run/cases/bad-exec-unreachable-server/case.fixture` - `exec` refused on unreachable Ollama server with URL withheld.
15. `controls/qwen-run/cases/bad-exec-missing-model/case.fixture` - `exec` refused on missing model listing served tags.
16. `controls/qwen-run/cases/bad-exec-api-error/case.fixture` - `exec` refused on exit-0 hidden `[API Error: ...]` stream failure.
17. `controls/qwen-run/cases/bad-exec-incomplete-stream/case.fixture` - `exec` refused on incomplete stream without final `result`.
18. `controls/qwen-run/cases/bad-exec-invalid-timeout/case.fixture` - `exec` refused with unified exit 3 on invalid `--timeout`.
19. `controls/qwen-run/cases/bad-exec-receipt-request/case.fixture` - `exec` refused on `--receipt`.
20. `controls/qwen-run/cases/good-status/case.fixture` - healthy `status --json` case.
21. `controls/qwen-run/cases/bad-status-unreachable-server/case.fixture` - `status --json` not_ready on unreachable server with URL withheld.
22. `controls/qwen-run/cases/bad-status-missing-model/case.fixture` - `status --json` not_ready on missing model listing served tags.
23. `tests/test_qwen_run.py` - expand tests for `status` and `exec` (greenfield cwd, env allowlist, `/api/tags`, bounded stdin prompt >128 KiB, process-group `SIGTERM`/`SIGKILL` grandchild cleanup independent of leader liveness, bounded output caps, closed non-echoing stderr diagnostics, unified exit-3 `--timeout`/`--health-timeout` with `allow_abbrev=False` and no flag swallowing, packet isolation, and command docs).
24. `tests/test_model_presence_check.py` - include `.claude/commands/qwen/exec.md` in `QWEN_MODEL_CHECK_DOCS`.
25. `tests/test_delegated_lane_failure_detection.py` - exclude managed runner `("qwen", "exec")` from `INLINE_SURFACES` alongside `("codex", "auto")` while keeping `("qwen", "exec")` in `SURFACES`.

### Lanes for this change

| Lane | Answer | How, or why not |
|---|---|---|
| Checkout | will test | linked worktree and disposable git/non-git fixtures |
| Harness | not applicable | `qwen` remains in frozen `UNPACKAGED_FAMILIES` / `FAMILY_UNAVAILABLE` (Claude-only) |
| Driver | will test | delegated drivers (`lib/qwen_run.py` / `scripts/qwen-run.py` `exec`/`status` and command docs); `/flow:auto` not covered |
| Coordination | not applicable | standalone local Qwen runner |
| CI provider | not covered | local targeted checks only until authorized finish gate and PR |
| Project state | not applicable | no install receipt or project adoption schema changes |
| Toolchain version | will test | the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable | no shallow or treeless clone changes |
| Run location | will test | invoked from the CPP root and from another directory via `--cwd` / `--root` |
| Gate target | not covered | targeted checks only until authorized finish gate slot |
| Wave role state | not applicable | no wave registry changes |
| CI shape identity | not applicable | no CI shape changes |
| Source permissions | will test | `0600` `O_NOFOLLOW`/`O_EXCL` packet and stream outputs; read-only snapshot modes unchanged |
| Home and temporary paths | will test | isolated `HOME` and disposable `TMPDIR`, `GIT_CONFIG_NOSYSTEM=1`, symlink output refusal |
| Tool discovery | will test | allowlisted `PATH` resolution, missing `qwen` CLI and missing `--output-format` detection |
| CI environment | not covered | local targeted checks only until authorized gate |
