# Draft facts adapter fixtures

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

The immutable server verification interface is pending an owner ruling. Even
structurally valid positive facts must emit no accepted receipt while it is
pending. Rehashing a local envelope cannot establish server origin.
