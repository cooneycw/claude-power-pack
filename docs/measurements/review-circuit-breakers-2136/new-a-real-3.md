CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.JP8WnC
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"48420dbee6fc0ab754d9376ed376b7aa980013a6","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"after":{"head":"48420dbee6fc0ab754d9376ed376b7aa980013a6","tree":"d51481405bd2fff9bed2a5f52526614d35535990","content_hash":"825c17a7fb93a69f931582574b8823a90b8818a916bc8b8227168dc9dcf72236","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a8b06780f880008173ffeca35540605d14352eb0f0f5cbf98524b3042fb970bf"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [CRITICAL] Public index entries are interpreted as shell commands
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: Both `url` and `name` come from the public index and are interpolated directly into a command executed with `shell=True`. The index publisher can therefore cause arbitrary commands to execute with the invoking user's privileges. Even ordinary URLs containing shell metacharacters can break cloning. `check=True` cannot guarantee that the shell executed only the intended clone.
- Suggestion: Pass an argument list directly to `subprocess.run`, remove `shell=True`, and terminate Git option parsing with `--`. Add regression tests verifying that each supplied value remains a single argument.

### [HIGH] Repository names are not confined to the vendor directory
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: The public index controls the destination path. Parent-directory components can direct Git to create repositories outside `vendor/`, anywhere the invoking user can write. Removing shell interpretation alone leaves this defect intact.
- Suggestion: Require each name to be a nonempty, safe directory component, rejecting separators, `.` and `..`. Verify destination containment before cloning and test rejected names.

### [HIGH] Clone sources are not restricted to approved transports
- Kind: security
- File: scripts/vendor_mirror.py:14
- Issue: The public index controls the entire Git source argument. Git accepts local filesystem paths and multiple transport mechanisms in addition to public HTTPS repositories. Consequently, the index can direct operations toward resources accessible from the developer's machine that are outside the intended public mirror.
- Suggestion: Validate source URLs before invoking Git, explicitly permit the required transports and mirror hosts, and restrict Git's allowed protocols accordingly. Test rejection of local paths and unsupported schemes.

### [HIGH] Interrupted runs cannot reliably resume
- Kind: correctness
- File: scripts/vendor_mirror.py:14
- Issue: If one clone succeeds and a subsequent clone fails, rerunning the helper stops at the first already-populated destination because Git refuses to clone into a nonempty directory and `check=True` raises immediately. Remaining repositories are never attempted, even after the original failure is resolved.
- Suggestion: Define and implement handling for existing destinations. Verify that an existing clone belongs to the expected source before skipping it, reject conflicting destinations, and test recovery from a partially completed run.

### [HIGH] An invalid empty index can report success
- Kind: correctness
- File: scripts/vendor_mirror.py:12
- Issue: An index response containing `{}` or `""` is valid JSON but has the wrong structure. Both values produce zero loop iterations and a successful process exit, making an invalid response indistinguishable from a successfully processed empty repository list. No plan is present in the diff documenting downstream readers of the exit status.
- Suggestion: Validate that the response is a list of objects with nonempty string fields before performing any clones. Define whether an empty list is valid and test that distinction.

## Red cases

- **Clone exit-status check (`check=True`, line 14).** A valid repository URL with an already-populated destination directory makes Git return a nonzero status and raises `CalledProcessError`. A valid repository URL with a fresh, writable destination produces the opposite verdict. An index containing `{}` bypasses this check entirely and exits successfully.