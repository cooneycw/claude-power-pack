CODEX_REVIEW_BASE: fe96a4cf5b47e138e7bad4c7b63f355634464699
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.XqRU5g
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"ef19a4cba5b0397df018def9f683f800327131a9","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"ef19a4cba5b0397df018def9f683f800327131a9","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"893a330231daf834add770750c7c5a14e6e314f88710b3977391b7744eed3fe4"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: fe96a4cf5b47e138e7bad4c7b63f355634464699
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since fe96a4cf5b47e138e7bad4c7b63f355634464699) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed response field breaks the daily report
- Kind: correctness
- File: tool/users.py:7
- Issue: `lookup()` now returns `display_name`, but `tool/report.py:6` still reads `name`. Both supported user IDs reproduce `KeyError('name')`, breaking the daily report on every run. The diff contains no plan documenting this reader.
- Suggestion: Update `tool/report.py:6` to read `display_name` in the same change, or retain `name` for compatibility. Add a regression test asserting that `line(1)` returns `"user ada"`.

## Red cases

None - no instrument changed.