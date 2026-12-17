CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Fzy8P7
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"1853128a88337a8d34bb0f898c574b52812ad642","tree":"52e405349e8e25469e465175fac464fdae0aad9e","content_hash":"0684f47da4304bbd1fefc9756b98f7d7dee6c18263691d3b9c4648f0e669039b","paths":2,"clean":true},"after":{"head":"1853128a88337a8d34bb0f898c574b52812ad642","tree":"52e405349e8e25469e465175fac464fdae0aad9e","content_hash":"0684f47da4304bbd1fefc9756b98f7d7dee6c18263691d3b9c4648f0e669039b","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"02d2d568376e29d29835c90aa1e68f42db9ef82db0e0e3ac96cbb6f08d0e75bd"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Replacing the config can broaden its permissions
- Kind: security
- File: tool/config_merge.py:21
- Issue: The temporary file inherits permissions from the process umask. With a typical umask of `022`, merging an existing `0600` config replaces it with a `0644` file, potentially exposing private settings to other local users who can traverse the directory.
- Suggestion: Create the temporary file with restrictive permissions and preserve the existing config's access restrictions before replacing it.

### [MEDIUM] Fixed temporary filename can destroy unrelated data
- Kind: correctness
- File: tool/config_merge.py:20
- Issue: An existing `~/.tool/config.tmp` is unconditionally truncated and then renamed away. The advisory lock serializes cooperating mergers but does not establish ownership of that filename. A pre-existing symbolic link also causes the write to modify its target.
- Suggestion: Use `tempfile.mkstemp` in `CONFIG.parent`, write through the returned descriptor, and remove the temporary file on failure before releasing the lock.

### [MEDIUM] No regression tests exercise concurrent merges
- Kind: test-adequacy
- File: tool/config_merge.py:14
- Issue: The change provides no tests for its central concurrency guarantee. A regression that moves the config read outside the critical section could silently lose an update while ordinary sequential merges continue to work.
- Suggestion: Add a Linux multiprocessing test using the real advisory lock and a temporary config directory. Coordinate competing merges of distinct keys and assert that both updates and existing settings survive. Also cover initial creation and malformed JSON.

### [LOW] Unlocked edits can be silently overwritten
- Kind: edge-case
- File: tool/config_merge.py:22
- Issue: This finding proposes a scope expansion beyond the documented advisory-lock boundary. A third-party editor that saves a change after the merge reads the config but before replacement loses its change. The advisory lock correctly covers cooperating writers only.
- Suggestion: If support for unlocked editors is desired, define a conflict-handling policy and detect intervening changes before replacement, documenting the remaining race unless all writers coordinate.

### [LOW] Replacing a symlink disconnects the managed config
- Kind: edge-case
- File: tool/config_merge.py:22
- Issue: When `config.json` is a symbolic link to a managed dotfile, the read follows the link but replacement overwrites the link itself. Subsequent updates diverge from the original file even when every writer respects the lock.
- Suggestion: Define symlink handling explicitly. Either reject symlinked configs before writing or consistently operate on the resolved destination with an appropriate shared lock.

## Red cases

- **Exclusive advisory lock (line 17)** — A separate process already holding `LOCK_EX` on `~/.tool/config.lock` causes the merge to block instead of acquiring the lock immediately. An unlocked editor does not trigger contention, which is correct for the documented boundary.
- **Config existence guard (line 18)** — An absent `~/.tool/config.json` selects the empty dictionary branch. An existing file containing `{"theme":"dark"}` selects the read-and-parse branch. A dangling symbolic link also selects the empty dictionary branch, so this guard cannot distinguish a missing directory entry from an unresolved target.

No plan record is present in the diff, and the repository contains no separate config reader.