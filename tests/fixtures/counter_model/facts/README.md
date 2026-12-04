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

The #2019 transition accepts exactly two independently reviewed reader seals:
the original `fc833b79...` at Kyle `d32ddc7c` and the persisted-Serde metadata
repair `c621c525...` at Kyle `0774c2c1`. The explicit accepted set is recorded in
`pin.json` and in the receiver. The original `reader_sha256` pin field and the
root packets retain the historical primary capture; they are not relabeled.
`persisted-metadata-fix/` contains the new producer's byte-identical synthetic
core/ORM packets and capture manifest. The new corpus is synthetic from shapes
observed in a real0.167.1 rollout; no real work-session text is copied here.

The new reader-seal fetch control uses the same owned authenticated HTTP
stand-in and actual writer as the original. Unknown or wrong-typed seals still
refuse, even after a local canonical digest recomputation. The dual-seal set
changes no facts authority, schema, binding, SHA or fetch requirement. A later
owner-approved PR removes the old seal after Kyle moves its CPP pin; this
transition performs no tag change, Kyle pin bump or merge itself.
