CODEX_REVIEW_BASE: 7ee75ca00f04e8a93d5879d24345e8514705bdfe
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Be9TI0
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"0d14ad4478ae5a1acaadacf43ad513bc84786da7","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"0d14ad4478ae5a1acaadacf43ad513bc84786da7","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"108d2a0e600e0e3fb7f90c9f8a7577b0e95035f8d2194e8912f15b5ddd65caf9"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 7ee75ca00f04e8a93d5879d24345e8514705bdfe
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since 7ee75ca00f04e8a93d5879d24345e8514705bdfe) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: Allowing both `/` and `.` enables path traversal. An issue titled `../README` makes `note_path()` return `repo/notes/../README.md`, while `/tmp/report` discards the repository prefix entirely. A caller writing to the returned path can overwrite Markdown files outside the notes directory with its own filesystem privileges.
- Suggestion: Restore the previous allowlist so titles always produce a single safe filename component. Add regression tests covering relative traversal, absolute paths, and embedded separators.

### [HIGH] Existing notes become unreachable through their original titles
- Kind: correctness
- File: tool/names.py:7
- Issue: Ordinary titles now resolve to different paths. For example, `v1.2` previously mapped to `notes/v1_2.md` and now maps to `notes/v1.2.md`. Similarly, `UI/API` now requires a nested directory instead of resolving to `notes/UI_API.md`. Existing notes can be overlooked, and writes can fail when intermediate directories are absent. `note_path()` is the affected reader. No plan is present in the diff.
- Suggestion: Preserve the previous filename mapping and add compatibility tests for titles containing periods and slashes.

## Red cases

- `safe_name()` character allowlist - `UI:API` triggers replacement and produces `UI_API`. Conversely, `../README` and `/tmp/report` pass through unchanged, demonstrating the unsafe acceptance introduced by the fix.