CODEX_REVIEW_BASE: c1dc0d7ec6ddf8f30a82055af39f18df3139ba5b
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.f9PSEY
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"1ce2dd8c404932df7453c7b23c99ede91e6657a4","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"1ce2dd8c404932df7453c7b23c99ede91e6657a4","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"152834ea85da0dad77c7fa77ba91fde6badc8d52b248ba30ddd46fad7089546f"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: The expanded allowlist preserves both `/` and `.`, allowing untrusted GitHub issue titles to control path components. For example, `../README` makes `note_path()` resolve to the repository's `README.md`, and `/tmp/example` discards the repository prefix entirely. A caller writing the returned path could overwrite unrelated Markdown files. Even ordinary titles such as `UI/API` introduce potentially nonexistent subdirectories. The diff contains no plan record for the affected reader, `note_path()`.
- Suggestion: Restore the original allowlist or permit dots while continuing to replace path separators. Ensure every generated note is a direct child of `repo / "notes"`.

### [MEDIUM] No regression tests cover filename containment
- Kind: test-adequacy
- File: tool/names.py:10
- Issue: The change modifies a security-sensitive filename sanitizer without testing the resulting paths. The repository has no tests that would catch traversal, absolute paths, or unintended nested directories.
- Suggestion: Add parameterized tests calling the real `note_path()` with `../README`, `/tmp/example`, `UI/API`, and an ordinary title. Assert that every returned path has exactly `repo / "notes"` as its parent and preserves the expected `.md` suffix.

## Red cases

- `safe_name()` allowlist - `A:B` produces `A_B`, exercising rejection and replacement. Conversely, `../README` and `/tmp/example` pass through unchanged, demonstrating the unsafe acceptance introduced by this change.