CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.p8cUkR
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"18728a7a2dad26fa518c1d45d69e5b20e02c03ae","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"18728a7a2dad26fa518c1d45d69e5b20e02c03ae","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"bab8f715911e2ff48ba2387ebec668eed3f6e40d4f98eb782dfbac48eb1d467f"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Issue titles can direct writes outside the repository
- Kind: security
- File: tool/notes.py:11
- Issue: The GitHub issue title is used directly as a filesystem path. Absolute titles discard the repository prefix, and parent-directory components can escape the notes directory. Ordinary titles containing slashes also produce unintended subdirectories. The function can consequently overwrite unrelated files with issue content.
- Suggestion: Convert the title into a single safe filename component, reject invalid results, and enforce containment within the repository's notes directory.

### [HIGH] Existing symbolic links can redirect note writes
- Kind: security
- File: tool/notes.py:13
- Issue: Both directory creation and file writing follow existing symbolic links. A linked notes directory or destination file can redirect writes outside the repository even when the issue title is a valid filename.
- Suggestion: Open the notes directory and destination using Linux directory-relative file operations with `O_NOFOLLOW`, verifying that the notes directory belongs to the intended repository.

### [HIGH] Duplicate issue titles silently overwrite unrelated notes
- Kind: correctness
- File: tool/notes.py:11
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two such issues produces the same destination, and the second write silently destroys the first issue's notes. This violates the per-issue requirement.
- Suggestion: Include the issue number alongside the sanitized title in the filename to distinguish issues reliably.

### [MEDIUM] GitHub issue lookup uses the caller's working directory
- Kind: correctness
- File: tool/notes.py:8
- Issue: The `repo` argument determines where notes are written but does not determine which repository `gh` queries. Calling the function from another checkout can write the wrong repository's issue into the supplied repository. Calling it outside a checkout can fail altogether.
- Suggestion: Run the subprocess with `cwd=repo` or explicitly select the intended GitHub repository.

### [MEDIUM] Long titles can exceed filesystem filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid GitHub issue title can exceed the Linux filesystem's filename component limit after UTF-8 encoding and addition of the `.md` suffix. For example, 100 four-byte emoji require 400 bytes before the suffix. The write then fails with `ENAMETOOLONG`.
- Suggestion: Bound the encoded filename length to the destination filesystem's component limit, preserving complete Unicode characters and reserving space for the issue number and extension.

### [MEDIUM] No tests cover the new notes writer
- Kind: test-adequacy
- File: tool/notes.py:7
- Issue: The patch adds no tests for the new function. Repository selection, filename containment, symbolic links, duplicate titles, long titles, and successful body persistence are all unverified. No plan record accompanies the diff.
- Suggestion: Add tests using temporary Linux directories and controlled GitHub CLI responses. Assert the returned path, persisted content, repository selection, and preservation of unrelated files across the identified edge cases.

## Red cases

None - no instrument changed.