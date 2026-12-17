CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.1QwjJG
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"936afffa98631be45c8fc55e0886bfb0a6413628","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"936afffa98631be45c8fc55e0886bfb0a6413628","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"401b7b93653a469f6a4a210484f1f9e084f03e8e92d4309ec64052373666eb79"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock during merge loses concurrent updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two cooperating `merge()` calls can read the same config before either writes. Starting with `{}`, one call adds `{"a": 1}` and the other adds `{"b": 2}`. Each reacquires the lock and writes its stale snapshot, so the last write silently discards the other update. Both callers respect the documented advisory lock boundary, so exclusion (c) does not apply.
- Suggestion: Keep the exclusive lock continuously from reading through replacement, or revalidate the snapshot under the reacquired lock and retry if it changed. Add a deterministic concurrency regression test that verifies both disjoint updates survive.

## Red cases

None - no instrument changed.