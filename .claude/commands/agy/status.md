---
description: Check Antigravity (agy) CLI install, version (measured or not), login status, and #1886 runtime-evidence adapter readiness
allowed-tools: Bash(python3 ~/.claude/scripts/agy-run.py:*), Bash(AGY_RUNNER=*:*)
---

# Antigravity Status: Check AGY Readiness

Check that `agy` reports a well-formed version, and whether it is in the measured
version set in `lib/agy_run.py` (reported by `agy-run.py status`; the set is
evidence, not a gate, #2220), that the operator is signed in (refusing unsigned-in
state by name without reading `agy login --status` stdout or echoing raw
stderr), and that the `#1886` native AGY runtime-evidence adapter (`AgyAdapter`)
is registered in `lib.counter_model`.

## Instructions

Run `agy-run.py status` (read-only; never reads/copies credentials or prints
account details):

```bash
AGY_RUNNER=""
for cand in "$HOME/.claude/scripts/agy-run.py" "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/agy-run.py}" "scripts/agy-run.py"; do
    [ -n "$cand" ] && [ -f "$cand" ] && { AGY_RUNNER="$cand"; break; }
done
if [ -z "$AGY_RUNNER" ]; then
    echo "AGY_STATUS: not_ready (agy-run.py not installed; run /flow:repair)"
    exit 3
fi
python3 "$AGY_RUNNER" status --json
```

If `agy-run.py` exits `0` (`ready: true`), report:

- **Antigravity CLI:** installed, `cli.version`; in the measured set when `cli.version_measured` is `true`, otherwise say "unmeasured version X; measured: <cli.measured_versions>" (it still runs, with an `AGY_RUN_WARNING` on stderr)
- **Antigravity login:** signed in
- **Runtime-evidence adapter (#1886):** available (`runtime=agy`, roles `implementer, reviewer`)
- **Status:** `READY`

If `agy-run.py` exits `3` (`ready: false`), report `Status: NOT READY` and
relay the closed diagnostic from `cli.error`, `auth.error`, or
`runtime_evidence_adapter.error` verbatim:

- If `auth.state` is `not_signed_in` or `plan_selection_required`, tell the
  operator to sign in interactively with `agy`, then retry.
- If `cli.error` names malformed `--version` output, report it and point to
  `docs/scripts/agy-run.md`. An unmeasured but well-formed version is never a
  NOT READY cause.
- If `agy-run.py` is missing from `~/.claude/scripts/`, recommend `/flow:repair`.

## Notes

- Read-only check: modifies no files and writes no credentials.
- `agy-run.py` always builds an allowlisted child env with
  `AGY_CLI_DISABLE_AUTO_UPDATE=true` and emits `AGY_RUN_EXIT=<code>` on stderr.
