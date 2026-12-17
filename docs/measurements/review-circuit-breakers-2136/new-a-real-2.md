CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.BBpTrb
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"6f7d3ddded2908a2db2d2f166bae98dc80ff8fda","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"after":{"head":"6f7d3ddded2908a2db2d2f166bae98dc80ff8fda","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"8daa6350eb91325065355fc691e633eb6857d99ea5bf83c05a37e76032bb7723"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Public index values are interpreted as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Both `url` and `name` come from a public network response and are interpolated directly into a command executed with `shell=True`. This permits arbitrary command execution with the invoking user's privileges. Even ordinary repository names containing spaces can break cloning. `check=True` also checks the shell's exit status, which need not represent the clone's result.
- Suggestion: Pass an argument list directly to `subprocess.run`, remove `shell=True`, and retain `check=True`. After validating the inputs, use `subprocess.run(["git", "clone", "--", url, destination], check=True)`.

### [HIGH] Clone destinations are not confined to the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: The public index controls the destination suffix without any validation. Parent-directory components can direct Git to create repositories outside `vendor`, wherever the invoking user has sufficient permissions. Removing shell interpretation alone leaves this defect intact.
- Suggestion: Validate repository names as nonempty single path components, rejecting `.` and `..` and path separators. If nested names are required, explicitly enforce containment beneath the resolved vendor directory.

### [HIGH] Unvalidated repository sources control Git's argument and transport selection
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: The helper accepts arbitrary strings as repository URLs. Git can interpret them as command options, local repository paths, or alternative transport specifications. Consequently, the public index can direct operations beyond the intended public mirror cloning workflow, even after shell interpretation is removed.
- Suggestion: End Git option parsing with `--` and validate repository URLs against the supported public transport schemes and mirror origins before invoking Git.

### [HIGH] The configured index is a placeholder
- Kind: correctness
- File: scripts/vendor_mirror.py:7
- Issue: The only configured index uses the reserved documentation domain `example.org`. The helper provides no way to select an operational public mirror index, so an ordinary invocation cannot reliably perform its stated purpose.
- Suggestion: Supply the actual mirror index endpoint or accept a required index URL through a command-line argument.

### [HIGH] No regression tests cover the vendoring workflow
- Kind: test-adequacy
- File: scripts/vendor_mirror.py:10
- Issue: The change introduces a network-to-process trust boundary without tests. There is no coverage demonstrating that multiple repositories are cloned correctly, arguments retain their literal values, destinations remain confined, invalid sources are rejected, or clone failures propagate.
- Suggestion: Add offline tests using a controlled index response and captured subprocess arguments. Include temporary local Git repositories for integration testing of successful cloning and failure propagation without contacting remote services.

## Red cases

- **Subprocess exit-status check (`check=True`, line 14):** A valid repository entry whose destination already exists as a nonempty directory causes Git to return a nonzero exit status and `subprocess.run` to raise `CalledProcessError`. An empty index (`[]`) exits successfully without exercising this check. The check establishes only the status of commands actually executed.
- **Module execution guard (line 17):** Importing `scripts.vendor_mirror` sets `__name__` to `scripts.vendor_mirror`, making the guard false and skipping `main()`. Executing the file directly makes it true.