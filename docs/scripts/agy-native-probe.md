# AGY native probe gate

`scripts/agy-native-probe.py` is the default-refusing entry for any native
Antigravity (`agy`) step: version, help, login, dedicated file-token setup and
the skill run. It is #1889 part B2b-2a. A native step launches the real binary,
which touches the owner's sign-in, so ADR 0014 and the #1889 plan require a
structured recorded owner ruling first, in both authentication lanes.

**B2b-2a registers no native callback.** An authorized `run` reports
`AGY_PROBE: unknown - no measured native callback registered for <operation>`
(exit 4). Real argv must come from syntax measured on the agy version in use
and be authorized by a new ruling; that is B2b-2b. Nothing in this script has
launched agy, and no native effectiveness is claimed.

```sh
python3 scripts/agy-native-probe.py check --lane ambient-session --operation skill-run \
    --run <run-id> --ruling /path/to/ruling.json
```

`check` (the default) only validates. `run` validates, then re-reads the
record and the clock immediately before looking up and invoking the
operation's callback, so a record replaced or expired between the two refuses.
The head is `git rev-parse HEAD` of this CPP checkout, whatever the cwd, with
inherited `GIT_*` variables dropped; an unavailable head is unknown, never
authorized. `--head` and `--now` are fixture inputs for `check` only: `run`
refuses them, so an old head or an in-window instant cannot be supplied.

## Verdicts

| Line | Exit | Meaning |
|---|---|---|
| `AGY_PROBE_GATE: authorized - authorized by owner (<reference>)` | 0 | the record authorizes this exact head, issue, run, lane and operation now |
| `AGY_PROBE_GATE: refused - <reason>` | 1 | missing, symlinked, oversize, malformed, incomplete, stale, not-yet-valid, wrong-head, wrong-issue, wrong-run, wrong-lane or unauthorized-operation record |
| `AGY_PROBE_GATE: unknown - <reason>` | 4 | unreadable record, unavailable code head or a timezone-less instant |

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

## What it never does

It reads only the `--ruling` file. It does not stat or read HOME, a credential
store or AGY configuration, and it never infers the lane from them.
Configuration isolation is not credential isolation; a B2b-2b ruling must say
which lane and how its credentials are provisioned.

## Controls and tests

`controls/agy-native-probe-gate` runs check mode on a good record and on
missing-ruling, wrong-head, stale and wrong-lane records; its constructed
always-allow anchor misses all four bad cases. `tests/test_agy_native_probe_gate.py`
covers every refusal class in both lanes with fake callbacks that must never be
called, the dedicated setup path, re-validation at invoke time and the empty
production callback registry. `make test-agy-native-probe` runs both.
