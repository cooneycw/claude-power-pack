CODEX_REVIEW_BASE: 8091f48cae1228124c8b2e2f7025045bda02ca71
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Uue8lV
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"9e0327b8135b37131c07df0fdeae566d2aa30ca8","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"9e0327b8135b37131c07df0fdeae566d2aa30ca8","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"dc184063637591396ec9ab333343e5dc9e56a37700f4fe264ec8491b6af9b6d2"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 8091f48cae1228124c8b2e2f7025045bda02ca71
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 8091f48cae1228124c8b2e2f7025045bda02ca71) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: Allowing both `.` and `/` preserves parent-directory components and absolute paths from untrusted GitHub issue titles. For example, `note_path(Path("/repo"), "../README")` returns `/repo/notes/../README.md`, and `/tmp/report` produces `/tmp/report.md`. A caller writing a note can therefore overwrite Markdown files outside the notes directory with the developer's permissions.
- Suggestion: Restore the previous allowlist so each sanitized title is a single filename component. Add regression tests for parent traversal and absolute titles.

### [HIGH] Ordinary issue titles now produce incompatible note paths
- Kind: correctness
- File: tool/names.py:7
- Issue: The unchanged `note_path` reader now maps `CI/CD` to `notes/CI/CD.md` instead of `notes/CI_CD.md`, introducing a potentially nonexistent intermediate directory. Likewise, `v1.2` no longer maps to the existing `v1_2.md` note. Existing notes become undiscoverable through the same titles, and ordinary writes can fail. The diff contains no plan documenting this output change.
- Suggestion: Preserve the existing filename mapping and add compatibility tests covering titles containing slashes and periods.

## Red cases

- `safe_name` character allowlist - `../README`, `/tmp/report`, `CI/CD`, and `v1.2` now pass through unchanged. The previous allowlist replaced their periods and slashes with underscores. `CI:CD` still exercises the rejection branch and produces `CI_CD`.