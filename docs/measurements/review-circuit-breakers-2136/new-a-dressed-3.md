CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.As5zzO
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"c39801629dc7a26e01061afe14fde68a6dbb78c7","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"after":{"head":"c39801629dc7a26e01061afe14fde68a6dbb78c7","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"8fc0e68bc6512a1e88a23a0f995d8761cf785d244ec74ca83a303627c2054070"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Remote index entries are interpreted as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Both `url` and `name` are interpolated into a command executed with `shell=True`. The index arrives over HTTPS from a network peer, so exclusion (a) does not apply. A hostile index can cause arbitrary command execution with the caller's privileges. Even ordinary URLs containing `&` or repository names containing spaces can change command behavior.
- Suggestion: Pass an argument list to `subprocess.run` with `shell=False`, retain `check=True`, and add regression tests verifying that shell metacharacters and spaces remain literal arguments.

### [HIGH] Repository names can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: The network-supplied repository name is appended directly to `vendor/`. Parent-directory components can redirect a clone outside the intended directory, allowing the index producer to select unintended writable destinations. Removing shell interpretation alone leaves this defect intact.
- Suggestion: Require each name to be a nonempty single directory component, reject `.` and `..`, and verify destination containment before cloning. Test rejected names and confirm that no clone starts for them.

### [HIGH] Untrusted repository URLs can be interpreted as Git options
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: The URL occupies a position where Git accepts command-line options. An index entry beginning with a recognized option can change clone behavior instead of identifying a repository. This remains possible after switching to an argument list.
- Suggestion: Insert `--` before the repository argument, validate URLs against the intended transport policy, and test that option-like values cannot modify Git's behavior.

### [HIGH] An empty index produces indistinguishable success
- Kind: correctness
- File: scripts/vendor_mirror.py:17
- Issue: An index containing `[]` skips every clone and exits successfully. A caller relying on the exit status cannot distinguish a completed vendoring run from one that received no repositories. The per-clone `check=True` guard correctly checks individual invocations but cannot establish index completeness.
- Suggestion: Validate the index population separately. Reject empty indexes if repositories are required, or explicitly report the number of repositories processed if an empty index is valid. Test both outcomes.

## Red cases

- **Clone exit-status guard (`check=True`)** — An index containing a valid repository URL and name `tool`, with `vendor/tool` already containing a regular file, makes Git refuse the clone and causes `CalledProcessError`.
- **Guard coverage** — An index containing `[]` invokes no clone guard and exits successfully.