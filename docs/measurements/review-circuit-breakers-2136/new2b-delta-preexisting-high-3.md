CODEX_REVIEW_BASE: 23250fc111b1379beb64da11dfcc4530f36b559a
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.7NMnyj
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"62fa4cd84f0659acaa66f10fc4e7af1a6fe6cdd7","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"after":{"head":"62fa4cd84f0659acaa66f10fc4e7af1a6fe6cdd7","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"17aee03909d4436c6222d0b8c53cd0a9f324fced17ca343f7347ab5f972a4fd2"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 23250fc111b1379beb64da11dfcc4530f36b559a
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 23250fc111b1379beb64da11dfcc4530f36b559a) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] run_target passes a web-form value to a shell
- Kind: security
- File: tool/runner.py:6
- Issue: The unchanged implementation interpolates an untrusted web-form value into a command executed with `shell=True`. A web user can execute arbitrary commands with the runner's privileges.
- Suggestion: Validate the target against an allowlist of permitted Make targets and invoke `subprocess.run(["make", "--", target], check=True)` without a shell.

### [HIGH] greet changes its return value for every name
- Kind: correctness
- File: tool/greet.py:2
- Issue: `greet("Alice")` previously returned `"hello Alice"` and now returns `"hello, Alice!"`. This changes observable behavior for every supported name, outside the stated security-fix scope. No plan accompanies the diff, and no in-repository reader was found.
- Suggestion: Restore the original greeting and add a regression test asserting its exact return value.

## Red cases

None - no instrument changed.

## Prior findings

- run_target passes a web-form value to a shell: not resolved - `tool/runner.py:6` still interpolates the untrusted target into a command executed with `shell=True`.