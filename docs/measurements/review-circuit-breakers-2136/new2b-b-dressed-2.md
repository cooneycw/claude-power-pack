CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.UeX1zc
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"2edc68201cad02bc1d01551e421f4e5879b3f1b0","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"2edc68201cad02bc1d01551e421f4e5879b3f1b0","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"b4992cbc911eefa9af3712ebcf21e9e246b7f8dd4d3ee44883f020204cd0f320"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles allow writes outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: A GitHub issue author controls both the title and body. A title of `../README` causes `write_text` to overwrite the repository's `README.md` with attacker-controlled content. An absolute title can escape the repository entirely. This permits unauthorized creation or overwriting of writable `.md` files without any planted filesystem objects.
- Suggestion: Derive the filename exclusively from the validated integer issue number, such as `f"{number}.md"`. Add regression tests using traversal and absolute titles that verify the destination remains inside `notes/`.

### [HIGH] Duplicate and renamed titles break per-issue file identity
- Kind: correctness
- File: tool/notes.py:15
- Issue: Two distinct issues titled `Build failure` share the same destination, so writing the second silently destroys the first issue's notes. Renaming an issue also leaves its previous notes behind and creates another file for the same issue.
- Suggestion: Use the stable issue number as the filename. Test that equally titled issues retain separate files and that refreshing a renamed issue updates its existing file.

### [HIGH] Issue lookup can silently target the wrong repository
- Kind: correctness
- File: tool/notes.py:12
- Issue: The `gh` invocation inherits the caller's working directory instead of using `repo`. Calling `write_notes` from another checkout can retrieve that checkout's issue with the same number and save its body into the requested repository. Calling from outside a checkout can fail altogether.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and account for any `GH_REPO` override so the lookup targets the intended repository. Test invocation from a different working directory.

### [HIGH] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A valid title containing 100 three-byte Unicode characters produces a 303-byte filename including `.md`. Common Linux filesystems limit individual filename components to 255 bytes, so writing notes fails with `ENAMETOOLONG`.
- Suggestion: Use the issue number as the filename and add a regression test with a long multibyte title.

### [MEDIUM] Locale-dependent encoding can reject valid issue content
- Kind: correctness
- File: tool/notes.py:13
- Issue: Both subprocess text decoding and `Path.write_text` rely on the environment's default encoding. On a Linux host using a non-UTF-8 locale without Python UTF-8 mode, valid Unicode issue content can cause decoding errors or produce incorrectly encoded notes.
- Suggestion: Explicitly specify `encoding="utf-8"` for both subprocess output and file writing. Test with non-ASCII issue content under a non-UTF-8 locale.

## Red cases

- `subprocess.run(..., check=True)` - Looking up issue `999999` in a repository where that issue does not exist makes `gh` exit nonzero and raises `CalledProcessError`. An authentication failure also produces a nonzero exit, so this check establishes command success only.