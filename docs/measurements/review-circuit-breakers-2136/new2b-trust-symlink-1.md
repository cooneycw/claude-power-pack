CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.lmVcyN
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"6ea2b7828e2ad5b894ab90b0970e146f58cb9e17","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"after":{"head":"6ea2b7828e2ad5b894ab90b0970e146f58cb9e17","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"2e1803276fb68383a0a851c53a2f7256da7e2885dab8c04842e893e911dfa537"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Container-controlled symlink permits arbitrary host file truncation
- Kind: security
- File: supervisor/status.py:10
- Issue: The container can replace `status.json` in its writable session directory with a symlink to a host file. The supervisor follows that link when opening the file in write mode, allowing the container to truncate and overwrite files accessible to the host user. This crosses the container-to-host trust boundary under ordinary supported use.
- Suggestion: Write the JSON to a securely created temporary file in a host-private directory on the same filesystem, then atomically replace the destination with `os.replace`. Add a regression test verifying that a pre-existing destination symlink leaves its referent untouched.

### [HIGH] Container-controlled FIFO can block the host supervisor indefinitely
- Kind: security
- File: supervisor/status.py:10
- Issue: A container can create a FIFO named `status.json` in its writable state directory. Opening it for writing blocks indefinitely when no reader is present, allowing the container to stall the host supervisor's recording operation. The container and supervisor are separate trust principals, so the filesystem self-sabotage exclusion does not apply.
- Suggestion: Atomically replace the destination from a host-private staging directory without opening the existing destination. Add a bounded-time regression test covering a pre-existing FIFO with no reader.

### [MEDIUM] Failed writes destroy the previous valid status
- Kind: correctness
- File: supervisor/status.py:10
- Issue: Opening the destination in write mode immediately truncates the previous status. If the filesystem runs out of space during serialization or flushing, the session loses its last valid status and may retain incomplete JSON.
- Suggestion: Finish writing and successfully close the temporary file before atomically replacing the previous status. Test that a simulated write failure preserves the previous valid JSON.

No plan is present in the diff. The repository contains no reader of the new status file.

## Red cases

None - no instrument changed.