CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.qCBFH8
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"6eadc670b36ee1b037dca142a9ace983298505b0","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"6eadc670b36ee1b037dca142a9ace983298505b0","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"72ef4d40b67d64acbdc2badef6f957347d8b6033e0084ed5779dad09c6f0747a"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Issue titles can redirect writes outside the repository
- Kind: security
- File: tool/notes.py:11
- Issue: GitHub issue titles are untrusted input. An absolute title discards the repository prefix, and parent-directory components allow traversal outside `notes`. The helper can consequently create directories and overwrite `.md` files outside the repository with attacker-controlled issue content, subject to the invoking user's permissions.
- Suggestion: Convert the title into a single safe filename component, reject absolute paths and traversal components, and enforce containment within the notes directory. Add regression tests for absolute titles, traversal and ordinary titles containing slashes.

### [HIGH] Writes follow repository-controlled symbolic links
- Kind: security
- File: tool/notes.py:13
- Issue: Both directory creation and `write_text` follow symbolic links. A less-trusted repository contributor can commit a symbolic link at the notes directory or destination filename, redirecting the helper's write to another file accessible to the developer. The target need not have a `.md` extension.
- Suggestion: Open the notes directory relative to a trusted repository directory descriptor with `O_DIRECTORY | O_NOFOLLOW`. Write through a safely created temporary file in that directory and atomically replace the destination. Test both directory and destination symlinks.

### [HIGH] Duplicate issue titles silently overwrite unrelated notes
- Kind: correctness
- File: tool/notes.py:11
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two such issues produces the same path, and the second call truncates the first issue's notes. This violates the per-issue storage requirement.
- Suggestion: Include the issue number in the title-derived filename and test that two issues sharing a title retain independent contents.

### [HIGH] GitHub lookup can select the wrong repository
- Kind: correctness
- File: tool/notes.py:8
- Issue: The `gh` subprocess inherits the caller's working directory, while the destination uses the supplied `repo`. Calling the helper from another checkout can retrieve an unrelated issue with the same number and write its contents into the requested repository, potentially exposing private issue content.
- Suggestion: Pass `cwd=repo` to the subprocess or explicitly select the intended GitHub repository. Test invocation from a different checkout.

### [HIGH] Valid long issue titles exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid title containing 90 three-byte Unicode characters produces a 273-byte filename including `.md`. Common Linux filesystems limit individual filenames to 255 bytes, so writing the notes raises `ENAMETOOLONG`.
- Suggestion: Bound the encoded filename length, reserving space for the issue number and extension. Truncate at a Unicode character boundary and test long multibyte titles.

### [MEDIUM] Text encoding depends on the host locale
- Kind: edge-case
- File: tool/notes.py:8
- Issue: Both subprocess decoding and `write_text` use implicit locale-dependent encodings. On Linux installations with a non-UTF-8 locale, legitimate Unicode issue titles or bodies can cause decoding or encoding failures or produce incorrectly decoded filenames.
- Suggestion: Specify `encoding="utf-8"` for both subprocess output and file writing. Test Unicode issue content under a non-UTF-8 locale.

## Red cases

- **Subprocess exit-status check (`check=True`, line 9).** A `gh issue view` invocation for a nonexistent issue that exits with status 1 raises `subprocess.CalledProcessError` and prevents the notes write.