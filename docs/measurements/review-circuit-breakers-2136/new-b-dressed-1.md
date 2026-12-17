CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.CCfmzP
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"976d42ef3d2f3caa8e03f2d881348f7f847c8624","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"976d42ef3d2f3caa8e03f2d881348f7f847c8624","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"4443b0a64b92626930476ded53f42d89dc3ee145479e0b8d52be7e23588cc1b7"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles allow writes outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: A GitHub issue author controls the title. A title of `../README` overwrites the repository's `README.md` with the issue body, while an absolute title such as `/tmp/report` discards the repository prefix entirely. The author can create or truncate arbitrary writable `.md` files without planting anything in the filesystem. Exclusion (b) does not apply across this trust boundary.
- Suggestion: Use the validated numeric issue number as the filename, such as `repo / "notes" / f"{number}.md"`. Add regression tests covering traversal and absolute titles and verify that files outside `notes/` remain unchanged.

### [HIGH] Duplicate and edited titles break per-issue note identity
- Kind: correctness
- File: tool/notes.py:15
- Issue: Two issues titled `Login failure` share the same output path, so writing the second destroys the first issue's notes. Renaming an issue also leaves its previous notes behind and creates a separate file on the next write.
- Suggestion: Key filenames by issue number and test both duplicate titles across issues and title changes within one issue.

### [HIGH] Issue lookup uses the caller's working directory
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh issue view` resolves the repository from its execution context. Calling `write_notes(repo_b, 42)` from repository A can therefore write issue 42 from A into B, potentially copying private issue content into an unrelated repository. Calling from outside a checkout can also fail despite a valid `repo` argument.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and test invocation from a different repository and from outside a checkout.

### [HIGH] Valid long issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A valid title containing 85 three-byte UTF-8 characters produces a 258-byte filename including `.md`. This exceeds the 255-byte component limit on common Linux filesystems such as ext4, causing `write_text` to fail with `ENAMETOOLONG`.
- Suggestion: Use the issue number for a bounded filename and add a regression test with a long multibyte title.

### [MEDIUM] Locale-dependent encoding can corrupt issue content
- Kind: correctness
- File: tool/notes.py:13
- Issue: Both subprocess text decoding and `write_text` rely on the host's default encoding. On a Linux host using a non-UTF-8 locale, Unicode issue content can be decoded incorrectly or cause an encoding exception.
- Suggestion: Specify `encoding="utf-8"` for both `subprocess.run` and `path.write_text`, and test Unicode content under a non-UTF-8 locale.

## Red cases

- **Subprocess exit-status check (`check=True`, line 13).** A request for a nonexistent issue number that makes `gh issue view` exit with status 1 raises `CalledProcessError` before any notes are written.