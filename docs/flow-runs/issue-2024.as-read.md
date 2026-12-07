<!-- flow-run n=1 id=bc79ef703d6a400bb581fa472cd72242 -->
## Run 1 - issue #2024 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2024
- Read at:      2026-12-07T00:46:13Z
- updatedAt:    2026-12-07T00:12:50Z   (context only - moves on comments and labels)
- Body digest:  6b7c643c6a3849733e5c777ff4a41538b98aa9b70cc6243a0d785d817adba20a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1565 of 1565 (cap 16384)

### Body as read
The managed review runner removes the GitHub token and SSH agent variables and sets an isolated HOME and Git configuration before `codex exec`. The child process still inherits every other environment variable, including Kyle session credentials and provider authentication whenever the parent supplies them. Tool calls made by the child inherit the same exposure.

Source, at pin 001e43883effa52ffbe0ccf9b02688072787bafa: [scripts/codex-review-run.sh:455-465](https://github.com/cooneycw/claude-power-pack/blob/001e43883effa52ffbe0ccf9b02688072787bafa/scripts/codex-review-run.sh#L455-L465).

**Proposal**
- Give the subprocess an explicit environment contract: pass the dedicated Codex login and the runtime settings Codex needs, and nothing else by default.
- Keep the existing Git and SSH isolation.
- Define the supported login path for cases where authentication is mandatory.
- Cover both managed container invocations and host invocations.

**Regression fixture (a negative control)**
- Give the parent unique synthetic values for a Kyle session token and a provider credential.
- Capture the environment of a stub Codex child without printing those values.
- **RED** if either value reaches the child.
- **GREEN** when both are absent, the intended Codex login is still available, and the host and container launch prerequisites still work.

**Context:** found during cooneycw/kyle#2989 (Claude Code on a local Anthropic-compatible endpoint) while designing its managed Codex review acceptance check. The companion Kyle guard issue is cooneycw/kyle#2995.


<!-- end of body -->
