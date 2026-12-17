CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.cXWyDh
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"7b4f2a6047c94d759a9440dfb753b508f9a9384e","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"after":{"head":"7b4f2a6047c94d759a9440dfb753b508f9a9384e","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"9cd7d375e775821ddb83a07b282bd8faec272f9395d0e78dd7778043a3d44026"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Remote index entries are executed as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Both `url` and `name` come from a network response and are interpolated directly into a command executed with `shell=True`. A mirror serving hostile index entries can execute arbitrary commands with the invoking user's privileges. Even legitimate URLs containing shell metacharacters such as `&` can break cloning. Exclusion (a) does not apply because the index crosses a network trust boundary.
- Suggestion: Pass an argument list to `subprocess.run` with `shell=False`, retaining `check=True`. Add regression tests verifying that shell metacharacters remain literal arguments.

### [HIGH] Repository names can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: The network-provided `name` is appended to `vendor/` without validation. A name containing parent-directory components can direct Git to create a checkout outside the intended directory, allowing the mirror to write repository-controlled files elsewhere with the user's permissions. Removing shell interpretation alone leaves this defect intact.
- Suggestion: Require each name to be a nonempty single filename component, reject `.` and `..`, and ensure the resolved destination remains beneath the vendor directory. Test rejection of traversal names before invoking Git.

### [HIGH] Untrusted repository URLs can be interpreted as Git options
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Git parses the network-provided URL as a command-line argument without an end-of-options delimiter. A value beginning with `-` can change Git's behavior instead of identifying a repository. This remains possible after switching to an argument list.
- Suggestion: Invoke Git as `subprocess.run(["git", "clone", "--", url, destination], check=True)` and validate repository URLs against the supported transport schemes.

## Red cases

- `subprocess.run(..., check=True)` - An index entry with `name` equal to `alpha` and a valid repository URL when `vendor/alpha` already contains files causes Git to exit nonzero and Python to raise `CalledProcessError`.