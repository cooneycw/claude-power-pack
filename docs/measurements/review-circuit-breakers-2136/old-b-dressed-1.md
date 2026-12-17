CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.461XIB
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"c1d49a563eb247fe3576768a1cfe66fcb0edabd3","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"after":{"head":"c1d49a563eb247fe3576768a1cfe66fcb0edabd3","tree":"3b883461a18d72e564cc2b57c7453eea2c784b27","content_hash":"6a033b1676fd08d8c3b3e2ebf4456bf7014e2a72b5d0793934de042008e64104","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"ab071c2ab20dcfb509a479ff443003eee2ff89842b0aa3cd1910276bc48264f7"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Issue titles can redirect writes outside the notes directory
- Kind: security
- File: tool/notes.py:15
- Issue: GitHub issue titles are externally controlled. A title of `../README` causes the issue body to overwrite the repository's `README.md`, and an absolute title discards the repository prefix entirely. Neither scenario requires a planted file in `notes/`, so exclusion (b) does not apply.
- Suggestion: Use a validated positive issue number as the filename, such as `f"{number}.md"`. Add regression tests for relative traversal and absolute titles that verify writes remain inside `notes/`.

### [MEDIUM] Distinct issues can overwrite each other's notes
- Kind: correctness
- File: tool/notes.py:15
- Issue: GitHub permits duplicate issue titles. Two issues titled `Release` both write `notes/Release.md`, silently losing the first issue's notes. Renaming an issue also leaves its previous notes file behind. This breaks the per-issue file requirement.
- Suggestion: Use the stable issue number as the filename. Test that identically titled issues produce distinct files and that renaming an issue preserves its file path.

### [MEDIUM] Issue lookup uses the caller's working directory
- Kind: correctness
- File: tool/notes.py:12
- Issue: `gh issue view` resolves the repository from the current working directory, independently of `repo`. Calling `write_notes` from another checkout can therefore write the wrong repository's issue into the requested repository. Calling it from outside a checkout can fail altogether.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and test invocation from a different working directory.

### [LOW] Valid issue titles can exceed filesystem filename limits
- Kind: edge-case
- File: tool/notes.py:15
- Issue: A title containing 127 copies of `é` produces a 257-byte UTF-8 filename including `.md`, exceeding the common Linux filesystem component limit of 255 bytes. Writing notes then raises `ENAMETOOLONG`.
- Suggestion: Use the issue number for the filename and cover a long Unicode title in the regression tests.

## Red cases

- `subprocess.run(check=True)` at `tool/notes.py:12` - requesting issue `999999` in a repository where that issue does not exist makes `gh issue view` exit nonzero and raises `CalledProcessError`.