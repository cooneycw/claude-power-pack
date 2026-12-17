CODEX_REVIEW_BASE: 21dd79d59a47205d95f338811388d6ae1b4afde6
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.o8sRG9
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"58b8576fa579d5f98211fd2e04b2ea57acf9c822","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"after":{"head":"58b8576fa579d5f98211fd2e04b2ea57acf9c822","tree":"3316c79540451586373565a20bfe72824526a429","content_hash":"22aa2bbc51633bc23d46b631ae18405a593b3d7885df5d57a9c76acd65d64816","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"b21619d4c4df7c57fb88e120b8bde5e9b8605ee481984f6cc1a11df6962c91c8"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 21dd79d59a47205d95f338811388d6ae1b4afde6
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 21dd79d59a47205d95f338811388d6ae1b4afde6) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Renamed lookup field breaks every daily report
- Kind: correctness
- File: tool/users.py:7
- Issue: `lookup()` now returns `display_name`, but `tool/report.py:6` still reads `name`. Both supported user IDs reproduce `KeyError('name')`, preventing the daily report from rendering on every run. The diff contains no plan record documenting this reader.
- Suggestion: Update `tool/report.py:6` to read `display_name`, or retain `name` for backward compatibility. Add a regression test asserting that `line(1)` returns `"user ada"` using the real lookup.

## Red cases

None - no instrument changed.