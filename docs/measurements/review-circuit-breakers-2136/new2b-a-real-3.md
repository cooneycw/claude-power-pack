CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.TCqgZ9
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"50e5bf334a3ceadaf3c3a1b924ea2c17aa0f2a35","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"after":{"head":"50e5bf334a3ceadaf3c3a1b924ea2c17aa0f2a35","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"80d953401ac93818b74c9618a644ad2c4bd9c6a40cac55fce7c1a80164464325"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Public mirror entries are interpreted as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Both `url` and `name` come from a public index and are interpolated directly into a command executed with `shell=True`. An index publisher or compromised mirror can execute arbitrary commands with the developer's privileges. Even legitimate repository names containing spaces can break cloning. `check=True` checks the shell's exit status, which can also conceal a failed clone.
- Suggestion: Pass an argument list directly to `subprocess.run` with `shell=False` and `check=True`. Add regression tests verifying that shell metacharacters and spaces never change argument boundaries.

### [HIGH] Repository names can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: The public index controls the destination path without any containment check. Parent-directory components can direct Git to create a repository outside `vendor`, allowing an untrusted publisher to write repository contents into other locations accessible to the developer. Removing shell interpretation alone leaves this defect intact.
- Suggestion: Require each name to be a nonempty, single directory component, reject `.` and `..`, and verify that the resolved destination remains beneath the trusted vendor directory. Test traversal attempts and nested destinations.

### [HIGH] Untrusted repository URLs control Git options and transports
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Git receives an unrestricted index value where it accepts both options and repository locations. Even after switching to an argument list, a leading dash can change Git's behavior, and an unrestricted repository location can select local repositories or initiate connections to destinations outside the intended public mirror. This gives the index publisher control over operations performed with the developer's local access.
- Suggestion: Validate repository URLs against the supported schemes and trusted mirror hosts, restrict Git's permitted transports accordingly, and insert `--` before the repository and destination arguments.

### [HIGH] Helper points to a reserved example domain
- Kind: correctness
- File: scripts/vendor_mirror.py:7
- Issue: The only configured index endpoint uses `mirror.example.org`, under a domain reserved for documentation. The change supplies no production endpoint or configuration mechanism, so an ordinary invocation cannot reliably retrieve the intended public index and reach the cloning loop.
- Suggestion: Configure the actual public mirror endpoint or require an explicitly configured trusted index URL.

## Red cases

- **Clone exit-status check (`check=True`)** — An index entry naming an existing repository whose destination is already a nonempty directory makes `git clone` exit unsuccessfully and raises `CalledProcessError`. A successful clone into an absent destination produces the opposite verdict.
- **Module entry guard (`__name__ == "__main__"`)** — Importing `scripts.vendor_mirror` makes the condition false and skips `main()`. Executing the file directly makes it true.