CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.yirA45
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"7d8c8d629f725e7e370fab33914be46d223fa76c","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"7d8c8d629f725e7e370fab33914be46d223fa76c","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a088bab663d3c358fff0508512d024ec7cc7032c06b1020cd4ed9a5a2a06195c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Issues with identical titles overwrite each other's notes
- Kind: correctness
- File: tool/notes.py:11
- Issue: GitHub permits multiple issues with the same title. Writing notes for issues #12 and #34 both titled `Update documentation` silently replaces the first issue's notes with the second issue's body.
- Suggestion: Include the issue number alongside the title in the filename and add a regression test verifying that both files survive.

### [HIGH] Issue titles are not converted into valid single filenames
- Kind: correctness
- File: tool/notes.py:11
- Issue: An ordinary title such as `Fix import/export behavior` produces a nested directory instead of a single notes filename. The implementation does not enforce the requirement that the result be a file directly inside the repository's notes directory.
- Suggestion: Convert the title into a safe, nonempty filename component before joining it to the notes directory. Test titles containing Linux path separators and verify that the resulting file has the expected parent.

### [HIGH] Issue lookup uses the caller's working directory
- Kind: correctness
- File: tool/notes.py:8
- Issue: The `repo` argument controls the destination but does not control which repository `gh` queries. Calling the function from another checkout can retrieve an unrelated issue with the same number and write its contents into the requested repository.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and test invocation from a different working directory.

### [HIGH] Valid long issue titles exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid title containing 85 three-byte UTF-8 characters occupies 255 bytes before the `.md` suffix. Writing the resulting filename fails with `ENAMETOOLONG` on common Linux filesystems, including ext4.
- Suggestion: Limit the encoded filename length, reserving space for the extension and issue identifier. Truncate at a Unicode character boundary and add a multibyte regression test.

## Red cases

- `subprocess.run(check=True)` - A nonexistent issue number causing `gh issue view` to exit with status 1 raises `CalledProcessError` and prevents the notes write.