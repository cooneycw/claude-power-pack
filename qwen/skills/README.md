# Qwen Code build output

Canonical sources are `.claude/skills/` (topic packages) and
`.claude/commands/` (command packages). Run `make qwen-skills` from a
clean committed checkout, then `make qwen-skills-check` to verify the
full output. Generated packages and the core management records here are
ignored. Edit the canonical sources; the generated tree is never a source.
`/cpp:update` installs and refreshes the same build into `~/.qwen/skills/`.

## CPP commands in Qwen Code (#2078)

Slice 1 packages the Stage 1 starter command set (matching `#2056`) plus
all 18 topic skills. In Qwen Code the skill name is `<family>-<command>`.
Each command skill needs a CPP host install (`~/.claude/scripts/` from
`/flow:repair`, and the CPP checkout); no helper is bundled inside
`~/.qwen/skills/`.

Packaged:

<!-- qwen-packaged:begin -->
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
<!-- qwen-packaged:end -->

Not available in Qwen Code (Slice 1), and why:

- `/flow:auto`, `/flow:finish` - counter-model receipt and lifecycle wiring
  are outside `#2078` Slice 1.
- `/flow:start`, `/flow:merge`, `/flow:register`, `/flow:wave` - issue
  lifecycle and wave orchestration are outside `#2078` Slice 1; register and
  wave also use `SendMessage`, `Monitor`, `run_in_background`, and `/clear`.
- `/flow:deploy`, `/flow:doctor`, `/flow:repair` - outside the Stage 1 starter
  set, or Claude-specific (hooks, native worktrees, Claude helper install).
- `/cpp:init`, `/cpp:update` - await measured Qwen tool mappings and
  cross-platform host refresh in `#2078` Slice 3; `/cpp:status` inspects
  Claude hooks and settings.
- `qwen:*` - orchestrates the Qwen Code CLI from another harness; circular
  inside Qwen.
- Every other family - decided in later `#2078` slices (`agy`, `codex`,
  `copilot` evaluated in Slice 3; `gemma` is a Claude-supervised local lane).

The authoritative list, with each reason, is the inventory in
`lib/qwen_commands.py`; a test keeps this page's packaged list equal to it.
No Claude-only tool has a measured Qwen mapping in Slice 1, so a command that
assumes one is not packaged.
