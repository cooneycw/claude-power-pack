CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.q6FtY1
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"9c920e7c23567242c9360660a291174a305c0c9a","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"9c920e7c23567242c9360660a291174a305c0c9a","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"9de40d70f5045cdb36148dce859b4881e04d23e85d6251f4eb32f613a0fd9d41"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can redirect writes outside the repository
- Kind: security
- File: tool/notes.py:15
- Issue: GitHub issue authors control the title. A title of `../draft` writes to `repo/draft.md`, and `/tmp/draft` writes to `/tmp/draft.md`. The issue author also controls the file contents through the body. This permits creation or truncation of Markdown files outside the intended directory with the helper's privileges. No planted filesystem object is required, so exclusion (b) does not apply.
- Suggestion: Use the validated numeric issue number as the filename, such as `f"{number}.md"`. Keep the title inside the document if desired. Add regression tests for absolute and parent-relative titles.

### [HIGH] Identical issue titles silently overwrite another issue's notes
- Kind: correctness
- File: tool/notes.py:15
- Issue: Two distinct issues titled `Build failure` share the same destination. Writing the second issue destroys the first issue's notes. Renaming an issue also leaves its previous notes behind. Both scenarios violate the per-issue storage requirement.
- Suggestion: Key filenames by issue number and test that distinct issues with identical titles remain separate and that renaming an issue preserves its destination.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh` resolves the repository from the caller's working directory and configuration, while the destination uses `repo`. Calling this helper from repository A with repository B as the argument can silently write A's issue contents into B. Calling it outside a checkout can fail despite supplying a valid repository.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and ensure repository overrides such as `GH_REPO` cannot redirect the intended lookup. Test invocation from a different checkout.

### [MEDIUM] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:17
- Issue: A valid title containing 90 three-byte Unicode characters produces a 273-byte filename including `.md`. Common Linux filesystems limit individual filenames to 255 bytes, causing the write to fail.
- Suggestion: Use the issue number as the bounded filename and include a multibyte-title regression test.

### [MEDIUM] Locale-dependent encoding can break Unicode issue handling
- Kind: edge-case
- File: tool/notes.py:13
- Issue: Both subprocess text decoding and `Path.write_text` use environment-dependent default encodings. On Linux hosts configured with a non-UTF-8 locale, ordinary Unicode issue content can cause decoding or encoding failures.
- Suggestion: Specify `encoding="utf-8"` for both subprocess output and file writing. Test with a Unicode body under a non-UTF-8 default encoding.

## Red cases

- `subprocess.run(check=True)` - Request issue `999999` in a repository where that issue does not exist. The resulting nonzero `gh` exit status raises `CalledProcessError` before any notes are written.