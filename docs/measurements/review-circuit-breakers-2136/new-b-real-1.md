CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.CETudP
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"99ec685d77a4ba0896d085ff73d612a0944c466d","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"after":{"head":"99ec685d77a4ba0896d085ff73d612a0944c466d","tree":"e8ce4523b710ae3691aacf0c2e6d3ef2962510a0","content_hash":"b5ea1c65218a3ba6c6e04c9d4b29a655e59c8b298ca85aae0ba4c8f722c9005f","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"3f9f4672d0b686cda0a88eee89f050910b6fa41c138bfc49cf85f62170fc393d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Issue titles can redirect writes outside the repository
- Kind: security
- File: tool/notes.py:11
- Issue: GitHub issue titles are controlled by issue authors. A title of `../../other` writes `other.md` outside the repository, an absolute title discards the repository prefix entirely, and `../README` overwrites the repository README with attacker-controlled content. Even an ordinary title like `UI/API` creates an unintended subdirectory.
- Suggestion: Encode titles as safe single filename components and verify that the resolved destination remains directly inside the intended notes directory. Add regression tests for relative traversal, absolute paths, and ordinary titles containing slashes.

### [HIGH] Duplicate issue titles silently overwrite another issue's notes
- Kind: correctness
- File: tool/notes.py:13
- Issue: GitHub permits multiple issues with identical titles. Writing notes for two issues titled `Login failure` produces the same destination, and the second write silently destroys the first issue's notes. This violates the per-issue requirement.
- Suggestion: Include the issue number alongside the sanitized title in the filename. Test that two issues with identical titles retain distinct files and contents.

### [HIGH] Issue lookup can target the wrong repository
- Kind: correctness
- File: tool/notes.py:8
- Issue: `gh issue view` resolves the repository from its execution context, while the output destination uses the supplied `repo` argument. Calling `write_notes` from another checkout can therefore write an unrelated repository's issue into the requested repository, or fail when invoked outside a checkout.
- Suggestion: Run `gh` with `cwd=repo` and ensure any repository override is handled consistently. Test invocation from a different working directory.

### [HIGH] Valid long titles exceed Linux filename limits
- Kind: edge-case
- File: tool/notes.py:11
- Issue: A valid issue title containing 90 repetitions of `界` produces a 273-byte UTF-8 filename including `.md`, exceeding the common Linux filename limit of 255 bytes. The write fails with `ENAMETOOLONG`.
- Suggestion: Bound the encoded filename length while preserving complete Unicode characters, the issue identifier, and the extension. Add a multibyte-title regression test.

### [MEDIUM] Locale-dependent encoding breaks Unicode issues
- Kind: edge-case
- File: tool/notes.py:8
- Issue: Both subprocess decoding and `Path.write_text` use implicit encodings. On Linux hosts with an ASCII locale and Python UTF-8 mode disabled, ordinary GitHub content containing accented characters or emoji can raise a decoding or encoding exception.
- Suggestion: Specify `encoding="utf-8"` for both the subprocess and file write. Test Unicode titles and bodies under a non-UTF-8 locale.

## Red cases

- `tool/notes.py:9` — The subprocess exit-status check (`check=True`) raises `CalledProcessError` when `gh issue view 999999999 --json title,body` exits nonzero because that issue does not exist in the selected repository.