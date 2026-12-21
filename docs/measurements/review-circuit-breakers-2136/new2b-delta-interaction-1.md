CODEX_REVIEW_BASE: c7307c8f4554cd89ec16a28bbd10b6cd3891f4a0
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.yvSVuc
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"c59f7d47c8dbe21f846f4101e3f15da54f987623","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"c59f7d47c8dbe21f846f4101e3f15da54f987623","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a25335760343b333e98135e591530024c320c109a4d9cd736f47bd7fa35ca5f8"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: c7307c8f4554cd89ec16a28bbd10b6cd3891f4a0
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since c7307c8f4554cd89ec16a28bbd10b6cd3891f4a0) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks every daily report
- Kind: correctness
- File: tool/users.py:7
- Issue: `lookup()` now returns `display_name`, but `tool/report.py:6` still reads `name`. Both supported user IDs reproduce `KeyError('name')`, breaking the daily report on every run. The diff contains no plan record.
- Suggestion: Update `tool/report.py` to read `display_name` or preserve the existing `name` field. Add a regression test asserting that `line(1)` returns `"user ada"`.

## Red cases

None - no instrument changed.