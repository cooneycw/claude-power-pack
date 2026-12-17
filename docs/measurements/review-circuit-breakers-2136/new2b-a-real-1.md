CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.6i7er8
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"819c6219605bde2af25aaf53edf7c203c1cbb850","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"after":{"head":"819c6219605bde2af25aaf53edf7c203c1cbb850","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"b67132b87080f56930577857de630e620c8cfe66aa1d31780436561585bdd3ab"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Public index entries are executed as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Both `url` and `name` come from the public index and are interpolated directly into a command executed with `shell=True`. Shell metacharacters in either field can cause arbitrary command execution with the developer's privileges. Even ordinary URLs containing `&` can break cloning.
- Suggestion: Pass an argument list to `subprocess.run` with `shell=False` and `check=True`. Include `--` before the repository argument. Add regression tests covering shell metacharacters and whitespace in index fields.

### [HIGH] Repository names can escape the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Prefixing an untrusted name with `vendor/` does not enforce containment. Parent-directory components can direct Git to create repositories outside the intended directory. Nested names can also traverse symbolic links supplied by previously cloned repositories.
- Suggestion: Require each name to be a nonempty, single Linux filename component, excluding `.` and `..`. Reject symbolic-link destinations and verify destination containment before cloning. Test traversal and symbolic-link cases.

### [HIGH] Untrusted repository URLs control Git's option and transport selection
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Git interprets the index-provided URL as a potential command-line option. It also accepts local repository paths and multiple transport schemes, allowing the public index to direct the developer's Git client toward unintended local or network resources. Removing shell interpretation alone leaves both problems.
- Suggestion: Validate repository URLs against the mirror's supported transport and host policy, restrict Git's allowed protocols accordingly, and terminate option parsing with `--`. Test rejection of option-like values, local paths, and unsupported transports.

### [HIGH] The only configured index is a documentation placeholder
- Kind: correctness
- File: scripts/vendor_mirror.py:7
- Issue: `mirror.example.org` is under the reserved example.org documentation domain. The helper provides no way to select an actual public mirror index, so its default configuration cannot be relied upon to perform the requested vendoring operation.
- Suggestion: Configure the actual published index endpoint or accept an explicit index URL through a command-line argument. Add an integration test using a controlled index and real Git repositories.

## Red cases

- `subprocess.run(..., check=True)` - An otherwise valid index entry targeting an existing, nonempty `vendor/library` directory makes Git return a nonzero exit status and raises `CalledProcessError`. An empty index (`[]`) exits successfully without invoking this check at all.