<!-- flow-run n=1 id=dde2606c093841ab9353f2239e926374 -->
## Run 1 - issue #1892 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1892
- Read at:      2026-12-14T03:04:43Z
- updatedAt:    2026-12-13T17:18:17Z   (context only - moves on comments and labels)
- Body digest:  3e11334502cc41479abd2a920f1b0e1abfbd028ec3241bcbe1c75d5ce69550aa   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1689 of 1689 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings remain open: measured packaging Option A/B, initial skill scope, and Qwen/OpenCode/other managed-harness coverage. Do not treat proposals as rulings.

Outcome: status distinguishes a faithful AGY installation from stale, incomplete
or unexaminable managed output without classifying foreign content as ours.

Acceptance:
- Extend install-drift.sh against the chosen installed plugin tree or loose
  skill root, comparing real installed files to a fresh build from the same
  source revision, including modes and explicit expected package membership.
- Changed or missing owned content and owned orphans are reported; foreign
  skills stay untouched. Zero validated packages is never current.
- Distinguish absent/unselected host from selected-but-broken installation and
  unreadable installation; integrate real drift verdicts into status/updater.

Dependencies: 1.3; current builder from 1.2.
Controls: pristine installation passes; altered reference, absent expected
package and stale owned orphan fail; unreadable install reports unknown.
Commit gate cases and demonstrate a blind comparator mutation is caught.
Readers/lanes: status/updater read actual install-drift output. Cover both
source checkout shapes, external cwd, chosen packaging and capability absence;
the unchosen packaging is explicitly outside this delivery.

Dependency links: #1889.


<!-- end of body -->
