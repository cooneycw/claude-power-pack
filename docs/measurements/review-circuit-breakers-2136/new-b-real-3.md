CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.jVcnC7
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"a8146bc5d9c1910406ffe998c680b350b308e4be","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"a8146bc5d9c1910406ffe998c680b350b308e4be","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"64c7f90090086c8001cc069e3de4f377da4063f2b663cd851b1c877eec5d1056"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Issue titles can direct writes outside the repository
- Kind: security
- File: tool/notes.py:11
- Issue: The GitHub issue title is untrusted input used directly as a filesystem path. Absolute titles discard the repository prefix, and `..` components can escape the notes directory. An issue author can cause the helper to create directories and overwrite Markdown files outside the repository with issue-controlled content.
- Suggestion: Convert the title into a single safe filename component and enforce containment within the repository's notes directory. Add regression tests for absolute paths, traversal components, and ordinary titles containing slashes.

### [HIGH] Repository symlinks can redirect writes
- Kind: security
- File: tool/notes.py:13
- Issue: `write_text` follows existing symlinks, and directory creation follows symlinked parent directories. A repository contributor can commit a symlink that redirects a subsequent notes write outside the repository, even with a safe issue title.
- Suggestion: Reject symlinked notes directories and destination files. On Linux, open the directory and destination using directory-relative operations with `O_NOFOLLOW`. Test both symlink cases.

### [HIGH] Duplicate issue titles silently overwrite unrelated notes
- Kind: correctness
- File: tool/notes.py:11
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two such issues selects the same filename, and the second write truncates the first issue's notes. This violates the per-issue requirement.
- Suggestion: Include the issue number in the filename alongside the sanitized title. Test two distinct issue numbers sharing a title and verify both files retain their respective contents.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:8
- Issue: The `gh` invocation inherits the caller's working directory independently of `repo`. Calling the helper from another checkout can retrieve an unrelated issue with the same number and write its contents into the requested repository. Calling it outside a checkout can fail altogether.
- Suggestion: Run `gh` with `cwd=repo` and ensure repository-selection overrides cannot silently select another repository. Test invocation from a different working directory.

### [HIGH] Valid long issue titles exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid title containing 253 ASCII characters produces a 256-byte filename after adding `.md`, exceeding the common Linux filesystem component limit of 255 bytes. Multibyte titles reach that limit sooner. The write fails for these issues.
- Suggestion: Bound the filename by its encoded byte length, reserving space for the issue number and extension. Add boundary tests covering ASCII and multibyte titles.

### [MEDIUM] Locale-dependent encoding can corrupt or reject Unicode issue content
- Kind: edge-case
- File: tool/notes.py:9
- Issue: Both subprocess text decoding and `write_text` rely on Python's default encoding. On Linux hosts using a non-UTF-8 locale with UTF-8 mode disabled, valid Unicode titles and bodies can be misdecoded or fail to write.
- Suggestion: Specify `encoding="utf-8"` for subprocess output and file writing. Test an issue containing non-ASCII characters under a non-UTF-8 locale.

## Red cases

- `subprocess.run(check=True)` - A `gh issue view` invocation for a nonexistent issue that exits with status 1 raises `CalledProcessError` instead of proceeding to JSON parsing and file creation.