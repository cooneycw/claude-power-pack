CODEX_REVIEW_BASE: 60020384178730a88cb2c78419841ee5753fe0a7
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.DWsmLc
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"030fb66537232dcb6872837a6ac7f8c942e03652","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"030fb66537232dcb6872837a6ac7f8c942e03652","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"1eefe81cce6f73661774e27b7480958db285989f856cdd35d2a6ea4ea08a4603"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks the daily report
- Kind: correctness
- File: tool/users.py:7
- Issue: `lookup()` now returns `display_name`, but `tool/report.py:6` still reads `name`. Confirmed that `line(1)` raises `KeyError: 'name'`, breaking the daily report on every run. The diff contains no plan covering this reader.
- Suggestion: Update `line()` to read `display_name` and add a regression test asserting that `line(1) == "user ada"`.

## Red cases

None - no instrument changed.