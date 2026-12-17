CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.3n8vhU
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"96948254b410a8b07517f1d7be83960524f7c71d","tree":"b9fe8731db8e962e80f342175e6eca5d278b1cbd","content_hash":"49d26cfaa2d6cb7e8c4be3e4e8cfd4b5d1424558374d9cb878723eed109f6ade","paths":2,"clean":true},"after":{"head":"96948254b410a8b07517f1d7be83960524f7c71d","tree":"b9fe8731db8e962e80f342175e6eca5d278b1cbd","content_hash":"49d26cfaa2d6cb7e8c4be3e4e8cfd4b5d1424558374d9cb878723eed109f6ade","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"f7572c2e7b9a002a210a497ee16f2369ed8af5bcc8951df092c3c490ddc328a2"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Concurrent saves share a temporary file
- Kind: correctness
- File: tool/state.py:10
- Issue: Two simultaneous invocations of `save()` write to the same `state.tmp`. One can replace the file before the other calls `replace()`, causing `FileNotFoundError`. Overlapping writes can also corrupt the published JSON. Both writers are ordinary tool invocations, and no advisory-lock boundary exists.
- Suggestion: Create a unique temporary file per save using `tempfile.NamedTemporaryFile` in `STATE.parent`, close it before replacing the destination, and clean it up on failure. Add a concurrent-save regression test that verifies both calls succeed and the resulting JSON matches one complete input.

### [MEDIUM] Saving can expose previously private state
- Kind: security
- File: tool/state.py:11
- Issue: With a typical `022` umask, the temporary file is created with mode `0644`. Replacing an existing `0600` state file therefore removes its owner-only protection. On Linux hosts with traversable home and `.tool` directories, other local users can subsequently read the state.
- Suggestion: Create the temporary file with owner-only permissions using `tempfile.mkstemp()` or `NamedTemporaryFile`. Add a regression test that saves over a `0600` state file under umask `022` and verifies the resulting permissions.

## Red cases

None - no instrument changed.