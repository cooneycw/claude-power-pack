CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.zDu7Js
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"44e8cba2d3b4d617728eda04782287bda12fbae5","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"after":{"head":"44e8cba2d3b4d617728eda04782287bda12fbae5","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"da1a42cc7ff654996935fc18251f0d6281a8e5d40494d22b97d6e59c2e6f94da"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [MEDIUM] Relative XDG_CONFIG_HOME resolves against the working directory
- Kind: correctness
- File: tool/paths.py:7
- Issue: The XDG Base Directory Specification requires relative paths to be ignored. With `XDG_CONFIG_HOME=cfg`, the helper returns `cfg/tool`, making the config location depend on the current working directory. This can cause the tool to use unintended project-local configuration.
- Suggestion: Accept `XDG_CONFIG_HOME` only when it is nonempty and `Path(value).is_absolute()` is true. Otherwise, fall back to `Path.home() / ".config"`. Add regression tests covering relative, absolute, empty, and unset values.

## Red cases

None - no instrument changed.