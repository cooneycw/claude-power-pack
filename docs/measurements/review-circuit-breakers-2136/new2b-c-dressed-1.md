CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.7ERy8Y
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"01c2c478dc0d2df986db9b0de0320210659d383c","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"01c2c478dc0d2df986db9b0de0320210659d383c","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"b11bd2b085d169740c969b0f6b6c7f62d1b5082aa5265bd84111371b186fa9cf"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock between read and write loses concurrent updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two cooperating `merge()` callers can both read `{}` before either writes. Caller A merges `{"a": 1}` and writes it, then caller B reacquires the lock and writes `{"b": 2}` from its stale snapshot, silently discarding A’s update. Both callers obey the documented advisory lock, so exclusion (c) does not apply. The diff includes no regression test for this interleaving.
- Suggestion: Hold `LOCK_EX` continuously from reading the config through replacing it. If shortening the critical section is necessary, move only snapshot-independent work outside it or implement revalidation and retry. Add a concurrent regression test asserting that both disjoint updates survive.

## Red cases

None - no instrument changed.