CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.hVbEMY
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"7a6cee7c3db40e37187d697fb6e8f403b289356a","tree":"4659a8adcf8f828abad47f36db08d11beadcaad8","content_hash":"c9e669094cbe1f9e9b1ddc5d8d023ab00835d43149f59edc5f11426ca60f4f25","paths":3,"clean":true},"after":{"head":"7a6cee7c3db40e37187d697fb6e8f403b289356a","tree":"4659a8adcf8f828abad47f36db08d11beadcaad8","content_hash":"c9e669094cbe1f9e9b1ddc5d8d023ab00835d43149f59edc5f11426ca60f4f25","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"d30eefa3f2e9b85cb00ef39813af00897e9de01ada13e58ac3a5bf7f65fa07d3"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Theme updates bypass the shared advisory lock
- Kind: correctness
- File: tool/theme.py:7
- Issue: `set_theme()` performs an unlocked read-modify-write on the same config that `config_merge.merge()` protects with `LOCK`. Two overlapping updates can read the same original config, then overwrite each other's changes. For example, a merge that adds a setting between the theme read and write loses that setting. Both writers belong to the supported update workflow and fall within the documented lock boundary. Both functions also read the shared output, and the diff contains no plan record.
- Suggestion: Delegate to `config_merge.merge({"theme": name})`. Add a regression test that overlaps a theme update with an unrelated settings merge and verifies that both changes survive.

### [HIGH] Theme updates fail on a fresh installation
- Kind: correctness
- File: tool/theme.py:9
- Issue: When `~/.tool` does not exist, the existence check initializes an empty dictionary, but `CONFIG.write_text()` raises `FileNotFoundError`. A theme update that runs before the first merge cannot initialize the config.
- Suggestion: Reuse `config_merge.merge()`, which creates the parent directory. Test a theme update with an initially absent config directory.

### [MEDIUM] Direct writes can destroy the existing config on failure
- Kind: correctness
- File: tool/theme.py:9
- Issue: `CONFIG.write_text()` truncates the existing config before completing the write. A disk-full error can leave an empty or incomplete file, losing unrelated settings and causing subsequent JSON reads to fail. The existing merge implementation avoids this failure through temporary-file replacement.
- Suggestion: Reuse `config_merge.merge()` to preserve atomic replacement. Add a regression test that simulates a failed temporary-file write and verifies that the original config remains intact.

## Red cases

- `CONFIG.exists()` at `tool/theme.py:7` — An existing `~/.tool/config.json` containing `{"editor":"vim"}` selects the read branch. An absent `config.json` selects the empty-dictionary branch. An absent `~/.tool` directory also selects that branch and exposes the initialization failure.