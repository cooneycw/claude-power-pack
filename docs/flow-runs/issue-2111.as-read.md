<!-- flow-run n=1 id=0ec9e40c2d14496b9b08a14bc6977058 -->
## Run 1 - issue #2111 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2111
- Read at:      2026-12-15T10:31:29Z
- updatedAt:    2026-12-15T10:30:51Z   (context only - moves on comments and labels)
- Body digest:  48ee8b336bb3f11930645aa3413035d8b13562800a43b75fc2cd1589ff492daf   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2157 of 2157 (cap 16384)

### Body as read
The owner ran `/cpp:init` at v16.0.0 (2079b9eb). It offered install paths for Qwen and Gemma, but none for Antigravity (`agy`) or Copilot.

What `.claude/commands/cpp/init.md` at v16.0.0 actually does:
- **Antigravity:** offered as a capability (Step 3, question 3), but:
  - There is no preset; presets 1-7 cover Minimal through Gemma.
  - There is no CLI step. Qwen has `qwen-cli` and Gemma has `gemma-cli`, but Antigravity has only `agy-skills`, `agy-global-rules` and optional MCP.
  - The section at line 1747 runs only when `agy` or `~/.gemini/config` already exists.

  So a user without `agy` gets nothing that tells them how to get it, and a user who has it gets only skills and rules.
- **Copilot:** not mentioned anywhere in `init.md`, although v16.0.0 ships the `/copilot:*` commands (#2065). It has no capability, no step IDs, no disclosure and no verification.

Owner direction for the public release (see #2110): installs will be selective, so every harness should be a first-class, optional choice. For each of Codex, Qwen, Gemma, Antigravity and Copilot, `/cpp:init` should follow the same shape:
1. **Detect** the CLI and its version, and report present or absent.
2. **Install or guide.** Where CPP can install the CLI (as with npm for Qwen Code and OpenCode), offer the install. Where the vendor owns the installer (as for `agy`), show the vendor's documented install path and do not run it.
3. **Install CPP's parts:** commands, skills and rules, plus optional MCP. This step may only be offered after the CLI is present, or as an explicit "skills only" choice.
4. **Verify** with the harness's own status command (for example `/qwen:status`), and record the step in the receipt.
5. **Absent is a supported outcome.** Skipping a harness never fails init, and a later `/cpp:update` must not assume it is installed.

The step IDs, disclosure rows and receipt entries for `agy-cli` and the Copilot capability need tests for both states, following #2110: a hermetic absent case and a present case using a fake binary.

Related: #1889 (AGY installation adapter), #1876 (AGY epic), #2065 (Copilot commands), #2110 (selective-install tests).


<!-- end of body -->
