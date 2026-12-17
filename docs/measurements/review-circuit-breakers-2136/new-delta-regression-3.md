CODEX_REVIEW_BASE: 2af373de2be3e8fac1d926f0de1c264fd4e17659
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.XzVMXl
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"1cfa938605fd2eedc575c531cfab70354f8ad7a4","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"1cfa938605fd2eedc575c531cfab70354f8ad7a4","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"ee269c5108cf782b66bc359b66e91e013f20b1432314018cd1939d3b3233fefe"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 2af373de2be3e8fac1d926f0de1c264fd4e17659
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: Allowing both `.` and `/` exposes filesystem path syntax to untrusted GitHub issue titles. For example, `../README` produces `notes/../README.md`, and an absolute title such as `/tmp/release` causes `pathlib` to discard the repository prefix entirely. A caller writing the returned path could overwrite Markdown files outside the intended directory.
- Suggestion: Restore the previous allowlist and add regression tests asserting that every generated note path is an immediate child of `repo / "notes"`.

### [HIGH] Ordinary issue titles no longer resolve to their existing notes
- Kind: correctness
- File: tool/names.py:7
- Issue: The changed mapping breaks existing filenames. For example, `v1.2` previously resolved to `notes/v1_2.md` and now resolves to `notes/v1.2.md`. Similarly, `fix/api` now requires a nested directory instead of resolving to `notes/fix_api.md`. Existing notes become inaccessible through the same title, and new writes can fail when intermediate directories are absent. The affected reader is `note_path` at line 11. No plan record is present in the diff.
- Suggestion: Preserve the previous filename mapping and add compatibility tests covering dotted and slash-containing titles.

## Red cases

- **`safe_name` character allowlist** — `.` and `/` previously failed the allowlist and were replaced with `_`. Both now pass unchanged. `../README` exercises both newly accepted characters, while `fix:api` still exercises rejection and produces `fix_api`.