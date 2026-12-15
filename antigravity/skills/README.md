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
- `/cpp:init` - `cpp-init`
- `/cpp:update` - `cpp-update`
- `/flow:check` - `flow-check`
- `/flow:cleanup` - `flow-cleanup`
- `/flow:eli5` - `flow-eli5`
- `/flow:help` - `flow-help`
- `/flow:status` - `flow-status`
- `/flow:sync` - `flow-sync`
- `/github:issue-close` - `github-issue-close`
- `/github:issue-create` - `github-issue-create`
- `/github:issue-list` - `github-issue-list`
- `/github:issue-update` - `github-issue-update`
- `/github:issue-view` - `github-issue-view`
- `/project:next` - `project-next`
- `/security:quick` - `security-quick`
<!-- agy-packaged:end -->

Not available in AGY, and why:

- `/flow:auto`, `/flow:finish` - the counter-model receipt needs implementer
  runtime evidence that AGY cannot supply until #1886.
- `/flow:start`, `/flow:merge`, `/flow:register`, `/flow:wave` - the AGY issue
  lifecycle and wave workers are #2057; register and wave also use
  SendMessage, Monitor, run_in_background and /clear.
- `/flow:deploy`, `/flow:doctor`, `/flow:repair` - outside the first set, or
  Claude-specific (hooks, native worktrees, the Claude helper install).
- `/cpp:status` - inspects Claude hooks and settings, which an AGY session
  does not have.
- Every other family - a later stage decides it; `agy`, `codex`, `copilot`,
  `qwen` and `gemma` orchestrate other harnesses and are not AGY workflows.

The authoritative list, with each reason, is the inventory in
`lib/antigravity_commands.py`; a test keeps this page's packaged list equal
to it. No Claude-only tool has a measured AGY mapping yet, so a command that
assumes one is not packaged. Drift reporting for installed copies is #1892.
