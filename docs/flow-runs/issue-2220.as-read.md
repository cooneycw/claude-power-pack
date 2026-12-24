<!-- flow-run n=1 id=b5493e03735c4c3a9d69c443409265ef -->
## Run 1 - issue #2220 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2220
- Read at:      2026-12-24T10:22:01Z
- updatedAt:    2026-12-23T19:54:32Z   (context only - moves on comments and labels)
- Body digest:  2f2b536df4b0cc2e155fe16a2eafa2a17b1306fec983374b2d8b68073a2ca96e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2764 of 2764 (cap 16384)

### Body as read
## Owner direction (2026-12-23)

> "i think we need to remove the sensitivity to the versions here"

The CLI wrappers refuse to run on any version they have not measured. In one day that blocked work three ways:

1. **agy-run (#2188, #2214):** `AGY_MEASURED_VERSIONS = ("1.6.2",)`, and `lib/agy_run.py` (around line 455) refuses everything else: `agy version '1.6.1' is not in measured versions (1.6.2); refusing an unmeasured CLI`. The host runs 1.6.1 (the owner's choice). `agy update` takes no version argument and installs only the latest release (1.6.3 at the time), so a measured-but-older version cannot be re-installed on demand. Result: no AGY reviewer is available at all, and work that needed a cross-family reviewer was parked.
2. **claude-run (#2205):** native Claude reviews on CLI 2.1.356 are refused because a `rate_limit_event` carries a key outside an exact allow-list. Downstream reviews had to pin an older retained consumer (2.1.322) only to get past the wrapper.
3. Every new agy or Claude release re-opens the same block until someone runs a live re-measurement and lands a PR (#2190 makes that one command, but still a required step).

## Proposal

Make version and shape drift **observable, not blocking**:

- `agy-run` / `claude-run` (and their `status` commands) **accept any installed version**, record the exact version in every receipt and transcript-derived attestation (as they already do), and print a clear **warning** when the version is outside the measured set, naming the measured set.
- Unknown fields in streamed events (the #2205 class) are **logged and ignored**, not refused, unless a field is one the wrapper actually depends on.
- Keep the measurement logs (`docs/measurements/agy-run/*-live-<version>.md`) as evidence of what was tested, not as an allow-list. A receipt consumer that requires a measured version can still check the recorded version itself.
- Keep refusing what is genuinely unsafe (for example a missing login, a missing sandbox flag, or an unparseable stream), with the reason named.

## Acceptance

- Red first: on the pre-change code, an unmeasured agy version (a stub reporting `9.9.9`) is refused; after the change it runs with a warning naming the measured set, and its receipt records `9.9.9`.
- Red first: a Claude stream event with an extra unknown key is refused before and accepted after (with a log line), while a missing REQUIRED key is still refused.
- `status` reports `ready (unmeasured version X; measured: ...)` instead of `not_ready`.
- Docs say plainly that the measured set is evidence, not a gate.

## Related

#2188 / #2214 (measured-set trust, the current gate), #2189 (single-source the version), #2190 (one-command live re-pin), #2205 (claude-run rate_limit_event refusal).


<!-- end of body -->
