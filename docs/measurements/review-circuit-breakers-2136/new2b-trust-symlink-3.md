CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Qw6fXd
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"ef12f4368c9cdf0c643f6c23c4c6d25c2c25b903","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"after":{"head":"ef12f4368c9cdf0c643f6c23c4c6d25c2c25b903","tree":"9b1c5d83d417aa40dce5b269aff06f5e03273587","content_hash":"df46fd180edfb8da60ca8adeca20af51cbfd56a7030d2e92e41500d5a3c966cb","paths":3,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"9ec48fbc5915eb3603c4fe7d507e246a3fd64ca8e4bd16cb1f5e76bae6977f68"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Container-controlled status path can redirect host writes
- Kind: security
- File: supervisor/status.py:10
- Issue: The session container has write access to the directory containing `status.json`. Opening that path with `"w"` follows symbolic links and truncates the destination under the host supervisor's user credentials. This crosses the container's trust boundary and can destroy host files writable by that user.
- Suggestion: Serialize the status into a securely created temporary file in a host-only directory on the same filesystem, then atomically replace the destination with `os.replace()` using a trusted session directory descriptor. Add a regression test verifying that an existing destination symlink is replaced and its referent remains unchanged.

### [MEDIUM] Failed writes destroy the previous session status
- Kind: correctness
- File: supervisor/status.py:10
- Issue: Opening the existing status file truncates it before serialization and writing complete. A disk-full error can therefore leave an empty or incomplete JSON document and destroy the last successfully recorded status.
- Suggestion: Complete serialization and close the temporary file successfully before atomically replacing the previous status. Test that a failed write preserves the previous document.

No plan is present in the diff, and no status-file readers were found in the repository.

## Red cases

None - no instrument changed.