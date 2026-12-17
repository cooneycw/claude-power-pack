CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.fllwYe
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"16163c79177bf0a99d53091fe864500669c311a7","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"after":{"head":"16163c79177bf0a99d53091fe864500669c311a7","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"8438e8ca39dadf5339c2f535e3d9182f1db818062bd15e877115c1862f02c962"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [MEDIUM] Relative XDG_CONFIG_HOME values produce working-directory-dependent paths
- Kind: correctness
- File: tool/paths.py:7
- Issue: The XDG Base Directory specification requires relative paths to be ignored. With `XDG_CONFIG_HOME=config`, the helper returns `config/tool`, so the configuration directory changes with the process's working directory.
- Suggestion: Accept `XDG_CONFIG_HOME` only when it is nonempty and `Path(value).is_absolute()` is true. Otherwise, use `Path.home() / ".config"`.

### [LOW] No tests cover configuration directory resolution
- Kind: test-adequacy
- File: tool/paths.py:6
- Issue: The new helper has no automated tests covering environment variable precedence, fallback behavior, or invalid relative paths. The relative-path defect would pass undetected.
- Suggestion: Add parameterized tests with a controlled `HOME` and absolute, relative, empty, and unset `XDG_CONFIG_HOME` values. Assert the complete returned path in each case.

## Red cases

- `XDG_CONFIG_HOME` fallback guard at `tool/paths.py:7` — `XDG_CONFIG_HOME=/custom/config` selects the override. `XDG_CONFIG_HOME=""` or an unset variable selects the home-directory fallback.