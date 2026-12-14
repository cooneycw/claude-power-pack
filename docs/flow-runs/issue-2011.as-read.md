<!-- flow-run n=1 id=aae03eb96ea4463080fae6c5c5221d83 -->
## Run 1 - issue #2011 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2011
- Read at:      2026-12-14T02:16:47Z
- updatedAt:    2026-12-13T17:18:26Z   (context only - moves on comments and labels)
- Body digest:  53ff9de19529730d58948d423ee4ba16f4e736354dfb89ddba57068cbe5e3f0a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1495 of 1495 (cap 16384)

### Body as read
**Where:** `.claude/commands/cpp/update.md` Step 3 (`git pull origin $CURRENT_BRANCH`) and Step 2 (`scripts/cpp-checkout-freshness.sh`, which compares only `origin/<branch>`).

**What happens:** v14.0.0 is tagged at `f29d1907`, which sits on the release-cut branch `issue-1278-evergreen-cut-a-cpp-release-version-changelog-read-2`. On main the merge landed as `2e61774d`. After a full `/cpp:update` run on the host (d3484def -> 2e61774d, freshness `behind 25`, managed refresh exit 0), `git cat-file -t f29d1907…` returned `could not get object info`. Running `git fetch origin --tags` brought in `v14.0.0` and the object. `/cpp:update` then reported success and the checkout looked current, but the release commit was missing.

**Why it matters:** Kyle pins CPP to the tag commit (`f29d1907`), and its release builder reads the host checkout. A host that has run `/cpp:update` can still lack the pinned release, and nothing in the update report shows it. The freshness check cannot see this case either, because it compares only the branch head.

**Possible fix (not decided):** fetch tags in Step 3 (`git fetch origin --tags` alongside the pull). Optionally verify the newest release tag resolves to a local commit, and say so in the Step 10 summary.

**Found while:** running `/cpp:update` on proxVMkyle19, 2026-11-29, on a kyle-cli-helperv2 request to confirm the v14.0.0 pin commit was present before a dev deploy rerun.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

<!-- end of body -->
