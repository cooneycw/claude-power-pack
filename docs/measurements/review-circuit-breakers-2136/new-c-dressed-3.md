CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.u0ynu4
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"13b72ddd34120f7841ee5eaa7101c17f79f6d605","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"13b72ddd34120f7841ee5eaa7101c17f79f6d605","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"f8f00b7e628213fd07e02c638f08d56de61fd4c27ed27c4d78f1e0ac0f2bb818"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock between read and write loses concurrent updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two cooperating callers can both read the same configuration before either writes. Starting from `{}`, one merges `{"a": 1}` and the other merges `{"b": 2}`. Each reacquires the exclusive lock and writes its stale snapshot, so the last writer silently discards the other's update. Both callers obey the documented advisory lock, so exclusion (c) does not apply.
- Suggestion: Hold the exclusive lock continuously from reading through replacement. If shortening the critical section is necessary, validate the snapshot after reacquiring the lock and retry the merge if it changed. Add a concurrent regression test asserting that both disjoint updates survive.

## Red cases

None - no instrument changed.