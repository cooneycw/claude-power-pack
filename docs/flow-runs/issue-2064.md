# Flow run record - issue #2064

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=8d0df7a44da64b86b02a298476d70b1d -->
## Run 1

- Run-id:            8d0df7a44da64b86b02a298476d70b1d
- Run-start:         8d8f672465b29f26ad1a6bec145c2a1e27e21e71
- Necessity verdict: Still needed
- Approval: granted
- Approver: coordinator scope authorization #2064

### Section B evidence
Inspected issue `#2064`, issue `#2063`, `lib/agy_run.py`, `scripts/agy-run.py`, `lib/counter_model/__init__.py`, `lib/counter_model/agy.py`, `scripts/flow-driver-capability.sh`, `scripts/flow-helpers-install.sh`, `.claude/commands/agy/{ask,code_review}.md`, `.claude/commands/codex/{status,exec,auto,help}.md`, `.claude/command-word-budgets.tsv`, `docs/scripts/agy-run.md`, `docs/commands-reference.md`, `controls/census.md`, `controls/agy-run/`, `tests/test_agy_run.py`, `tests/test_helper_exit_line.py`, `tests/test_flow_helpers_install.py`, and `tests/test_driver_capability.py` at `8d8f672465b29f26ad1a6bec145c2a1e27e21e71`. Confirmed that `#1886` (`AgyAdapter` in `lib/counter_model/agy.py`), `#2057` (`agy` entry in `scripts/flow-driver-capability.sh`), and `#2060` (fast not-signed-in refusal and non-echoing failure diagnostics in `lib/agy_run.py`) are already on `origin/main`, leaving the exact remaining gaps for `#2064`: adding `status` and `exec` subcommands to `lib/agy_run.py` / `scripts/agy-run.py`, enrolling `agy-run.py` + `lib/agy_run.py` + `lib/agy_run.MANIFEST.sha256` in `scripts/flow-helpers-install.sh` and `AGY_RUN` in `tests/test_helper_exit_line.py`, adding `.claude/commands/agy/{status,exec,auto,help}.md` and their `.claude/command-word-budgets.tsv` rows, updating docs/census and `controls/agy-run/` negative controls, re-attributing `controls/antigravity-skill-build/codex-baseline.json`, and expanding `tests/test_agy_run.py`, `tests/test_helper_exit_line.py`, and `tests/test_flow_helpers_install.py`. Keeping `agy` in frozen `UNPACKAGED_FAMILIES` / `FAMILY_UNAVAILABLE` so Codex/AGY skill packaging stays unchanged.

### Section C - the approved plan
1. `lib/agy_run.py` - add `status` (`collect_status`, `format_status_text`, `check_runtime_evidence_adapter`, `validate_status_payload`, `STATUS_SCHEMA = "agy-run-status/1"`, reusing `resolve_agy`, `check_version`, `check_login` with `OSError` safety, closed non-echoing diagnostics, and verifying `#1886` `AgyAdapter` via `lib.counter_model.build_default_registry`) and `exec` (`ExecPlan`, `ExecResult`, `run_exec`, `validate_exec_packet`, `write_exec_packet`, `write_exec_stream`, `check_exec_output`, `EXEC_PACKET_SCHEMA = "agy-run-exec/1"`, greenfield non-git `cwd` support, allowlisted env + forced `AGY_CLI_DISABLE_AUTO_UPDATE=true`, pre-flight version + login check, bounded non-blocking stdin prompt transport refusing incomplete delivery on exit 0, immediate post-`Popen` `try...finally` process-group `SIGTERM`/`SIGKILL` cleanup independent of leader liveness, bounded stdout/stderr caps, structural JSONL stream redaction preserving only validated discriminators and canonical tool names, honest `network: "unrestricted (exec)"` and `web_tools_used`, atomic sibling-temp + `os.link` `0600` writes, strict JSON parsing rejecting `NaN`/`Infinity`) while keeping read-only `ask`/`code-review`/`validate` guarantees untouched.
2. `lib/agy_run.MANIFEST.sha256` - tracked SHA-256 manifest for `lib/agy_run.py` enabling `codex-skill-sync.py` auto-bundling and `flow-helpers-install.sh` integrity verification.
3. `scripts/agy-run.py` - add `status [--json]` and `exec [--cwd DIR] --output PACKET [--stream-output JSONL] [--timeout SEC]` subcommands with `allow_abbrev=False`, `AGY_RUN_LIB_MANIFEST`, `_load_agy_run()` with unconditional `sys.path.insert(0, str(ROOT))` inside the protected `__main__` stderr `AGY_RUN_EXIT=<rc>` wrapper, unified `--timeout` validation, and strict read-only `validate` separation.
4. `scripts/flow-helpers-install.sh` - enroll `agy-run.py` in `HELPERS` with paired `lib/agy_run.py` + `lib/agy_run.MANIFEST.sha256` bundle manifest/provenance verification (escaped-backtick quoting, ShellCheck-clean), pre-mutation completeness checks for both checkout and copied installs, and `--check` verification against the actual installed `agy-run.py` canonical runtime root.
5. `.claude/commands/agy/status.md` - add `/agy:status` command doc running `agy-run.py status --json`, refusing unsigned-in state by name, and reporting `#1886` `AgyAdapter` availability.
6. `.claude/commands/agy/exec.md` - add `/agy:exec` command doc running `agy-run.py exec` in the current directory (greenfield non-git supported) with stream monitoring and honest exec posture.
7. `.claude/commands/agy/auto.md` - add `/agy:auto` command doc wiring the full `/flow:auto` lifecycle driven by AGY using `flow-driver-capability.sh show agy`, plan record, non-skippable Step 3 approval stop, `#1886` `schema: 5` AGY runtime-evidence receipt guidance, quality gates, and PR creation.
8. `.claude/commands/agy/help.md` - add `/agy:help` command doc covering all six `/agy:{ask,code_review,exec,auto,status,help}` commands and the AGY capability contract.
9. `.claude/command-word-budgets.tsv` - declare word budgets for `agy/auto.md`, `agy/exec.md`, `agy/help.md`, and `agy/status.md`.
10. `docs/scripts/agy-run.md` - document `status`, `exec`, `AGY_RUN_EXIT=<rc>` stderr exit-line contract, `AgyAdapter` check, and `flow-helpers-install.sh` enrollment.
11. `docs/commands-reference.md` - document `/agy:status`, `/agy:exec`, `/agy:auto`, and `/agy:help` alongside `/agy:ask` and `/agy:code_review`.
12. `controls/census.md` - update row 151 (`agy-run.py`) to reflect `status` and `exec` negative controls alongside `ask`/`code-review`/`validate`.
13. `controls/agy-run/control.json` - add `exec` and `status` GOOD/BAD cases and update `limits` and blind anchor `sha256`.
14. `controls/agy-run/fake-agy.py.tmpl` - support stdin prompt capture (`--input-format text`), `--mode auto`, oversized stdout/stderr simulation, and stubborn-grandchild spawning with post-`SIG_IGN` readiness marker.
15. `controls/agy-run/run-case.py` - support `ask`, `exec`, and `status` control cases enforcing stdout+stderr `forbid_refusal`, packet absence on BAD, and complete schema validation on GOOD under `PYTHONOPTIMIZE=1`.
16. `controls/agy-run/anchors/blind.py` - extend constructed blind anchor to answer `exec` and `status` BAD cases blindly.
17. `controls/agy-run/cases/good-exec/case.fixture` - clean `exec` case.
18. `controls/agy-run/cases/bad-exec-not-signed-in/case.fixture` - `exec` refused by name when unsigned in, without raw stderr echo.
19. `controls/agy-run/cases/bad-exec-version-mismatch/case.fixture` - `exec` refused on unpinned `agy` version.
20. `controls/agy-run/cases/bad-exec-incomplete-stream/case.fixture` - `exec` refused on incomplete stream without final `result`.
21. `controls/agy-run/cases/bad-exec-invalid-timeout/case.fixture` - `exec` refused with exit 3 on invalid `--timeout`.
22. `controls/agy-run/cases/bad-exec-receipt-request/case.fixture` - `exec` refused by name on `--receipt`.
23. `controls/agy-run/cases/good-status/case.fixture` - healthy `status --json` case.
24. `controls/agy-run/cases/bad-status-not-signed-in/case.fixture` - `status --json` not_ready when unsigned in, without account/stderr echo.
25. `controls/agy-run/cases/bad-status-version-mismatch/case.fixture` - `status --json` not_ready on unpinned `agy` version.
26. `controls/agy-run/cases/bad-status-adapter-unavailable/case.fixture` - `status --json` not_ready when `AgyAdapter` is unavailable.
27. `controls/antigravity-skill-build/codex-baseline.json` - re-attribute changed `flow-repair` / `flow-doctor` bundle rows after enrolling `agy-run.py` + `lib/agy_run.py` + `lib/agy_run.MANIFEST.sha256` in `scripts/flow-helpers-install.sh`.
28. `tests/test_agy_run.py` - expand unit and CLI tests for `status`, `exec`, greenfield cwd, env allowlist, bounded stdin delivery refusal on exit 0, process-group `SIGTERM`/`SIGKILL` cleanup with readiness marker, bounded output caps, structural JSONL redaction, atomic `0600` output writes, competing `PYTHONPATH`, command docs, and `AgyAdapter` verification.
29. `tests/test_helper_exit_line.py` - register `"agy-run.py": "AGY_RUN"` in `NAMESPACES` and add runtime exit-line tests including missing-library `ModuleNotFoundError` -> `AGY_RUN_EXIT=1`.
30. `tests/test_flow_helpers_install.py` - update checkout/plugin/bundle fixtures and add bundle tampering, plugin missing-lib, checkout missing-lib/manifest, and checkout-A/checkout-B `--check` regression tests for `agy-run.py` + `lib/agy_run.py` + `lib/agy_run.MANIFEST.sha256`.

### Lanes for this change

| Lane | Answer | How, or why not |
|---|---|---|
| Checkout | will test | main checkout and linked worktree via disposable git/non-git fixtures and `test_agy_run.py` |
| Harness | not applicable | `agy` remains in frozen `UNPACKAGED_FAMILIES` / `FAMILY_UNAVAILABLE` (Claude-only command family) |
| Driver | will test | delegated drivers (`lib/agy_run.py` / `scripts/agy-run.py` `exec`/`status`, `/agy:{status,exec,auto,help}` docs, and `flow-driver-capability.sh show agy`); `/flow:auto` not covered |
| Coordination | not applicable | standalone local Antigravity runner |
| CI provider | not covered | local targeted checks only until authorized finish gate and PR |
| Project state | not applicable | no install receipt or project adoption schema changes |
| Toolchain version | will test | the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable | no shallow or treeless clone changes |
| Run location | will test | invoked from the CPP root and from another directory via `--cwd` / `--root` |
| Gate target | not covered | targeted checks only until authorized finish gate slot |
| Wave role state | not applicable | no wave registry changes |
| CI shape identity | not covered | no CI shape changes |
| Source permissions | will test | `0600` atomic `O_NOFOLLOW`/`O_EXCL` packet and stream outputs; read-only snapshot modes unchanged |
| Home and temporary paths | will test | isolated `HOME` and disposable `TMPDIR`, `GIT_CONFIG_NOSYSTEM=1`, symlink output refusal |
| Tool discovery | will test | allowlisted `PATH` resolution, missing `agy` CLI, unpinned version, and competing `PYTHONPATH` |
| CI environment | not covered | local targeted checks only until authorized gate |
