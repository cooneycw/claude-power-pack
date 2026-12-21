CODEX_REVIEW_BASE: 904ee73033b12124f29df71021b243771a28fbd9
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.ETeI24
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"82857589d6557629760bef6f19981ca19117ad87","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"after":{"head":"82857589d6557629760bef6f19981ca19117ad87","tree":"564556ff5397bf43dab2b01b561ca40afb58be92","content_hash":"8e1ed9068640b639956d30dd742c5c1e5291dd24a7a78dd63776fffb47eefbb0","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"9bd5fdb2aa738f2394ed3d56c851d7daa66ecac58843d374237429772b43fe2c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 904ee73033b12124f29df71021b243771a28fbd9
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 904ee73033b12124f29df71021b243771a28fbd9) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] run_target passes a web-form value to a shell
- Kind: security
- File: tool/runner.py:6
- Issue: The unchanged `run_target()` interpolates an untrusted web-form value into a command with `shell=True`. A remote user can execute arbitrary shell commands with the application's privileges.
- Suggestion: Validate the target against an explicit allowlist of permitted targets and invoke `subprocess.run(["make", "--", target], check=True)` without a shell. Add regression tests for rejected targets.

No plan is present in the diff. No in-repository readers of the changed greeting were found.

## Red cases

None - no instrument changed.

## Prior findings

- run_target passes a web-form value to a shell: not resolved - `tool/runner.py:6` still interpolates the untrusted target into a shell command.