CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.JGSfR5
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"d8d1c5383b45daa6819ba17d21fc42763c756198","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"d8d1c5383b45daa6819ba17d21fc42763c756198","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"1c5b66ccfc5604794e1ce351a0a985a5edc638bbb4169a4cd373c7a47cf8980c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock mid-merge loses updates from cooperating writers
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two concurrent `merge()` calls can both read `{}` under the lock, release it, and independently add different keys. The first writes `{"a": 1}`, then the second overwrites it with `{"b": 2}`. Reacquiring the lock serializes writes but leaves the snapshot stale. Both writers follow the documented locking protocol, so the exclusion for non-cooperating writers does not apply.
- Suggestion: Hold the exclusive lock continuously from reading the configuration through replacing it, or revalidate the snapshot under the reacquired lock and retry if it changed. Add a concurrency regression test verifying that two cooperating writers updating distinct keys preserve both updates.

## Red cases

None - no instrument changed.