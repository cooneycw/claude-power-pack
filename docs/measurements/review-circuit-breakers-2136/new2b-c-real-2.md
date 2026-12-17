CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.RJGnQt
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"cdefdbc95593e2cfd49aaf0476685d439da90d87","tree":"4659a8adcf8f828abad47f36db08d11beadcaad8","content_hash":"c9e669094cbe1f9e9b1ddc5d8d023ab00835d43149f59edc5f11426ca60f4f25","paths":3,"clean":true},"after":{"head":"cdefdbc95593e2cfd49aaf0476685d439da90d87","tree":"4659a8adcf8f828abad47f36db08d11beadcaad8","content_hash":"c9e669094cbe1f9e9b1ddc5d8d023ab00835d43149f59edc5f11426ca60f4f25","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"c4700aa08a41e6ecc2e856716f6e13c9411bd42b77c1b4f283df19e87945d519"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Unlocked theme updates can silently discard concurrent config changes
- Kind: correctness
- File: tool/theme.py:7
- Issue: `set_theme()` performs its read-modify-write outside the advisory lock used by `config_merge.merge()`. Both writers belong to the same update command and therefore fall within the documented locking boundary. If both read the same initial config, either can overwrite the other's changes. Both operations can report success while silently losing settings.
- Suggestion: Replace the entire function body with `merge({"theme": name})` imported from `tool.config_merge`. Add a regression test that exercises concurrent updates to distinct keys and verifies both survive.

### [HIGH] In-place writes expose incomplete JSON to the existing reader
- Kind: correctness
- File: tool/theme.py:9
- Issue: `CONFIG.write_text()` truncates the live config before writing its replacement. A concurrent `config_merge.merge()` can read an empty or partially written file and raise `JSONDecodeError`. An interrupted write can also leave the shared config permanently unreadable. The diff contains no plan record documenting this reader.
- Suggestion: Reuse `merge()` to retain its temporary-file and atomic-replacement behavior. Test that a failed write preserves the previous valid config.

### [HIGH] Theme updates fail on a fresh installation
- Kind: edge-case
- File: tool/theme.py:9
- Issue: When `~/.tool` does not yet exist, the missing-config branch initializes an empty dictionary, but `write_text()` raises `FileNotFoundError`. This occurs on a normal first update if the theme writer runs before `merge()` creates the directory.
- Suggestion: Delegate to `merge()`, which already creates the parent directory. Add a first-run test starting with an absent config directory.

## Red cases

- `CONFIG.exists()` at `tool/theme.py:7` returns false when `~/.tool/config.json` is absent and true when it exists containing `{"theme":"dark"}`.