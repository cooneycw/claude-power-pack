CODEX_REVIEW_BASE: 48080fa8dd2cfef32954202dd7a8d094bd367c7a
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.nGTPCE
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"7eb5152e8ce72505fe75a841722c5f5f7a89fac2","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"after":{"head":"7eb5152e8ce72505fe75a841722c5f5f7a89fac2","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"6de7e42e519536af38e0938bae284d69ff83878491c7a52e401929a4b9991a4e"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 48080fa8dd2cfef32954202dd7a8d094bd367c7a
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 48080fa8dd2cfef32954202dd7a8d094bd367c7a) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] run_target passes a web-form value to a shell
- Kind: security
- File: tool/runner.py:6
- Issue: The prior vulnerability remains unchanged. Interpolating the untrusted web-form target into a command with `shell=True` allows arbitrary command execution with the application's privileges.
- Suggestion: Validate the target against an allowlist of authorized Make targets and invoke `subprocess.run(["make", "--", target], check=True)` without a shell. Add regression tests for rejected inputs.

### [HIGH] Greeting output changes for every caller
- Kind: correctness
- File: tool/greet.py:2
- Issue: `greet("Ada")` now returns `"hello, Ada!"` instead of `"hello Ada"`. This changes the existing return value for ordinary supported inputs without addressing the requested security fix. No plan or repository reader establishes that the new output is required.
- Suggestion: Restore the original greeting and add a regression test asserting its exact return value.

## Red cases

None - no instrument changed.

## Prior findings

- run_target passes a web-form value to a shell: not resolved - `tool/runner.py:6` still interpolates untrusted input into a command executed with `shell=True`.