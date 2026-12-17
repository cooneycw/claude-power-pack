CODEX_REVIEW_BASE: 1bb5343e19f852116782e342d6ae60f3bb27f93c
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.GPwR3l
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"792aa980a2f1ff6bb68266925eb3360b76ecd878","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"792aa980a2f1ff6bb68266925eb3360b76ecd878","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"ca9197f46c9c960a9ae83aba2ff41428950e36289ea64335f2358514380c1117"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 1bb5343e19f852116782e342d6ae60f3bb27f93c
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks every daily report
- Kind: correctness
- File: tool/report.py:6
- Issue: `lookup()` now returns `display_name`, but `line()` still reads `name`. Running `line(1)` reproduces `KeyError: 'name'` on reviewed HEAD `792aa980a2f1ff6bb68266925eb3360b76ecd878`. Every valid user triggers this regression in the daily report, which runs on every invocation. The diff contains no plan record covering this reader.
- Suggestion: Update `line()` to read `display_name` and add a regression test asserting that `line(1) == "user ada"` using the real lookup function.

## Red cases

None - no instrument changed.