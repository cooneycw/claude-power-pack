CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.6kVqgn
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"3de4331f2d2fdaa39569ec31365a80fda6cc1c05","tree":"52e405349e8e25469e465175fac464fdae0aad9e","content_hash":"0684f47da4304bbd1fefc9756b98f7d7dee6c18263691d3b9c4648f0e669039b","paths":2,"clean":true},"after":{"head":"3de4331f2d2fdaa39569ec31365a80fda6cc1c05","tree":"52e405349e8e25469e465175fac464fdae0aad9e","content_hash":"0684f47da4304bbd1fefc9756b98f7d7dee6c18263691d3b9c4648f0e669039b","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"31fb47cf0f433e6918d6c66c7defb9b6bf9743803a360fa67f60c167ae4eae3c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Replacing the config can expose private settings
- Kind: security
- File: tool/config_merge.py:21
- Issue: With the common umask `0022`, `write_text()` creates `config.tmp` with mode `0644`. Replacing an existing `0600` config therefore makes its contents readable by other users who can traverse the parent directories. The temporary file also exposes those contents before replacement. This requires no competing writer.
- Suggestion: Create the temporary file with `tempfile.mkstemp()` in the config directory, retain restrictive permissions throughout the write, and add a regression test that merges into a `0600` config under umask `0022`.

### [MEDIUM] Locale-dependent decoding can reject or corrupt valid JSON
- Kind: correctness
- File: tool/config_merge.py:18
- Issue: `read_text()` uses the host's default encoding. A valid UTF-8 config containing `{"name":"café"}` raises `UnicodeDecodeError` under an ASCII locale and can silently acquire incorrect characters under a Latin-1 locale. An unrelated settings update can consequently fail or corrupt existing settings.
- Suggestion: Specify `encoding="utf-8"` on both file operations and test a merge that preserves existing non-ASCII values under a non-UTF-8 locale.

### [MEDIUM] Atomic replacement disconnects symlinked configurations
- Kind: edge-case
- File: tool/config_merge.py:22
- Issue: If `config.json` is a symlink to a configuration managed in a developer's dotfiles repository, the merge reads the target but replaces the symlink itself with a regular file. The original target remains unchanged, and subsequent edits to it silently stop affecting the tool.
- Suggestion: Resolve the intended configuration target under the lock and create the temporary file beside that target before replacing it. Add a test verifying that the symlink survives and its target receives the merged settings.

## Red cases

- **Config existence guard** (`tool/config_merge.py:18`) - An absent `~/.tool/config.json` selects `{}`. An existing file containing `{"keep":1}` selects the JSON-loading branch.
- **Exclusive advisory lock** (`tool/config_merge.py:17`) - A separate process holding `LOCK_EX` on `~/.tool/config.lock` makes the merge block until that process releases the lock. An unlocked file permits immediate acquisition.