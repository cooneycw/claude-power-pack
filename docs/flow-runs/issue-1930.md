# Flow run record - issue #1930

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=036cf518b77543c488ce7c503b09d4ea -->
## Run 1

- Run-id:            036cf518b77543c488ce7c503b09d4ea
- Run-start:         acca3af6a5db68b19c5d3688174401d4cd1f6089
### Section B evidence
Inspected since issue creation (2026-11-28, at main `f966fbf5`):
- Commits touching `lib/security/cli.py`: none since `5fd4ebe4` (#1423); issue #1930 is completely unaddressed at `origin/main` `acca3af6a5db68b19c5d3688174401d4cd1f6089`.
- Related PRs/issues: none fixing #1930 (`#1917` explicitly carried no source change; `#1930` is open and unlinked to any PR).
- Host sibling worktrees: `#2113` (`lib/host_update/links.py`, `tests/test_host_update_links.py`) and `#2161` (`lib/cicd/enrolment.py`, `controls/pinned-enrolment-default-ref/*`, `controls/census.md`, `docs/agents/generated-ci-enrolment.md`, `controls/antigravity-skill-build/codex-baseline.json`, `tests/test_template_enrolment.py`) - 100% disjoint from `lib/security/cli.py`.
- Direct reproduction at `acca3af6`:
  - `create_parser().parse_args(['--path', '/tmp/repository-B', 'quick', '--json'])` returns `path=os.getcwd()` (silently discarding `/tmp/repository-B`).
  - `create_parser().parse_args(['quick', '--path', '/tmp/repository-B', '--json'])` returns `path='/tmp/repository-B'`.
  - Same root cause also discards root `--json` and `--verbose` placed before a subcommand (`['--json', 'quick']` returns `json=False`; `['--verbose', 'scan']` returns `verbose=False`).
- Necessity verdict: Still needed.

### Section C - the approved plan
1. `lib/security/cli.py` - Preserve root `--path`/`-p` (plus `--json`/`-j` and `--verbose`/`-v`) placed either before OR after `scan`, `quick`, `deep`, and `gate` subcommands, without changing scan policy or verdict semantics:
   - Define a private module sentinel `_UNSET = object()` (not `None`) so any explicitly supplied `--path` value (including `--path ""`) is distinguished from an omitted option.
   - Add `_SinglePathAction(argparse.Action)` that rejects repeated `--path`/`-p` within the same parser (checking `existing is not _UNSET`, distinguishing `conflicting` vs `duplicate` via `parser.error(...)`, exit 2).
   - Add `_SecurityArgumentParser(argparse.ArgumentParser)` returned by `create_parser()` (using `parser_class=argparse.ArgumentParser` on `add_subparsers` so post-parse reconciliation runs strictly once on the root parser).
   - On root `_add_common_args(parser, is_subparser=False)`: register `--path`/`-p` with `dest="path"`, `action=_SinglePathAction`, `default=_UNSET`; `--json`/`-j` with `action="store_true"`, `default=False`; `--verbose`/`-v` with `action="store_true"`, `default=False`.
   - On subparsers (`scan`, `quick`, `deep`, `gate`): register `--path`/`-p` with `dest="_sub_path"`, `metavar="PATH"`, `action=_SinglePathAction`, `default=argparse.SUPPRESS`; `--json`/`-j` and `--verbose`/`-v` with `action="store_true"`, `default=argparse.SUPPRESS` so omitted subparser options never clobber explicit root options.
   - In `_SecurityArgumentParser.parse_known_args()`:
     - Pop `_sub_path` (if present) from the parsed namespace so zero private attributes leak onto the returned `Namespace`.
     - If both root `ns.path is not _UNSET` and `sub_path is not _UNSET`, reject via `self.error(...)` (distinguishing conflicting vs duplicate `--path`, exit 2).
     - If `ns.command == "explain"` and any of `ns.path is not _UNSET`, `ns.json`, or `ns.verbose` was supplied, reject explicitly via `self.error(...)` (exit 2) rather than silently discarding root options before `explain`.
     - Otherwise assign `ns.path = sub_path` when `sub_path is not _UNSET`, or evaluate `ns.path = os.getcwd()` at parse time when omitted.
   - Keep `cmd_scan`, `cmd_quick`, `cmd_deep`, `cmd_gate`, `cmd_explain`, `SecurityConfig`, `orchestrator.py`, and scan policy 100% unchanged.
2. `tests/test_security_cli_routing.py` - Add comprehensive regression and positive execution tests (verified red on `acca3af6`, green after fix):
   - Parser routing (`create_parser().parse_args`) for `scan`, `quick`, `deep`, and `gate` (`flow_finish` and `flow_deploy`) with `--path`/`-p` both before and after the subcommand (including `gate --path B flow_finish` and `gate flow_finish --path B`), omitted subcommand (`[]`, `['--path', B]`), and root `--json`/`--verbose` preserved before subcommands.
   - Conflicting and duplicate `--path` rejection (exit 2) for `--path A <subcmd> --path B`, `--path B <subcmd> --path B`, `--path A --path B <subcmd>`, and `<subcmd> --path A --path B`, plus rejection of unsupported root `--path`/`--json`/`--verbose` before `explain`, while verifying plain `explain HARDCODED_PASSWORD` still succeeds and `--help` displays `-p PATH, --path PATH` without leaking `_sub_path`.
   - Real end-to-end positive execution tests (`python -m lib.security` subprocess + `main()` from cwd = clean repo A targeting repo B with a planted synthetic AWS key, and vice versa cwd = dirty repo A targeting clean repo B) for `quick`, `scan`, `deep`, and `gate flow_finish` proving both `--path <B> <subcmd>` and `<subcmd> --path <B>` bind and grade repository B (never silently grading cwd A), with scan policy unchanged.
3. `docs/flow-runs/issue-1930.md`, `docs/flow-runs/issue-1930.as-read.md`, `docs/flow-runs/issue-1930.lanes-demonstrated.md` - Plan record, as-read snapshot, and demonstrated lanes evidence.

Scope: 2 code/test files (`lib/security/cli.py`, `tests/test_security_cli_routing.py`) + 3 flow-run record files (5 files total; plus future timestamped counter-model receipt `docs/measurements/counter-model/<ts>-issue-1930.json` after Step 5). Zero `codex-baseline.json` touch (`lib/security/cli.py` is not bundled into Codex/AGY skills).

Risks:
- Any caller previously passing `--path A quick --path B` (conflicting/duplicate `--path`) or `--path B explain <ID>` will now get an explicit argparse usage error (exit 2) instead of silently dropping one argument. Audited all in-repo callers (`lib/cicd/`, `.claude/`, `controls/lib-security-gate/`, `tests/`): zero callers pass duplicate `--path` or `--path` with `explain`.
- `controls/lib-security-gate` invokes `lib.security.cli.run()` with `['lib.security', 'gate', 'flow_finish', '--path', sys.argv[2]]`; preserved verbatim and verified via `make negative-controls` / targeted control check.

### Lanes for this change
LANE_FILE_AGE: fresh - last reviewed 32 days ago (threshold 60)

| Lane | Answer | Details |
|---|---|---|
| Checkout | will test | linked worktree (`claude-power-pack-issue-1930-...` running targeted pytest, `controls/lib-security-gate`, and solo `flow-finish-gate.sh`); main checkout not run directly |
| Harness | not applicable | `lib/security/cli.py` is a Python library CLI, not a harness command or skill mirror (not bundled in `codex/skills/` or `antigravity/skills/`) |
| Driver | not applicable | no `/flow:auto`, `/codex:auto`, `/qwen:auto`, or `/gemma:auto` driver-parity command verbs changed |
| Coordination | not applicable | local security CLI argument parsing has no Kyle coordination involvement |
| CI provider | not applicable | no Woodpecker or GitHub Actions CI-provider helper output changes |
| Project state | not applicable | no repository adoption file or record schema changed |
| Toolchain version | will test | host uv and Python 3.11 via targeted pytest, `ruff`, `mypy`, and solo `flow-finish-gate.sh`; CI's pinned uv and Python exercised on Woodpecker PR CI |
| Clone shape | not applicable | CLI argument parsing does not depend on shallow/partial clone depth |
| Run location | will test | invoked from the cpp root (`--help` and `tests/test_security_gate_suppressions.py`) and from another directory (real subprocess execution from cwd = repo A targeting `--path <repo B>` both before and after subcommands) |
| Gate target | will test | cpp itself (`controls/lib-security-gate` and `tests/test_security_cli_routing.py` against clean and planted-key temporary repos); a consumer with its own interpreter and path is not exercised directly here |
| Wave role state | not applicable | security CLI does not read or write wave registry or mailbox state |
| CI shape identity | not covered | local `ci-shape-check` tier `local` runs as non-root local; real uid 0 pinned image is exercised on Woodpecker's uid 0 CI image |
| Source permissions | not applicable | CLI argument parsing does not alter file permission handling (`umask 0022` used for local checks) |
| Home and temporary paths | will test | temporary target repositories under pytest `tmp_path` decoupled from `cwd` and `$HOME` |
| Tool discovery | will test | `sys.executable -m lib.security` via host venv Python (`PYTHONPATH` rooted at worktree); minimal runtime PATH covered via `ci-shape-check` |
| CI environment | will test | CI unset (local pytest) and `CI=true` (local `CI=true` targeted run + Woodpecker PR CI) |
| Reader: `controls/lib-security-gate/control.json` (invokes `lib.security.cli.run()` with `['lib.security', 'gate', 'flow_finish', '--path', <dir>]`; found via `git grep lib.security.cli`) | tested against real output | verified against the real control runner (`controls/lib-security-gate`) and `tests/test_security_gate_suppressions.py` |
| Reader: `lib/cicd/steps.py`, `lib/cicd/manifest.py`, `.claude/cicd_tasks.yml`, `.claude/commands/security/*.md`, `lib/antigravity_commands.py` (invoke `python -m lib.security <subcmd>` and `gate flow_finish [--path ...]`; found via `git grep "lib\.security"`) | tested against real output | `tests/test_security_cli_routing.py` and `tests/test_security_gate_suppressions.py` execute real `python -m lib.security` across all subcommands and placements |
| Reader: `tests/test_security_scanners.py` and `tests/test_security_gate_suppressions.py` (call `cli.cmd_gate` and `python -m lib.security gate flow_finish --path <repo>`; found via `git grep lib.security tests/`) | tested against real output | both existing test suites run verbatim against the updated `lib/security/cli.py` |
