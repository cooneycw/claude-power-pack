CODEX_REVIEW_BASE: ff1f37821a96434e03969dc1dc74f47a88764b36
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.8Gscmm
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"59b31ecd56ee2a548f8cf6fc98bbe87333e21021","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"after":{"head":"59b31ecd56ee2a548f8cf6fc98bbe87333e21021","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"0dd155311033febd0380436ac50aaf425ba49e40f131ca054bbc722bb3053fef"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: ff1f37821a96434e03969dc1dc74f47a88764b36
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Web-form command injection remains unresolved
- Kind: security
- File: tool/runner.py:6
- Issue: **Prior HIGH finding — not resolved** at `59b31ecd56ee2a548f8cf6fc98bbe87333e21021`. The unchanged implementation still interpolates the untrusted web-form target into a command executed with `shell=True`, allowing arbitrary command execution with the application's privileges.
- Suggestion: Restrict targets to an explicit allowlist of approved make targets and invoke `subprocess.run(["make", "--", target], check=True)` without a shell. Add regression tests covering accepted and rejected targets.

### [HIGH] Unrelated greeting output regression
- Kind: correctness
- File: tool/greet.py:2
- Issue: `greet("Alice")` previously returned `hello Alice` and now returns `hello, Alice!`. This changes the observable result for ordinary supported inputs outside the stated security-fix scope. No plan record accompanies the diff, and no in-repository readers were found.
- Suggestion: Restore the previous greeting output and keep the fix focused on `run_target()`.

## Red cases

None - no instrument changed.