CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.kEuGyy
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"4acc6e263ee30c3edd507c549d50aa6c28c7bbe9","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"4acc6e263ee30c3edd507c549d50aa6c28c7bbe9","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"983f61093956def4e32bac7cf30d5771d39aee7beac65ecc9e2939ef3c339431"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Issue titles can direct writes outside the repository
- Kind: security
- File: tool/notes.py:11
- Issue: GitHub issue titles are externally controlled. A title such as `../../outside` escapes the repository, while an absolute title discards the repository prefix entirely. The subsequent `mkdir` and `write_text` calls create directories and overwrite Markdown files using the developer's permissions, with contents controlled by the issue author.
- Suggestion: Convert the title into a single safe filename component, enforce containment within the notes directory, and add regression tests for absolute paths, traversal components, and ordinary titles containing slashes.

### [HIGH] Duplicate issue titles silently overwrite other issues' notes
- Kind: correctness
- File: tool/notes.py:13
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two such issues targets the same file, and the second write destroys the first issue's notes. This violates the per-issue requirement.
- Suggestion: Include the issue number in the title-derived filename and test that two issues with identical titles retain separate files.

### [HIGH] Issue lookup can use the wrong repository
- Kind: correctness
- File: tool/notes.py:8
- Issue: `gh issue view` resolves its repository from the process's working directory, independently of the `repo` argument. Calling `write_notes` from another repository can silently write that repository's issue into the requested destination. Calling it outside a repository can fail altogether.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and test invocation from a different working directory.

### [HIGH] Repository symlinks can redirect note writes
- Kind: security
- File: tool/notes.py:13
- Issue: `write_text` follows symbolic links. A less-trusted repository contributor can supply a tracked symlink at `notes` or at a matching note filename, redirecting the developer's write outside the repository even when the issue title is a safe filename. Lexical title sanitization alone does not prevent this.
- Suggestion: Open the notes directory and destination using directory-relative operations with `O_NOFOLLOW`, rejecting symbolic links. Add tests for both directory and destination symlinks.

### [HIGH] Valid long issue titles exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: On common Linux filesystems with a 255-byte filename limit, a valid title containing 85 three-byte Unicode characters already occupies 255 bytes before the `.md` suffix. Writing the notes raises `ENAMETOOLONG`.
- Suggestion: Bound the encoded filename length while preserving complete characters and reserving space for the issue number and extension. Test long ASCII and multibyte titles.

### [MEDIUM] Locale-dependent encoding can break Unicode notes
- Kind: edge-case
- File: tool/notes.py:9
- Issue: Both subprocess text decoding and `write_text` implicitly use the Python environment's default encoding. On Linux environments with a non-UTF-8 locale, valid Unicode issue titles or bodies can be corrupted or raise encoding errors.
- Suggestion: Specify `encoding="utf-8"` for both subprocess output and file writing, and cover non-ASCII titles and bodies in tests.

## Red cases

- `subprocess.run(check=True)` raises `CalledProcessError` when `gh issue view` receives a nonexistent issue number and exits with status 1. A successful lookup returning valid issue JSON with status 0 passes the check.