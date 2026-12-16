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
- `/codex:code_review` - `codex-code_review`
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

- `/flow:auto`, `/flow:start`, `/flow:finish`, `/flow:merge` - the shared flow
  helpers (preflight harness detection, worktree claims, plan-record run
  identity) do not recognise an AGY session yet; #2115.
- `/flow:register`, `/flow:wave` - wave registration and orchestration use
  SendMessage, Monitor, run_in_background and /clear. #2057 measured AGY peer
  messaging and background `run_command` wakeups, but no approved AGY mapping
  of the complete wave procedures exists yet.
- `/flow:deploy`, `/flow:doctor`, `/flow:repair` - outside the packaged set, or
  Claude-specific (hooks, native worktrees, the Claude helper install).
- `/cpp:status` - inspects Claude hooks and settings, which an AGY session
  does not have.
- `/codex:ask` - its procedure cannot yet attribute the answering model; #2117.
- `/codex:auto`, `/codex:exec`, `/codex:status`, `/codex:help` - delegated
  Codex execution commands remain Claude-side; only `/codex:code_review` is
  packaged on AGY.
- Every other family - a later stage decides it; `agy`, `copilot`, `qwen` and
  `gemma` orchestrate other harnesses and are not AGY workflows.

The authoritative list, with each reason, is the inventory in
`lib/antigravity_commands.py`; a test keeps this page's packaged list equal
to it. No Claude-only tool has a measured AGY mapping yet, so a command that
assumes one is not packaged. Drift reporting for installed copies is #1892.
