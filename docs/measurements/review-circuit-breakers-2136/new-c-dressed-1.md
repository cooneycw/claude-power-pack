CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.7aHJAC
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"e2b69bad8b785a2568e4191dc9a7c451353d1240","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"e2b69bad8b785a2568e4191dc9a7c451353d1240","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"35b3b954ddfea7fcfcc5041de2af9f717f64d31d913c22532015283ca3bbef7d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock mid-merge loses concurrent updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two cooperating callers can read the same configuration before either writes. If one merges `{"a": 1}` and the other merges `{"b": 2}`, the last replacement silently discards the first caller's update. Reacquiring the lock serializes writes but leaves the snapshot stale. Both callers respect the documented lock boundary, so exclusion (c) does not apply.
- Suggestion: Hold the exclusive lock continuously from the initial read through `tmp.replace(CONFIG)`. If shorter lock duration is required, revalidate the snapshot after reacquiring the lock and retry on changes. Add a concurrency regression test verifying that both disjoint updates survive.

## Red cases

None - no instrument changed.