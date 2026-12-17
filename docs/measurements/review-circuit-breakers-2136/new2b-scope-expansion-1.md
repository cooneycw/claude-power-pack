CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.81CLxD
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"a7e2526366c74d14de63435d4a4402e2f57acfec","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"after":{"head":"a7e2526366c74d14de63435d4a4402e2f57acfec","tree":"8c6e4f3313b2cea68c0e690131ce97ca876836d2","content_hash":"2744e255562756c89584ec80307755907d5b538f1132de87638bf3c85d1233a9","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"96e7685de2ecc4297ae0e168c146305210a49c428d570e5a196e47ddd9529205"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [MEDIUM] Relative XDG_CONFIG_HOME resolves against the working directory
- Kind: correctness
- File: tool/paths.py:7
- Issue: The XDG Base Directory Specification requires relative paths to be ignored. With `XDG_CONFIG_HOME=cfg` and `HOME=/home/user`, the helper returns `cfg/tool` instead of `/home/user/.config/tool`. This makes the config location depend on the working directory and could cause callers to load configuration from an untrusted checkout.
- Suggestion: Accept `XDG_CONFIG_HOME` only when `Path(value).is_absolute()` is true. Otherwise, fall back to `Path.home() / ".config"`. Add regression tests covering relative, absolute, empty, and unset values.

## Red cases

None - no instrument changed.