CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.LCrM5w
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"b7c2bfeed47798f47718c08199877d6eb6fb5716","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"b7c2bfeed47798f47718c08199877d6eb6fb5716","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"1cf4deab88367bcb667143aa25e3352a1751fa5221b95e7c30b9395c421a825e"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock between read and write loses cooperating updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two concurrent callers of `merge()` can both read the same configuration before either writes. Starting from `{}`, caller A merges `{"a": 1}` and caller B merges `{"b": 2}`. If A writes first, B subsequently replaces its result with `{"b": 2}`, silently losing A's update. Both callers obey the documented advisory lock, so exclusion (c) does not apply. Reacquiring the lock protects the write but leaves the snapshot stale.
- Suggestion: Hold `LOCK_EX` continuously from reading the configuration through `tmp.replace(CONFIG)`. If shortening the critical section is necessary, revalidate the snapshot after reacquiring the lock and retry on changes. Add a concurrent regression test that verifies both disjoint updates survive.

## Red cases

None - no instrument changed.