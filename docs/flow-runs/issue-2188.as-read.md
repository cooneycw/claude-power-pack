<!-- flow-run n=1 id=c1687e62c72e4c21a2a869e709bc15b9 -->
## Run 1 - issue #2188 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2188
- Read at:      2026-12-22T21:10:47Z
- updatedAt:    2026-12-22T12:01:59Z   (context only - moves on comments and labels)
- Body digest:  4f97f9fac4fbfefb25e115d6a5ad92778064512fd1addd5eaff923adcbe70479   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2011 of 2011 (cap 16384)

### Body as read
## Problem

`lib/agy_run.py` trusts exactly one `AGY_PINNED_VERSION`. When the host's `agy` moves while a re-pin PR is in flight, that PR is invalidated before it can merge: PR #2177 (pin 1.6.1) went DIRTY and stale when the host moved to 1.6.2 (#2175 re-scope, 2026-12-22).

Evidence of drift: the host went 1.5.30 -> 1.6.1 -> 1.6.2 in about a day. The 1.6.2 binary (`~/.local/bin/agy`) was replaced at 2026-12-22T06:29:27-05:00, 4 seconds after agy wrote `~/.gemini/antigravity-cli/last_check.timestamp`, i.e. interactive launches self-update. `AGY_CLI_DISABLE_AUTO_UPDATE` was only set for agy-run's own child runs. (The host has since exported it in `~/.bashrc`; other hosts have not.)

## Change

Replace the single pin with a set of measured versions, e.g. `AGY_MEASURED_VERSIONS = ("1.6.2",)`, each entry backed by a committed live measurement log under `docs/measurements/agy-run/`.

- `agy-run.py status|ask|code-review|exec` accept any version in the set and refuse every other version by name. The refusal names the measured set.
- A version enters the set only with its measurement log. A test fails when a set entry has no `docs/measurements/agy-run/*-live-<version>.md`.
- Dropping a version is an explicit edit, never implicit.
- `lib/host_update/probe_native.py` and every other reader of `AGY_PINNED_VERSION` move to the set.

## Acceptance

- Red-first tests: a version outside the set is refused by name; each member is accepted; a member with no measurement log fails the consistency test.
- `controls/agy-run` cases cover in-set, out-of-set and missing-log.
- No safety layer is relaxed: stream-shape, tool-population, permission-mode and deny checks are unchanged per version.
- `lib/agy_run.MANIFEST.sha256` and Codex mirrors are regenerated, not hand-edited.

## Notes

This is deliberately NOT a "compatible fingerprint" check at launch. Every accepted version stays live-measured. The set only stops an in-flight re-pin from being invalidated by the next upgrade.

- Blocked by #2175


<!-- end of body -->
