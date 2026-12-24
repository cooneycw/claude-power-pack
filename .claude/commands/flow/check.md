---
description: "Use when you are asked to run a project's quality checks (tests, lint, type checks, security scan): runs them in one step and reports what failed, without committing."
allowed-tools: Bash(make:*), Bash(grep:*), Bash(test:*), Bash(python3:*), Bash(PYTHONPATH=*), Bash(git:*), Bash(~/.claude/scripts/flow-finish-gate.sh:*), Read
---

# Flow: Check - Run Quality Gates Without Committing

Run lint, test, typecheck and security checks to verify code quality. Does not commit, push, or create a PR.

Use this to validate your changes before running `/flow:finish`.

## Instructions

When the user invokes `/flow:check`, perform these steps:

### Step 1: Detect Available Checks

```bash
CHECKS_RUN=0
CHECKS_PASS=0
CHECKS_WARN=0
CHECKS_FAIL=0

# Detect security scanner
HAS_SECURITY=false
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir" ] && [ -f "$dir/lib/security/__init__.py" ]; then
    CPP_DIR="$dir"
    HAS_SECURITY=true
    break
  fi
done

# Detect Makefile completeness checker
HAS_CICD=false
if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/lib/cicd/__init__.py" ]; then
    HAS_CICD=true
fi
```

### Step 2: Run Lint, Tests and Typecheck - with a durable execution record

Lint, test and typecheck run through the audited gate helper's `check` plan,
which asks the CPP runner to keep a record of what IT executed (issue #1366):
per check, its status, exit, timestamps, how much it examined, and any skip or
not-run reason, bound to this HEAD and working-tree content, in
`<git-common-dir>/cpp-evidence/flow-check/`. Without it, a green `/flow:check`
left nothing behind but this report, because the runner's own state file is a
resume file deleted on success. The record is never committed and never inside
the working tree. See `docs/agents/execution-evidence.md` in the CPP checkout.

Invoke it BARE (#581 discipline - the inline `lib.cicd run` shape cannot match
an allowlist rule, issue #613):

```bash
~/.claude/scripts/flow-finish-gate.sh --plan check --evidence flow-check
```

(Exit 127 - helper not installed: suggest `/flow:repair` and fall back to
`${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/flow-finish-gate.sh}`, else the CPP-checkout copy.
Exit 2 with `unknown argument: --evidence` means the installed helper predates
#1366: re-run without `--evidence flow-check` and report that no record was
written.) With no `FLOW_FINISH_GATE:` verdict line from any copy, the gate did
not run (issue #1547): report three **DID-NOT-RUN** rows, never SKIP rows. SKIP
is the gate's own `skipped` verdict, which it printed; a run that printed no
verdict (127, 126 `Not a directory`, a usage error) examined nothing and said
nothing, and the report must not make the two read alike.

The `check` plan is exempt from the counter-model enrolment `/flow:finish`
enforces - `/flow:check` produces no PR (issue #1366, the same reason as Step 5's
check-summary mode). Read one table row per step id (`lint`, `test`,
`typecheck`) from the runner JSON's `step_details`, and count each into
`CHECKS_RUN` / `CHECKS_PASS` / `CHECKS_WARN` / `CHECKS_FAIL`. Use the verdict
marker for the qualifications:

- `FLOW_FINISH_GATE: ok` (exit 0) - every step ran and passed.
- `FLOW_FINISH_GATE: warn (...)` (exit 3) - repeat the qualification verbatim. A
  `skipped gates:` name is a SKIP row and a `zero coverage:` or no-tests name is
  a WARN row - never a PASS.
- `FLOW_FINISH_GATE: fail` (exit 1) - the failing step is a FAIL row. `lint test
  typecheck` is one aggregate (issue #1152): when an earlier step fails, make
  halts there, and any later step's `step_details` entry carries `status:
  not-run` rather than running at all. That step is its own **NOT_RUN** row -
  never a PASS, and never left out of the table. Its detail is the entry's
  `not_run_reason` (e.g. "lint failed"), which names the stage that failed
  first. A NOT_RUN row counts into none of `CHECKS_RUN` / `PASS` / `WARN` /
  `FAIL` - it did not execute, so none of those are true of it - but it is
  still its own row in the report table, never folded into the FAIL row that
  caused it and never silently dropped.
- `FLOW_FINISH_GATE: skipped` (exit 4) - no runner and no Makefile gates: three
  SKIP rows.

When the runner is unavailable (no CPP checkout, no `uv`) the helper runs the
same three Makefile targets itself and prints `CPP_EXECUTION_EVIDENCE: none` -
the fallback writes no record. The runner prefers a step's Makefile target and
falls back to the configured tool, so a repository with no `lint:` target but a
ruff configuration still runs lint (issue #628). typecheck runs alongside lint
and test because every shipped CI template runs it as a hard step - a check that
omits it reports green on a tree CI will reject (issue #617).

### Step 4: Run Security Quick Scan

```bash
if [[ "$HAS_SECURITY" == "true" ]]; then
    echo "Running: security gate (flow_finish)"
    PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish
    SEC_EXIT=$?
    CHECKS_RUN=$((CHECKS_RUN + 1))
    if [[ $SEC_EXIT -eq 0 ]]; then
        CHECKS_PASS=$((CHECKS_PASS + 1))
    elif [[ $SEC_EXIT -eq 2 ]]; then
        # Exit code 2 = warnings only (HIGH findings)
        CHECKS_WARN=$((CHECKS_WARN + 1))
    else
        CHECKS_FAIL=$((CHECKS_FAIL + 1))
    fi
fi
```

### Step 5: Run Makefile Completeness Check (optional)

The audited gate helper owns the `lib.cicd` invocation contract (CPP-checkout
resolution, the `uv` check, the #430 `PYTHONPATH` / `uv run --project` shape -
issue #613). Its `--check-summary` mode is advisory - this step never blocks
the flow regardless of what it exits (issue #1027 gave `ok`/`warn`/`skipped`
their own exit codes - 0/3/4 - so it no longer always exits 0; count by the
printed word below, not by treating any exit as failure). Invoke it BARE
(#581 discipline; on exit 127 the helper is not installed - suggest
`/flow:repair` and count the check as DID-NOT-RUN, never SKIP - see below):

```bash
~/.claude/scripts/flow-finish-gate.sh --check-summary
```

- `FLOW_FINISH_GATE: ok` (exit 0) - count a PASS.
- `FLOW_FINISH_GATE: warn (zero coverage: <gates>)` (exit 3, issue #1027) - the named
  gates ran, exited 0, and a MEASURED PART of them examined NOTHING; count a WARN and
  repeat the runner's warning verbatim, since a check with no input produces a green that
  is not evidence - and for a multi-check gate the measurement names that check, not the
  whole gate.
- `FLOW_FINISH_GATE: warn` (exit 3) - count a WARN (non-blocking); this also means a test
  failed on the first attempt and PASSED when re-run against only its failed ids
  (issue #769) - the ids are on the `RERUN_PASSED:` line above the marker;
  proceed, but report them and never call the run a clean pass.
- `FLOW_FINISH_GATE: skipped` (exit 4) - `lib/cicd` or Makefile unavailable: count a SKIP.
- no `FLOW_FINISH_GATE:` verdict line (exit 127, 126 `Not a directory`, a usage
  error, anything) - the check did not run (issue #1547): count a **DID-NOT-RUN**,
  never a SKIP, which is the gate's own printed verdict.

### Step 5b: Guard Against Silently-Ignored New Files (advisory)

A blanket `.gitignore` rule (e.g. `*.json`) can swallow a file you meant to
commit - `git add` no-ops with no error (issue #430, Finding 1). Surface it:

```bash
if [ -n "$CPP_DIR" ] && [ -x "$CPP_DIR/scripts/check-ignored-additions.sh" ]; then
    "$CPP_DIR/scripts/check-ignored-additions.sh"
    IGN_EXIT=$?
    CHECKS_RUN=$((CHECKS_RUN + 1))
    # Exit 3 blocks in a linked worktree (issue #1258): a non-scratch ignored
    # file there was written by this run, and a clean clone will not have it.
    # In the primary checkout the script stays advisory and exits 0.
    if [ "$IGN_EXIT" -eq 0 ]; then
        CHECKS_PASS=$((CHECKS_PASS + 1))
    else
        CHECKS_FAIL=$((CHECKS_FAIL + 1))
    fi
fi
```

### Step 5c: Read the Execution Record

Ask the reader what the record just written supports, rather than restating the
table (issue #1366). Take the path THIS run printed in Step 2 -
`CPP_EXECUTION_EVIDENCE: <outcome> <path>` - and verify it, bare, from this
checkout:

```bash
python3 "$CPP_DIR/scripts/execution-evidence-verify.py" <path Step 2 printed>
```

Use the run's own path, not "the newest record": the store is shared by every
worktree of the repository, so the newest one can be another session's run.
`execution-evidence-verify.py latest flow-check` is the fallback and returns only
records made in THIS worktree. Skip this step when Step 2 printed
`CPP_EXECUTION_EVIDENCE: none`, printed no marker, or ran without `--evidence`,
and report `none` - never a neighbour's or an older record in its place.

- `EXECUTION_EVIDENCE: supported` (exit 0) - repeat its `EXECUTION_EVIDENCE_CLAIM`
  line verbatim. That sentence is the exact claim the record supports, and it
  says what it does NOT attest.
- `not-supported` (exit 3) - list each `EXECUTION_EVIDENCE_REASON`. This is the
  expected answer whenever a check failed, was skipped or examined nothing; it is
  the record agreeing with the table, not a second failure.
- `unknown` (exit 4), or `EXECUTION_EVIDENCE_LATEST: none` - say the run left no
  readable record. Never report it as supported.

The record covers lint, test and typecheck only. Steps 4, 5 and 5b are not in it,
and the report must not imply they are.

### Step 6: Report Results

Present a summary report:

```markdown
## Flow Check Results

| Check | Status | Details |
|-------|--------|---------|
| Lint (`make lint`) | PASS/FAIL/SKIP | All checks passed / 3 errors / No Makefile |
| Tests (`make test`) | PASS/FAIL/SKIP/NOT_RUN | 211 passed / 2 failed / No Makefile / lint failed |
| Typecheck (`make typecheck`) | PASS/FAIL/SKIP/NOT_RUN | No issues / 15 errors / No `typecheck:` target / lint failed |
| Security scan | PASS/WARN/FAIL/SKIP | Clean / 1 HIGH warning / 1 CRITICAL / lib/security not available |
| Makefile completeness | PASS/WARN/SKIP | 6/6 targets / 1 missing / lib/cicd not available |
| Execution record | supported/not-supported/unknown/none | the reader's claim, or its reasons |

**Summary: {CHECKS_PASS} passed, {CHECKS_WARN} warnings, {CHECKS_FAIL} failed ({CHECKS_RUN} checks run)**
```

Status symbols:
- **PASS** - Check succeeded
- **WARN** - Non-blocking issue found (proceed with caution)
- **FAIL** - Blocking issue found (fix before `/flow:finish`)
- **SKIP** - Check not available (no Makefile, lib not installed)
- **NOT_RUN** - Never executed because an earlier step in the same aggregate
  (`lint test typecheck`) failed first and `make` halted there. Distinct from
  SKIP: a SKIP step was never applicable, a NOT_RUN step would have run if an
  earlier one had passed. Never reported as PASS.

### Final Message

Based on results (evaluate the zero-check branch first):
- **No checks run (`CHECKS_RUN == 0`):** "No checks ran; this is unchecked, not a clean pass. Run the aggregate (`make lint test typecheck`) before relying on this report."
- **All pass:** "Ready for `/flow:finish`."
- **Warnings only:** "Warnings found but non-blocking. Review before `/flow:finish`."
- **Failures:** "Failing checks must be fixed before `/flow:finish`."

## Notes

- This command never commits, pushes, or modifies tracked files. It writes only
  the runner's resume file (`cpp-runs/` under the git directory in a git
  repository since issue #1409, `.claude/runs/` otherwise) and the execution
  record (`cpp-evidence/` under the git directory), neither of which is part
  of the tree
- It runs the same checks as `/flow:finish` Step 2, extracted for standalone use
- Lint, test and typecheck are the three steps every shipped CI template runs
  (`templates/workflows/ci-*.yml`, `woodpecker-*.yml`), and the `finish`/`check`
  runner plans carry the same three (issue #617). Keep the sets aligned: a step
  CI runs but the check omits turns this report into a false green
- Use it to validate changes before committing or as a pre-flight check
- The security gate uses the same `.claude/security.yml` configuration as `/flow:finish`
