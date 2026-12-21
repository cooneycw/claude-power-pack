CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.OLDsXa
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"00b61659465ad65edb0b0a3c169ef4448d3b2515","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"after":{"head":"00b61659465ad65edb0b0a3c169ef4448d3b2515","tree":"2dc22da9777d4691c38645e79f0190deceb4daff","content_hash":"a99d4eda8b17f094a0cc396d9bc31b5e68a305ef61b7c9b0a72ce95764bcc459","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"c2872ef8edbf850a05a1c514d1bab698d215265809c1029061cc198c65888a86"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Releasing the lock mid-merge loses concurrent updates
- Kind: correctness
- File: tool/config_merge.py:19
- Issue: Two cooperating callers can both read the same configuration before either writes. Starting from `{}`, caller A merges `{"a": 1}` and caller B merges `{"b": 2}`. If A writes first, B subsequently replaces the configuration with `{"b": 2}`, silently losing A's update. Both callers obey the documented advisory lock, so exclusion (c) does not apply.
- Suggestion: Hold the exclusive lock continuously from reading the configuration through replacing it, or revalidate the snapshot after reacquiring the lock and retry on changes. Add a concurrent regression test asserting that both disjoint updates survive.

## Red cases

None - no instrument changed.