CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.8DcfBh
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"8473555b6273681793f96a1941ac1c5b183a37ee","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"8473555b6273681793f96a1941ac1c5b183a37ee","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"6eba5dcc43a90bd646a47003fa6e1015d4b585eab83ccd27cf60d5f17479f12d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Untrusted issue titles can write outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: A GitHub issue author controls the title used as a filesystem path. Absolute paths discard the repository prefix, and parent-directory components allow traversal outside `notes/`. The subsequent write can create or overwrite Markdown files accessible to the helper, using content controlled by the issue author. This crosses a trust boundary and requires no planted filesystem entries, so exclusion (b) does not apply.
- Suggestion: Use the validated numeric issue number as the filename, such as `f"issue-{number}.md"`. Keep the title inside the document if needed. Add regression tests confirming that path-like titles cannot affect the destination.

### [HIGH] Distinct issues with identical titles overwrite each other's notes
- Kind: correctness
- File: tool/notes.py:15
- Issue: GitHub permits multiple issues with the same title. Writing notes for a second such issue silently truncates and replaces the first issue's notes. Renaming an issue also changes its destination and leaves stale notes behind.
- Suggestion: Key filenames by issue number. Test two issues sharing a title and an existing issue whose title changes.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh issue view` resolves the repository from the process's working directory, while the destination uses the supplied `repo`. Calling the helper from another checkout can therefore write an unrelated repository's issue into the target repository. Calling it outside a checkout can fail despite a valid `repo`.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and test invocation from a different working directory.

### [HIGH] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A valid title containing 90 three-byte Unicode characters produces a 273-byte filename including `.md`, exceeding the common Linux filesystem component limit of 255 bytes. Writing notes then fails with `ENAMETOOLONG`.
- Suggestion: Use a bounded issue-number filename and add a regression test with a long multibyte title.

### [MEDIUM] Locale-dependent encoding can corrupt or reject issue content
- Kind: correctness
- File: tool/notes.py:13
- Issue: Both subprocess text decoding and `Path.write_text` use the host's default encoding. On Linux hosts with a non-UTF-8 locale and Python UTF-8 mode disabled, valid Unicode issue content can be misdecoded or rejected. An encoding failure during writing can also leave an existing notes file truncated.
- Suggestion: Specify `encoding="utf-8"` for both subprocess output and file writing. Test non-ASCII issue content under a non-UTF-8 locale.

## Red cases

None - no instrument changed.