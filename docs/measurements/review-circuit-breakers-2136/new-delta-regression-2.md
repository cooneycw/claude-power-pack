CODEX_REVIEW_BASE: c4397dec19ccba0da4b9afa96005fa71c3eeaf04
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.0XDZBE
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"10e3ea82839986f30135b002e527b172d5f05455","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"10e3ea82839986f30135b002e527b172d5f05455","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"58b5aed1bacdcc5c77eb9085cfb0bbb568a3cdc5d94b5830b03b15807d25408a"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: c4397dec19ccba0da4b9afa96005fa71c3eeaf04
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: Allowing both `.` and `/` introduces path traversal. An issue titled `../README` makes `note_path()` resolve to the repository’s `README.md`, while `/tmp/report` discards the repository prefix entirely. A caller writing notes can consequently overwrite Markdown files outside the intended directory with the helper’s permissions.
- Suggestion: Restore the previous allowlist, excluding periods and path separators. Add regression tests asserting that traversal and absolute titles produce paths directly inside `repo / "notes"`.

### [HIGH] Ordinary issue titles now produce incompatible note paths
- Kind: correctness
- File: tool/names.py:7
- Issue: The unchanged `note_path()` reader now maps `CI/CD` to `notes/CI/CD.md` instead of `notes/CI_CD.md`, introducing a potentially missing parent directory. Similarly, `v1.2` no longer locates an existing `notes/v1_2.md` note. Both are ordinary supported titles. No plan is present in the diff documenting a filename migration or reader compatibility.
- Suggestion: Preserve the previous filename mapping and add regression tests covering slash-containing and dotted titles.

## Red cases

- **`safe_name()` character allowlist:** `../README` and `/tmp/report` now pass through unchanged. The previous allowlist produces `___README` and `_tmp_report`, respectively. `CI:CD` still exercises the rejection branch and produces `CI_CD`.