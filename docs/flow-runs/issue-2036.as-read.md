<!-- flow-run n=1 id=caa3596101c54d3aa26b06a82cd3d8d6 -->
## Run 1 - issue #2036 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2036
- Read at:      2026-12-12T01:56:39Z
- updatedAt:    2026-12-11T10:39:22Z   (context only - moves on comments and labels)
- Body digest:  afc9de283b72e0104882c00152d629957b7fc0b538e644017cf2628d96e58a75   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2437 of 2437 (cap 16384)

### Body as read
Parent: cooneycw/kyle#2999. Evidence: https://github.com/cooneycw/kyle/issues/2999#issuecomment-7605366899. **Coordination:** this changes CPP output that Kyle and skillc read; see the coordination issues linked below.

Add `/copilot:ask` and `/copilot:code_review`: Claude Code run as a CHILD on the user's Copilot gateway, read-only and env-scrubbed.

**Needed:**
- **The child starts from `env -i` plus an allowlist** (the CPP #2029 pattern).
  - S7: a child that inherited its parent's env sent a planted `ANTHROPIC_API_KEY` to the gateway as `x-api-key` in place of the gateway key.
  - Control: 3 of 3 planted names were visible to the inheriting child, and 0 of 3 through the allowlist launcher.
- **Read-only enforced by the invocation, not the prompt** (S6):
  - Invocation: `--allowedTools Read Grep Glob`, `--disallowedTools Edit Write NotebookEdit Bash WebFetch`, on a read-only tree.
  - The planted defect was found and files were unchanged; the unrestricted control edited them.
  - Pass the prompt on STDIN, because `--disallowedTools` is variadic and swallowed a trailing prompt.
- **The receipt records the upstream model from the gateway log,** not the transcript's `message.model`, which only echoes the requested id (S5).
- **A retry cap** (`CLAUDE_CODE_MAX_RETRIES`) and the per-session request cap.

**Multi-user model.** Each Kyle user brings their OWN Copilot login and pays their own premium requests. The keeper and gateway are per user and per environment. No login is shared between users, and dev and prod never share one.

**Gate 0: a RELEASE blocker, not a build blocker.** The spike ran on the owner's accepted risk for the owner's own login only. A multi-user or public release needs a recorded Gate 0 decision on (a) the client identity, since pi-ai signs in as the VS Code Copilot Chat extension (`Copilot-Integration-Id: vscode-chat`), and (b) the client-set `X-Initiator` header, which bears on premium billing.

**Attribution.** Borrowed: pi-ai by Mario Zechner, https://github.com/earendil-works/pi (`packages/ai`). Version 1.6.0, npm `@earendil-works/pi-ai@1.6.0`. MIT licence. Upstream files: `dist/auth/oauth/github-copilot.js` (device flow, `copilot_internal/v2/token` exchange, model-policy enable), `dist/auth/resolve.js` (refresh with expiry check under a lock), `dist/api/github-copilot-headers.js` (`X-Initiator`). Pin the upstream git SHA when building; the spike used the npm tarball.


<!-- end of body -->
