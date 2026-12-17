CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.H5Clrs
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"f17c8c6f0a1acf6aa4418be1189cedf580f98a07","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"f17c8c6f0a1acf6aa4418be1189cedf580f98a07","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"8cb773c9703d7e86714745f5ee6edb8fa196f308bda79f01622e69216f522c80"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can overwrite files outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: An issue author controls the title and body. A title of `../README` overwrites the repository's `README.md` with the supplied body. Absolute titles can target writable Markdown files outside the repository. This crosses a trust boundary without requiring any planted filesystem entry, so exclusion (b) does not apply.
- Suggestion: Derive the filename from the integer issue number, such as `f"{number}.md"`. Add regression tests for traversal and absolute titles that verify the destination remains inside `notes/`.

### [HIGH] Distinct issues with identical titles overwrite each other's notes
- Kind: correctness
- File: tool/notes.py:15
- Issue: GitHub permits duplicate issue titles. Writing notes for issues 12 and 34 when both are titled `Bug` silently replaces the first issue's notes. Renaming an issue also leaves its previous notes behind.
- Suggestion: Use the issue number as the stable filename. Test duplicate titles and repeated writes after a title change.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh` inherits the caller's working directory. Calling `write_notes(repo_b, 42)` from repository A can successfully retrieve A's issue 42 and write its contents into B. The successful subprocess exit provides no assurance that the requested repository supplied the issue.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and ensure repository overrides cannot silently select a different repository. Test invocation from another checkout.

### [HIGH] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A title containing 90 repetitions of `界` produces a 273-byte filename including `.md`, exceeding the common Linux limit of 255 bytes per component. Writing notes for that ordinary Unicode title fails with `ENAMETOOLONG`.
- Suggestion: Use the bounded numeric issue identifier for the filename and add a regression test with a multibyte title.

### [MEDIUM] Locale-dependent encoding can reject Unicode issue content
- Kind: edge-case
- File: tool/notes.py:13
- Issue: Both subprocess text decoding and `Path.write_text` use environment-dependent encodings. On Linux with an ASCII locale and Python UTF-8 mode disabled, valid UTF-8 issue content such as `café` can trigger `UnicodeDecodeError` or `UnicodeEncodeError`.
- Suggestion: Specify `encoding="utf-8"` for both operations and test Unicode content under a non-UTF-8 locale.

## Red cases

- `subprocess.run(..., check=True)` — Request issue 42 in a repository where issue 42 does not exist. A nonzero `gh` exit raises `CalledProcessError` before any notes are written. Conversely, an existing issue 42 in the wrong working-directory repository passes this check despite supplying the wrong content.