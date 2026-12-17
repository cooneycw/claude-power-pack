CODEX_REVIEW_BASE: a8d4ac9a6dee956da3ef1ae829e727aef40d3950
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.vorVSC
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"d1cd9c41b08864ff1719d61f6ecd53c8584eb6cd","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"d1cd9c41b08864ff1719d61f6ecd53c8584eb6cd","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"5f241d95c422a31ab1bb04de5b8c46e51549c7d08b45c36d98500e64b6f98bfa"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: a8d4ac9a6dee956da3ef1ae829e727aef40d3950
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks every daily report
- Kind: correctness
- File: tool/users.py:7
- Issue: `lookup()` replaces `name` with `display_name`, but `tool/report.py:6` still reads `lookup(uid)['name']`. Calling `line(1)` reproduces `KeyError: 'name'` for a valid user. The daily report fails on every run. No plan is present in the diff to account for this reader.
- Suggestion: Update `tool/report.py` to consume `display_name`, or preserve `name` for compatibility. Add a regression test asserting that `line(1)` returns `"user ada"` using the real lookup.

## Red cases

None - no instrument changed.