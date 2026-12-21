# Antigravity build output

Canonical sources are `.claude/skills/` (topic packages) and
`.claude/commands/` (command packages). Run `make antigravity-skills` from a
clean committed checkout, then `make antigravity-skills-check` to verify the
full output. Generated packages and the core management records here are
ignored. Edit the canonical sources; the generated tree is never a source.
`/cpp:update` installs and refreshes the same build into
`~/.gemini/config/skills/`.

## CPP commands in AGY (#2056)

The owner ruled a staged first set. In AGY the skill name is
`<family>-<command>`. Each one needs a CPP host install (`~/.claude/scripts/`
from `/flow:repair`, and the CPP checkout); no helper is bundled.

Packaged:

<!-- agy-packaged:begin -->
- `/claude:ask` - `claude-ask`
- `/claude:code_review` - `claude-code_review`
- `/codex:ask` - `codex-ask`
- `/codex:code_review` - `codex-code_review`
- `/cpp:init` - `cpp-init`
- `/cpp:update` - `cpp-update`
- `/flow:auto` - `flow-auto`
- `/flow:check` - `flow-check`
- `/flow:cleanup` - `flow-cleanup`
- `/flow:eli5` - `flow-eli5`
- `/flow:finish` - `flow-finish`
- `/flow:help` - `flow-help`
- `/flow:merge` - `flow-merge`
- `/flow:register` - `flow-register`
- `/flow:start` - `flow-start`
- `/flow:status` - `flow-status`
- `/flow:sync` - `flow-sync`
- `/flow:wave` - `flow-wave`
- `/github:issue-close` - `github-issue-close`
- `/github:issue-create` - `github-issue-create`
- `/github:issue-list` - `github-issue-list`
- `/github:issue-update` - `github-issue-update`
- `/github:issue-view` - `github-issue-view`
- `/project:next` - `project-next`
- `/security:quick` - `security-quick`
<!-- agy-packaged:end -->

Use `flow-register` in each AGY worker and `flow-wave` in the orchestrator
for a multi-terminal wave, including Claude and Codex peers. For one AGY
session, `flow-wave --subagents` starts native workers with inherited workspace
access and separate git worktrees. Both modes require explicit registration,
file grants, Step 3 review and separate merge authority. The durable mailbox
uses `watch --peek`, `read --peek`, explicit `ack` and immediate re-arm.
Native `send_message` is restricted strictly to same-process `--subagents`
peers sharing the identical `agy` ancestor PID; multi-terminal AGY peers use
mailbox-only `watch --peek` + explicit `ack` because cross-process
`send_message` causes conversation split-brain (#2057, #2145, #2176).

Not available in AGY, and why:

- `/flow:deploy`, `/flow:doctor`, `/flow:repair` - outside the packaged set, or
  Claude-specific (hooks, native worktrees, the Claude helper install).
- `/cpp:status` - inspects Claude hooks and settings, which an AGY session
  does not have.
- `/codex:auto`, `/codex:exec`, `/codex:status`, `/codex:help` - delegated
  Codex execution commands remain Claude-side; only `/codex:ask` and
  `/codex:code_review` are packaged on AGY.
- Every other family - a later stage decides it; `agy`, `copilot`, `qwen` and
  `gemma` orchestrate other harnesses and are not AGY workflows.

The authoritative list, with each reason, is the inventory in
`lib/antigravity_commands.py`; a test keeps this page's packaged list equal
to it. The wave adaptations apply only at reviewed source locations.
There is no blanket approval of Claude-specific tools. Drift reporting for installed copies is #1892.
