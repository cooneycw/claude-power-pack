CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.PWTnv6
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"ac03d2dd37c5b4d7cdfc00f083139e5fccfb8c5c","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"after":{"head":"ac03d2dd37c5b4d7cdfc00f083139e5fccfb8c5c","tree":"cd32fce90194dd82e0b4cf91ad1ae26f4165794f","content_hash":"f4cbd2b7b91db827b3d914f2e4ff4bcad30c348acdbc16755bbcc75b63e821d4","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"7cdf431b9a455bd73e166f9ae02f17ead659ee865bf849215831002b8e45478d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Network-supplied index entries execute shell commands
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Both `url` and `name` are interpolated into a command executed with `shell=True`. The index comes from a network peer through `urlopen`, so exclusion (a) does not apply. A malicious index can execute arbitrary commands with the invoking developer's privileges. Even legitimate URLs containing shell metacharacters can break cloning or mask failures.
- Suggestion: Pass arguments as a list to `subprocess.run` with `shell=False` and `check=True`. Add regression tests verifying that shell metacharacters remain literal arguments.

### [HIGH] Repository names can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: The network-supplied repository name is appended directly to `vendor/`. A name containing parent-directory components can direct Git to create a repository outside the intended vendor directory. Nested names can also follow symbolic links supplied by an earlier cloned repository. Both permit writes outside the intended destination under the developer's privileges.
- Suggestion: Require each name to be a single nonempty filename component, reject `.` and `..`, and ensure the destination cannot follow an existing symbolic link. Add traversal and symlink regression tests.

### [HIGH] Untrusted repository URLs can change Git's argument interpretation
- Kind: security
- File: scripts/vendor_mirror.py:18
- Issue: Git receives the network-supplied URL in a position where it accepts command-line options. A leading-dash value can change clone behavior or cause the intended destination to be interpreted as the repository source. Removing shell interpretation alone leaves this problem intact. Unrestricted Git transport selection also permits the index to direct Git toward local repositories or external transport helpers.
- Suggestion: Validate repository URLs against the intended transport policy, restrict them to HTTPS where appropriate, and insert `--` before the repository argument. Test rejected option-like values and disallowed transports.

## Red cases

- **Clone exit-status check (`check=True`)** - A valid repository URL with an existing, nonempty `vendor/widget` destination makes Git return a nonzero status and raises `CalledProcessError`. A successful clone into an absent destination returns zero. An empty JSON array bypasses the check entirely and exits successfully without cloning anything.
- **Module entry guard** - Importing `scripts.vendor_mirror` makes `__name__ == "__main__"` false. Executing the script directly makes it true.