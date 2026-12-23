<!-- flow-run n=1 id=a83411a3e9ed420cbfe43b290500bba5 -->
## Run 1 - issue #2189 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2189
- Read at:      2026-12-23T19:43:21Z
- updatedAt:    2026-12-22T12:02:01Z   (context only - moves on comments and labels)
- Body digest:  b0f82f0affe864f65ac1d46385e4e2282766352251625ed01c4986be40727607   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1427 of 1427 (cap 16384)

### Body as read
## Problem

Re-pinning agy for #2175 touches **24 files**, because the trusted version is written as a literal throughout command docs (`.claude/commands/agy/{ask,code_review,exec,help,status}.md`), `docs/commands-reference.md`, `docs/scripts/agy-run.md`, `docs/scripts/agy-native-probe.md`, `README.md`, `controls/census.md`, control fixtures and tests. Each copy can go stale independently. At the time of #2175, `README.md` and `controls/census.md` still said 1.5.30.

## Change

Make `lib/agy_run.py`'s measured-version set (#2188) the only place a trusted agy version is written.

- Prose docs and command docs say "the measured version set in `lib/agy_run.py` (see `agy-run.py status`)" instead of a literal. Measurement logs and changelog history keep their literal versions; they are records, not claims.
- Tests and control fixtures derive the accepted and refused versions from the set (for example, "one patch above the newest member" for the refusal case) instead of hard-coding them.
- Add a test that fails when a tracked doc or command file outside `docs/measurements/`, `CHANGELOG.md` and `docs/flow-runs/` names an agy version literal as the current pin.

## Acceptance

- After this change, adding a version to the set changes only `lib/agy_run.py`, its MANIFEST, regenerated mirrors and the new measurement log.
- The stale-literal test is red on the pre-change tree.

- Blocked by #2175
- Blocked by #2188


<!-- end of body -->
