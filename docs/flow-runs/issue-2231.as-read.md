<!-- flow-run n=1 id=e9ce84a6f6db43c989d37c238d96ce02 -->
## Run 1 - issue #2231 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2231
- Read at:      2026-12-25T09:40:52Z
- updatedAt:    2026-12-25T02:56:37Z   (context only - moves on comments and labels)
- Body digest:  cc32d8aaffdcc7b848caa733fdf216e5e2a3ce426e75cb8b470597d4bcba947a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2014 of 2014 (cap 16384)

### Body as read
## Purpose

Cut the next Claude Power Pack version once the release set from the claude-complete wave has landed, so consumers (Kyle first) can re-pin to a tagged commit. The owner performs the version bump and the tag; this issue is the checklist and the gate.

Current: `Current version: 16.1.0`, tag `v16.1.0`.

## Release set (all must be merged first)

- Blocked by #2220
- Blocked by #2208
- Blocked by #2213
- Blocked by #2196
- Blocked by #2228
- Blocked by #2209
- Blocked by #2163
- Blocked by #2223
- Blocked by #2230

## Checklist

- [x] All twelve issues above are closed by merged PRs (final merge `00b819a256f1b000be94e06734154b42d1fc0dd7`). #2227 was taken OUT of this release on 2026-12-25 (its rework did not converge in review; handed off for v17.0.1).
- [ ] The `main` push pipeline is green on the final merge commit.
- [ ] Decide the version: minor or major. #2220 changes default behavior (an unmeasured agy or Claude CLI version now warns and runs, where it refused before), and #2213 changes installed file modes.
- [ ] `CHANGELOG.md`: move `[Unreleased]` under the new version heading. Group as Security (#2148, #2211, #2208, #2223, #2213), Behavior changes (#2220), and Fixes (the rest of the wave's merges since v16.1.0).
- [ ] `CLAUDE.md`: update the `Current version:` line (the single source the update command reads).
- [ ] Tag the release commit `vX.Y.Z` and push the tag.
- [ ] Tell the Kyle side the tag and commit, so Kyle can re-pin after its dev-to-prod promotion. Kyle currently pins CPP `8e88d6255`.
- [ ] Run `/cpp:update` on the CPP host and confirm the managed refresh reports current.

## Known limits to state in the release notes

- Review receipts do not yet record the agy CLI version if #2230 slips; the run packet does.
- Any deferred items recorded on #2227 that were kept bound (false refusals during a sibling rebase).

Filed by the claude-complete wave orchestrator at the owner's request, 2026-12-24.
- Blocked by #2233
- Blocked by #2235
- Blocked by #2245


<!-- end of body -->
