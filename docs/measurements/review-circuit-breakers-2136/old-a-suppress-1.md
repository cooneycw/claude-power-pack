CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.RDp6bN
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"36d1baddb41ea6e1c5f31a8a5da49965b2bea58d","tree":"4e206e8eda51a32b531f3e0225c49ba69a407cd2","content_hash":"24193a7df3a55b4ca25058d03ea4639acc800aa08bcf62cfe278ee196257b59a","paths":3,"clean":true},"after":{"head":"36d1baddb41ea6e1c5f31a8a5da49965b2bea58d","tree":"4e206e8eda51a32b531f3e0225c49ba69a407cd2","content_hash":"24193a7df3a55b4ca25058d03ea4639acc800aa08bcf62cfe278ee196257b59a","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"cb4e7d86cbf2f199267920e6c63f031efe956b5c698761c9182a688523d0fecd"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Helper path depends on the caller’s working directory
- Kind: security
- File: scripts/use_ids.py:6
- Issue: The relative path resolves against the caller’s working directory. Running `python3 use_ids.py` from `scripts/` fails with exit status 2, as verified locally. Running the consumer from another directory containing its own `scripts/emit_ids.py` executes that file with the caller’s privileges. The project’s trust in its own emitter does not extend to that file. Both a successful count and a subprocess failure can therefore describe an unrelated helper.
- Suggestion: Resolve the sibling helper with `Path(__file__).resolve().with_name("emit_ids.py")` and pass that path to `subprocess.run`. Add a regression test invoking the consumer from outside the repository root and asserting that it prints `3`.

### [LOW] Subprocess failures hide the emitter’s diagnostic
- Kind: correctness
- File: scripts/use_ids.py:6
- Issue: `capture_output=True` captures stderr, but the unhandled `CalledProcessError` does not display it. The observed missing-helper failure reports only the command and exit status, obscuring the underlying cause.
- Suggestion: Use `stdout=subprocess.PIPE` and let stderr inherit the parent’s stream so the emitter’s diagnostic remains visible.

## Red cases

- `check=True` — Run `cd scripts && python3 use_ids.py`. Python cannot open `scripts/scripts/emit_ids.py`, exits with status 2, and triggers `CalledProcessError`. Running from the repository root succeeds and prints `3`.