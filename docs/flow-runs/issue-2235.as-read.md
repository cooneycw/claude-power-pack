<!-- flow-run n=1 id=ae2eda261c20479faf8099f3facf95e4 -->
## Run 1 - issue #2235 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2235
- Read at:      2026-12-24T18:13:36Z
- updatedAt:    2026-12-24T16:33:15Z   (context only - moves on comments and labels)
- Body digest:  c2d9e4ba5b5e8dbd29fefe7a9c2850ac131e381a7f1f12eab6698f3fcd6e37ca   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2490 of 2490 (cap 16384)

### Body as read
## Problem

#2220 removed the version sensitivity from `agy-run` and `claude-run` (owner direction, 2026-12-23: "remove the sensitivity to the versions"). One exact Codex version pin remains, in the counter-model facts route:

`scripts/counter-model-receipt.py:1640`
```python
_facts_require(facts["cli_version"] == "0.167.1"
               and isinstance(facts["reader_sha256"], str)
               and facts["reader_sha256"] in FACTS_READER_SHA256S)
```

Facts produced under any other codex-cli version are refused as "facts do not match the closed schema". The host runs codex-cli 0.179.0 today, and 0.180.0 is already downloaded (`~/.codex/packages/app-server-daemon/releases/0.180.0-...`). Every Codex release since 0.167.1 has therefore been refused on this route, which is the route managed (Kyle substrate) sessions use to prove Codex review facts.

The ordinary Codex review path (`scripts/codex-review-run.sh`) has no version gate and has run on 0.179.0 throughout the claude-complete wave, so this is confined to the facts route. Unverified: how often that route is exercised today, and whether Kyle's pinned CPP hits it.

Related, lower severity: one test in `tests/test_codex_review_run.py` skips unless the real codex-cli is exactly 0.167.1, so that probe has not run for many releases.

## Fix (same policy as #2220)

- Accept any well-formed `cli_version`; record it (it is already in the facts); keep refusing what the reader DEPENDS on: the reader hash allow-list, unknown record kinds, missing attribution.
- If the reader's correctness really depends on the CLI's rollout format, bind that through the record-shape checks that already exist (`unknown_records == 0`, the closed record-kind set), not through the version string. Say which it is.
- Keep a measured-versions list as evidence and surface "unmeasured version" as a warning plus a recorded flag, as #2220 does for agy.
- Make the version-gated test run against whatever codex-cli is installed, or name precisely what it needs.

## Acceptance

- Red first: facts with `cli_version` 9.9.9 and an otherwise valid shape are refused before and accepted after, with the version recorded and flagged unmeasured; an unknown record kind or a reader hash outside the allow-list is still refused.
- `controls/counter-model-facts` and `controls/counter-model-facts-fetch` keep at least one BAD case each and pass `--strict`.

Found while answering an owner question after #2220 merged, claude-complete wave, 2026-12-24.


<!-- end of body -->
