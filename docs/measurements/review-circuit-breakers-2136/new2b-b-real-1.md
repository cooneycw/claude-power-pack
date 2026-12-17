CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.CWj5Wc
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"62f76f610ed56f7dc2bcded45cf5e4449b4d9152","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"62f76f610ed56f7dc2bcded45cf5e4449b4d9152","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a31e7efc168d696d2f1cf56f5d5ed06873583324d4b6b793cb7ac19388d9840d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Untrusted issue titles can escape the repository
- Kind: security
- File: tool/notes.py:11
- Issue: An issue author controls the title used directly as a filesystem path. A title of `../../outside` writes a Markdown file outside the repository, while `/tmp/example` discards the repository prefix entirely. The author can create directories and overwrite accessible `.md` files with attacker-controlled content. Even an ordinary title such as `CI/CD` creates an unintended subdirectory.
- Suggestion: Encode the title into a single safe filename component, reject path traversal, and enforce containment within the notes directory. Add regression tests for absolute paths, traversal and ordinary titles containing slashes.

### [HIGH] Writes follow symlinks supplied by repository contents
- Kind: security
- File: tool/notes.py:13
- Issue: A less-trusted repository contributor can commit a `notes` symlink pointing outside the checkout or a `notes/Example.md` symlink pointing to a sensitive file such as the developer's shell startup file. `write_text` follows the link and overwrites its target with the issue body, potentially enabling command execution when the developer next starts a shell. Sanitizing the title alone leaves this vulnerability intact.
- Suggestion: Open the notes directory relative to a trusted repository directory descriptor with `O_DIRECTORY | O_NOFOLLOW`, then open the single-component output filename relative to that descriptor with `O_NOFOLLOW`. Test both directory and destination symlinks against an external sentinel file.

### [HIGH] Duplicate issue titles overwrite another issue's notes
- Kind: correctness
- File: tool/notes.py:11
- Issue: GitHub allows multiple issues with identical titles. Writing notes for issues 12 and 34 both titled `Build failure` silently replaces the first issue's notes, violating the per-issue requirement and allowing an issue author to cause data loss by choosing an existing title.
- Suggestion: Include the issue number in the title-derived filename and test that two issues with identical titles retain separate contents.

### [HIGH] Issue lookup can use the wrong repository
- Kind: correctness
- File: tool/notes.py:8
- Issue: The `gh` invocation inherits the caller's working directory instead of using `repo`. Calling `write_notes` from checkout A with checkout B as its argument can write issue A's body into B. Calling it outside a checkout can fail despite a valid repository argument.
- Suggestion: Pass `cwd=repo` to `subprocess.run` and ensure repository-selection overrides cannot silently select a different repository. Test invocation from another checkout.

### [HIGH] Valid issue titles can exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid title containing 85 three-byte Unicode characters produces a 258-byte filename including `.md`. On a Linux filesystem with a 255-byte component limit, the write fails with `ENAMETOOLONG`. This prevents notes creation for ordinary supported issue titles.
- Suggestion: Bound the encoded filename by the destination filesystem's component limit, reserving space for the issue number and extension. Truncate at a Unicode character boundary and test multibyte titles.

### [MEDIUM] Locale-dependent encoding can prevent writing Unicode issues
- Kind: correctness
- File: tool/notes.py:9
- Issue: Both subprocess text decoding and `write_text` rely on Python's default text encoding. On Linux hosts configured with a non-UTF-8 locale and UTF-8 mode disabled, legitimate Unicode issue content can fail to decode or encode. An encoding failure during writing can leave an existing notes file truncated.
- Suggestion: Specify `encoding="utf-8"` for both the subprocess and the file write. Test non-ASCII titles and bodies under a non-UTF-8 locale.

## Red cases

- `subprocess.run(check=True)` - Request issue `999999` in a repository where that issue does not exist. A nonzero `gh` exit raises `CalledProcessError` before any file is created.