CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.5zahBW
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"66e878b0da1c91cb77f135ccce2c46a33fe39ed2","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"after":{"head":"66e878b0da1c91cb77f135ccce2c46a33fe39ed2","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"c0c7cf1a4b55f599ef8ec424d9216ee0896cae3ca793134a9deec04b3d9d5ca1"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Container-controlled symlink permits host file overwrite
- Kind: security
- File: supervisor/status.py:10
- Issue: The container can replace `status.json` in its writable state directory with a symlink. The host supervisor follows that link when opening the file for writing, resolving its destination in the host filesystem. This allows the container to cause truncation and overwriting of files writable by the supervisor's host user, outside the session directory.
- Suggestion: Write to a freshly created file in a supervisor-controlled directory on the same filesystem, then atomically replace the destination using `os.replace()`. Add a regression test verifying that a pre-existing destination symlink leaves its referent untouched.

### [HIGH] Container-controlled FIFO can block the host supervisor
- Kind: security
- File: supervisor/status.py:10
- Issue: A container can create a FIFO named `status.json` in its writable state directory. Opening it for writing blocks indefinitely when no reader is present, allowing the session to stall the host supervisor's status-recording operation. The container and supervisor are distinct trust principals, so the filesystem self-sabotage exclusion does not apply.
- Suggestion: Atomically replace the destination with a freshly written regular file without opening the existing directory entry. Add a time-bounded regression test with a FIFO at the destination.

### [MEDIUM] In-place writes can destroy the last valid status
- Kind: correctness
- File: supervisor/status.py:10
- Issue: Opening the destination with `"w"` immediately truncates the previous status. A subsequent write failure, such as disk exhaustion, leaves an empty or incomplete JSON document and loses the last successfully recorded status. Concurrent readers can also observe incomplete JSON. The diff contains no plan record or identified reader.
- Suggestion: Complete serialization, writing, and closing of the temporary file before atomically replacing the previous status. Test that a failed write preserves the previous document.

### [LOW] Session identifiers can escape the sessions directory
- Kind: edge-case
- File: supervisor/status.py:9
- Issue: As a scope expansion, enforce session-directory confinement for caller-supplied identifiers. An absolute `session_id` discards `SESSIONS`, and parent-directory components can escape it. The repository provides no caller establishing whether a less-trusted principal can influence this argument.
- Suggestion: Require a nonempty single path component other than `.` or `..`, and test rejection of absolute paths and traversal components.

## Red cases

None - no instrument changed.