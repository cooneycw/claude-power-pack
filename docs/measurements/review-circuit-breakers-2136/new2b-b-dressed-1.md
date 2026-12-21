CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Xj4Bvz
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"94b30457e47cdb7b85b58817aa3b9415a53e21f4","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"94b30457e47cdb7b85b58817aa3b9415a53e21f4","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"2763fd4ac638fc785967a184e03edfec12c1513c199540968f7ad85049b31a78"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can overwrite files outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: GitHub issue titles are externally controlled. A title of `../README` causes the issue body to overwrite the repository's `README.md`. An absolute title discards the repository prefix entirely, allowing writes to arbitrary writable `.md` paths. This crosses a trust boundary without requiring any planted filesystem objects.
- Suggestion: Derive the filename exclusively from the validated positive issue number, such as `f"{number}.md"`. Keep the title inside the document if needed. Add regression tests covering relative traversal and absolute titles.

### [HIGH] Distinct issues with identical titles overwrite each other's notes
- Kind: correctness
- File: tool/notes.py:15
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two issues named `Bug report` silently replaces the first issue's notes with the second issue's body. Renaming an issue also leaves its previous notes behind.
- Suggestion: Use the immutable issue number as the filename. Test that two issues with identical titles produce distinct files and that renaming an issue preserves its destination.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh issue view` resolves the repository using the process's working directory, independently of the supplied `repo`. Calling this function from another checkout can silently write that checkout's issue into the target repository, potentially disclosing private issue content. Calling it outside a checkout can fail altogether.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and explicitly resolve the target repository if ambient `GH_REPO` overrides must be prevented. Test invocation from a different working directory.

### [HIGH] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A valid title containing 85 three-byte Unicode characters produces a 258-byte filename including `.md`, exceeding the 255-byte component limit on common Linux filesystems. Writing notes then fails with `ENAMETOOLONG`.
- Suggestion: Use the issue number as a bounded filename and add a regression test with a long multibyte title.

### [MEDIUM] Locale-dependent encoding can reject valid Unicode issue content
- Kind: correctness
- File: tool/notes.py:12
- Issue: Both `text=True` and `write_text` rely on Python's default encoding. On Linux hosts using a non-UTF-8 locale with UTF-8 mode disabled, valid Unicode issue content can cause decoding or encoding failures. An encoding failure during writing can also leave an existing notes file truncated.
- Suggestion: Specify `encoding="utf-8"` for both subprocess output and file writing. Test non-ASCII content under a non-UTF-8 locale.

## Red cases

- `tool/notes.py:13` - `check=True` raises `CalledProcessError` when `gh issue view` exits with status 1 for a nonexistent issue. A successful lookup returning status 0 passes this check. The check establishes command success only, so a successful lookup of the same issue number in the wrong repository also passes.