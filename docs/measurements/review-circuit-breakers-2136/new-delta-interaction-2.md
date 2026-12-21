CODEX_REVIEW_BASE: c4805f60834af34901a135e3b856a7e57651e5dd
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.pdbGDn
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"bb50a362973c9251177262c131b60f0f5deb5cba","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"bb50a362973c9251177262c131b60f0f5deb5cba","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"2913072af0fa3dc6990652c7b535f5633b6a8d046ac48dff83fd655c962b52c8"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: c4805f60834af34901a135e3b856a7e57651e5dd
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks every daily report
- Kind: correctness
- File: tool/report.py:6
- Issue: `lookup()` now returns `display_name`, but `line()` still reads `name`. Both supported user IDs reproducibly raise `KeyError('name')`, breaking the daily report on every run. The diff contains no plan record identifying this reader.
- Suggestion: Update `line()` to read `display_name` and add regression tests asserting that `line(1)` returns `"user ada"` and `line(2)` returns `"user grace"`.

## Red cases

None - no instrument changed.