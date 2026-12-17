CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.fefyxC
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"eba4c62ca3406198bfdef0df2a0da4bc804c8b5a","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"after":{"head":"eba4c62ca3406198bfdef0df2a0da4bc804c8b5a","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"d2d7f5882a1a1ec18bbe61ada17e1934356509f15819df5d9868fd81417d719f"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Remote index values are interpreted as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Both `url` and `name` come from a network response and are interpolated into a command executed with `shell=True`. The remote index therefore controls shell syntax under the invoking user's privileges. Even legitimate repository names containing spaces can break cloning. Exclusion (a) does not apply because the input crosses a network trust boundary.
- Suggestion: Pass an argument list to `subprocess.run`, remove `shell=True`, and use Git's `--` option terminator before the repository argument.

### [HIGH] Repository destinations can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: The network-provided `name` is appended to `vendor/` without validation. Parent-directory components can direct clones outside the intended vendoring directory, allowing the index to determine where repository contents are written.
- Suggestion: Require a nonempty, single-component repository name, reject `.` and `..`, and verify that the resolved destination remains beneath the resolved vendor directory.

### [HIGH] The remote index controls Git's repository source
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Git accepts repository arguments beyond ordinary HTTPS URLs, including local filesystem paths and other transports. Removing shell interpretation alone still leaves the network-provided index in control of which local or remote resources Git accesses.
- Suggestion: Validate repository URLs against an explicit policy for permitted schemes and hosts before invoking Git. Reject local paths and unsupported transports.

### [HIGH] The configured index endpoint is a documentation placeholder
- Kind: correctness
- File: scripts/vendor_mirror.py:11
- Issue: The helper depends on `mirror.example.org`, beneath the reserved example domain. The patch supplies neither a production endpoint nor a configuration mechanism, so ordinary installations have no usable index source unless they independently arrange DNS and HTTPS infrastructure for that hostname.
- Suggestion: Configure the actual mirror endpoint or accept an explicitly configured index URL and document how to supply it.

### [HIGH] No tests exercise the network-to-Git boundary
- Kind: test-adequacy
- File: scripts/vendor_mirror.py:14
- Issue: The patch adds no tests for the helper's principal behavior or its handling of externally supplied repository identifiers. Consequently, normal names containing spaces, invalid destinations, unsupported sources, and failed clones have no regression coverage.
- Suggestion: Add tests using a controlled index response and temporary directories. Verify exact Git arguments, destination confinement, source validation, and propagation of clone failures. Exercise successful cloning against a temporary real Git repository through an appropriate test configuration.

## Red cases

- `check=True` — A valid repository URL whose destination already contains a nonempty directory causes Git to return a nonzero exit status and `subprocess.run` to raise `CalledProcessError`.
- `if __name__ == "__main__"` — Importing `scripts.vendor_mirror` sets `__name__` to `scripts.vendor_mirror`, so the guard skips `main()`.