# AGY native probe gate

`scripts/agy-native-probe.py` is the default-refusing entry for any native
Antigravity (`agy`) step: version, help, login, dedicated file-token setup and
the skill run. It is #1889 parts B2b-2a (the gate) and B2b-2b (comment
verification and the first registered steps). A native step launches the real
binary, which touches the owner's sign-in, so ADR 0014 and the #1889 plan
require a structured recorded owner ruling first, in both authentication lanes.

**Registered steps (B2b-2b), ambient-session lane only**
(`lib/host_update/probe_native.py`, argv measured on agy 1.5.30 / 1.6.2):

| Operation | argv | Facts reported (sanitized) |
|---|---|---|
| `version` | `agy --version` | the version and `measured` (whether it is in `AGY_MEASURED_VERSIONS` in `lib/agy_run.py`); it follows agy-run (#2220): an unmeasured version is reported, not failed, and only non-zero or malformed output fails |
| `help` | `agy --version`, then `agy --help` | exit 0, sha256 of the text, the measured subcommands (login, logout, mcp, plugin, update) present |
| `skill-run` | `agy --version`, then `agy -p <prompt> --output-format stream-json --print-timeout 300s --settings <deny rules> --sandbox` in an empty scratch workspace | the installed probe skill's sha256, the tool names used, and whether agy's answer equals the first body line of `~/.gemini/config/skills/code-quality/SKILL.md` |

`skill-run` leaves slash and skill expansion ON (no `--disable-slash-commands`)
because skill loading is what it tests; it reuses the deny rules, sandbox,
stream parser and tool allowlist of `lib/agy_run.py`, so a completed non-read
or unmeasured tool fails it. A match is the weakest useful claim: a guess could
in principle match, and a non-match does not say why. The probe skill must
already be installed for agy; the step never installs anything.

`login` and the dedicated file-token `setup` handle credentials (ADR 0015,
#2656) and are **not registered**: an authorized request reports
`AGY_PROBE_GATE: unknown - no measured native callback registered for this
lane and operation` (exit 4) and launches nothing. No dedicated-lane step is
registered at all.

```sh
python3 scripts/agy-native-probe.py check --lane ambient-session --operation skill-run \
    --run <run-id> --ruling /path/to/ruling.json
```

`check` (the default) only validates the record, offline. `run` validates,
refuses unless this script, `lib/host_update/**`, `lib/agy_run.py` and the `lib/source_fingerprint.py` it imports match
HEAD (no uncommitted or untracked changes), then, immediately before the
callback, re-reads the record, the clock and the head, verifies the cited
comment through GitHub (below), and looks the callback up by (lane,
operation), handing it the validated binding. A record replaced or expired, or
code that moved, between the checks refuses.

The head is `git rev-parse HEAD` of this CPP checkout, whatever the cwd, with
inherited `GIT_*` variables dropped, and only when `--show-toplevel` IS this
checkout's root: a copy vendored inside another repository has no head and
reports unknown. `--head` and `--now` are fixture inputs for `check` only:
`run` refuses them.

`run` prints exactly one gate line, from the final decision, then
`AGY_PROBE: ran <op> - <facts JSON>` (exit 0) or `AGY_PROBE: failed - <reason>`
(exit 1, the step launched and its evidence was negative or unexaminable).

## Verdicts

| Line | Exit | Meaning |
|---|---|---|
| `AGY_PROBE_GATE: authorized - record validated (<reference>)` | 0 | `check`: the record matches this exact head, issue, run, lane and operation now. It says nothing about who wrote the comment |
| `AGY_PROBE_GATE: authorized - record validated; cited comment verified as posted by the owner account (<reference>)` | 0 | `run`: the above, plus the comment check |
| `AGY_PROBE_GATE: refused - <reason>` | 1 | missing, symlinked (file or a parent swapped during the open), oversize, malformed, too deeply nested, out-of-range number, incomplete, stale, not-yet-valid, wrong-head, wrong-issue, wrong-run, wrong-lane or unauthorized-operation record; gate code differing from HEAD; a comment that is not this ruling or was superseded |
| `AGY_PROBE_GATE: unknown - <reason>` | 4 | unreadable record, unavailable code head, a timezone-less instant, GitHub unreachable, or no registered callback for an authorized step |

Every refusal and unknown returns before any callback is looked up.

## Ruling record (schema 1)

```json
{
  "schema": 1,
  "authority": "owner",
  "reference": "https://github.com/cooneycw/claude-power-pack/issues/1889#issuecomment-<id>",
  "issue": 1889,
  "run": "<run id>",
  "reviewed_head": "<full 40-hex CPP commit the owner reviewed>",
  "lane": "ambient-session | dedicated-file-token",
  "operations": ["version", "help", "login", "setup", "skill-run"],
  "valid_from": "2026-12-11T00:00:00Z",
  "valid_until": "2026-12-12T00:00:00Z"
}
```

All ten fields are required and type-checked (`schema` and `issue` are
integers, not booleans or floats). `authority` must be `owner`, and the
`reference` comment must be on the same issue the record names. `operations`
lists only what the ruling allows; `setup` is the dedicated file-token lane's
setup path, refused in the ambient-session lane even when listed. The window
must be non-empty, at most 7 days and timezone-aware. The record is opened
once without following symlinks or blocking, must be a regular file on that
descriptor, and at most 64 KiB is read. Verdict reasons are fixed text and
control characters are escaped, so a record cannot add a verdict line.

The record is a recorded authority **reference**, not cryptographic proof of
who ruled: the linked comment is where a reader checks the owner's words. It
binds the reviewed head, run and window so an old or borrowed ruling is not
reusable permission. The historical attempt-4 probe and its one-run ruling do
not satisfy it.

## Comment verification (run mode)

`lib/host_update/probe_ruling.py` reads the cited comment with `gh api` and
requires: it is on #1889 in this repository; its author is the `cooneycw`
account with author association OWNER; its body carries exactly one line

```text
AGY-PROBE-RULING: run=<run> head=<40-hex> lane=<lane> operations=<op,op> valid_until=<ISO 8601>
```

restating the record's run, head, lane, operations and `valid_until`; and no
later OWNER comment on #1889 carries an `AGY-PROBE-RULING:` or
`AGY-PROBE-REVOKE: run=<run>` line for the same run. A failed or malformed
GitHub answer is unknown, never verified.

**Limit:** this proves the owner's ACCOUNT posted the comment, not that the
owner typed it. An agent session's `gh` holds that account's token and could
post a passing comment, so agents never post ruling comments. That is a
procedure, not something the check can see.

## What it never does

`check` reads only the `--ruling` file and git. A subprocess test runs the real
entry under a Python audit hook and shows it opens and lists nothing under
HOME (open, listdir and scandir are audited; a bare stat is not).

`run` launches agy with the allowlisted environment of `lib/agy_run.py` (PATH,
HOME, LANG, TERM, XDG_*). In the ambient lane agy finds its own sign-in under
the real HOME; CPP never reads, copies or moves it. The only HOME file CPP
reads is the installed probe skill's `SKILL.md`.

## Controls and tests

`controls/agy-native-probe-gate` runs check mode on a good record and on
missing-ruling, wrong-head, stale, wrong-lane, operation-not-authorized and
deeply nested records; each BAD case pins exit 1, and its constructed
always-allow anchor misses all six. `tests/test_agy_native_probe_gate.py` pins
each BAD case's exact reason, runs every refusal class in both lanes and for
`login` with per-(lane, operation) recording callbacks that must never be
called, and covers comment verification against a fake GitHub, the
gate-code-state check, the head re-read at invoke, and the default head from
a linked worktree and a depth-1 `filter=tree:0` clone (fixture-owned).
`tests/test_agy_native_probe_callbacks.py` runs the registered steps against a
fake agy on PATH. `make test-agy-native-probe` runs the gate suite, the control
and a smoke.

## Readers of the verdict

- `scripts/check-negative-controls.py`, through `controls/agy-native-probe-gate`
  (the `AGY_PROBE_GATE:` prefixes and exit codes).
- The `make test-agy-native-probe` smoke (the exact no-ruling refusal line).
- The CLI itself, which branches on `Decision.authorized` / `exit_code`.
- The person reading a live-run result posted on #1889.
