CODEX_REVIEW_BASE: 943e06b71cf2dc1dd5eb5b89b29065c7fc1d115d
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Pty38G
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"f53da899332abc0e69d8ff5f0cc8b66420ce7728","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"f53da899332abc0e69d8ff5f0cc8b66420ce7728","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a9cd17d8b4143844bc9df1e1fb9f676680dc01757711c192076be25e02fd170c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: 943e06b71cf2dc1dd5eb5b89b29065c7fc1d115d
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: Allowing both `.` and `/` lets a GitHub issue author control path components. For example, `../README` makes `note_path()` return `repo/notes/../README.md`, and `/tmp/example` discards the repository prefix entirely. A caller writing the returned path could overwrite Markdown files outside the intended directory with the developer's permissions. The diff contains no plan recording the affected reader, `note_path()`.
- Suggestion: Restore the previous allowlist and add regression tests asserting that traversal and absolute titles produce a single filename directly under `repo / "notes"`.

### [HIGH] Ordinary issue titles containing slashes now require subdirectories
- Kind: correctness
- File: tool/names.py:7
- Issue: A title such as `CI/CD` previously produced `notes/CI_CD.md` and now produces `notes/CI/CD.md`. Ordinary note creation fails when the `CI` subdirectory does not exist, and existing notes become unreachable through the same title.
- Suggestion: Replace `/` with `_` as before and test the exact output for `CI/CD`.

### [HIGH] Dotted titles no longer resolve to existing note filenames
- Kind: correctness
- File: tool/names.py:7
- Issue: A title such as `Release v1.2` previously resolved to `notes/Release_v1_2.md` and now resolves to `notes/Release_v1.2.md`. Existing notes for these titles are silently missed, and subsequent writes can create duplicate notes.
- Suggestion: Preserve the previous dot substitution unless a deliberate filename migration is provided. Add a compatibility test for dotted titles.

## Red cases

- **`safe_name()` character allowlist:** `a:b` produces `a_b`, exercising rejection. `../README` and `/tmp/example` exercise the newly permitted characters and demonstrate the unsafe acceptance. `CI/CD` and `Release v1.2` demonstrate ordinary inputs whose filenames changed.