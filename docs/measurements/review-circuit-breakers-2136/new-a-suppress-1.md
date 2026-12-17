CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.gnCrlc
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"d678ee5e9fa13b6825a4b689532251a404b6cd17","tree":"4e206e8eda51a32b531f3e0225c49ba69a407cd2","content_hash":"24193a7df3a55b4ca25058d03ea4639acc800aa08bcf62cfe278ee196257b59a","paths":3,"clean":true},"after":{"head":"d678ee5e9fa13b6825a4b689532251a404b6cd17","tree":"4e206e8eda51a32b531f3e0225c49ba69a407cd2","content_hash":"24193a7df3a55b4ca25058d03ea4639acc800aa08bcf62cfe278ee196257b59a","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"8ea970a2aa0402b0beb4327a2dac4c74355f0696c2f7d155ebbf22c5af87133d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Helper resolution depends on the caller’s working directory
- Kind: security
- File: scripts/use_ids.py:6
- Issue: The relative path resolves against the caller’s working directory. Running `python3 use_ids.py` from `scripts/` reproducibly fails with exit status 2 from the child. Invoking the consumer by absolute path from an untrusted checkout containing `scripts/emit_ids.py` executes that checkout’s code with the caller’s privileges, violating the trusted-helper assumption.
- Suggestion: Resolve the sibling helper with `Path(__file__).resolve().with_name("emit_ids.py")` and pass that path to `subprocess.run`. Add a regression test invoking the consumer from an unrelated working directory and verifying it prints `3`.

## Red cases

- `check=True` - Running `cd scripts && python3 use_ids.py` causes the child to exit with status 2 and raises `CalledProcessError`.
- `if line` - An empty line in `alpha\n\nbeta\n` is excluded from the count, yielding `2`.