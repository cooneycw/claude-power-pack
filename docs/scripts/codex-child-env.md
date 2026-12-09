# Codex child configuration check

`codex-child-env.sh CODEX_HOME WORKTREE` checks the local configuration used
by the managed implementation and review runners. It needs Python 3.11 or
later and reports an unavailable parser by name.

The check reads `/etc/codex/config.toml`, `CODEX_HOME/config.toml` and each
`.codex/config.toml` between the Git worktree root and the physical launch
directory. Absent files are allowed. An existing file must be regular,
readable and valid TOML. The check refuses `mcp_servers`,
`shell_environment_policy` and `sandbox_workspace_write.network_access=true`,
including inside profile tables. It names the blocked key without printing
configuration values. It applies to every listed file even if Codex would
consider that file inactive or override the setting. For allowed entries,
Codex applies its own precedence.

Both runners pin approval to `never` and workspace-write network access to
`false`. They also supply an empty MCP map and an explicit child shell
environment policy. Codex 0.167.1 merges table overrides. Admission therefore
depends on the file check to refuse unsafe entries in the inspected layers.

The guard leaves the login, allowed settings and rollout history in the
caller's `CODEX_HOME`. Profile selection, login contents, hooks, plugin
settings and managed requirements such as `/etc/codex/requirements.toml`
remain outside the checked key families and files. The runners and the
normal session launcher own those settings.
