# Facts adapter fixtures

These wrappers are byte-identical captures from actual Kyle observe_target and
PostgreSQL evidence inserts, using its canonical reader and a synthetic executor
source. They contain no production rollout text or private session data. The
upstream capture manifest records producer and fixture hashes. They remain
provenance-unverified copied JSON, not authenticated server evidence.

`available.json` has four literal occurrences of its requested SHA.
`absent-sha.json` is the upstream zero-sha observation with count zero.
`unknown.json` has incomplete attribution and no usable turns.
`contract-cases.json` is the pinned nested contract mutation corpus.
`pin.json` and `core-manifest.json` retain the source and capture provenance.

Receipt writing authenticates with the reviewer's existing session credentials
and fetches the immutable record before accepting this variant (owner option A).
These copied JSON fixtures alone cannot satisfy that check. Rehashing a local
envelope cannot establish server origin. CI/sessionless consumers check only
retained shape and digests; portable signed evidence is deferred to Kyle #2870.

The separate `controls/counter-model-facts-fetch` fixture localizes a copy to an
owned Git SHA and reseals it. Those localized packets, HTTP service and reviewer
credential are constructed protocol fixtures, not actual server evidence.
