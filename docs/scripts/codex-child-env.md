# Managed Codex child home

Both managed Codex runners create a per-run `CODEX_HOME` with mode `0700`
inside their own private directory. They prefer an owned `XDG_RUNTIME_DIR`
outside the caller's `HOME`, source `CODEX_HOME`, worktree and effective
`TMPDIR`. The next choice is the owner-only `/var/tmp/cpp-codex-<uid>`
directory. Both parents must be writable by their owner and have group and
other write bits clear. The runners warn when they use `/tmp` as a fallback.
Codex 0.167.1 may omit helper aliases when the private directory falls under
its effective `TMPDIR`, so commands such as `apply_patch` then depend on the
caller's `PATH`.

The caller's home must provide a readable, nonempty JSON object in `auth.json` and an
existing `sessions/` directory. Python 3.11 or later is required for TOML
parsing. Admission errors name the affected file or key.

The shipped runner copies the login to a regular `auth.json` with mode
`0400` in one process. For OAuth it clears `tokens.refresh_token` in the
copy. Codex 0.167.1 requires the empty field to parse this access-only
login. That copy keeps the refresh token out of Codex's own login process
and prevents refresh through the copy. API-key credentials are copied byte
for byte. A child whose access token expires fails with an authentication
error. Rerun it after refreshing the caller's login. The caller's credential
file retains its original bytes.
The built-in Codex credential writer follows writable symlinks, which is
why the private credential is a regular file. Tool commands running as the
same user can read the original `CODEX_HOME/auth.json` and other
account-readable credential files by absolute path. The current `workspace-write`
and `read-only` modes also permit these reads. Accepted: Codex children run with
the same trust as the Claude session (owner decision 2026-12-10, trust parity).
Secrets are scrubbed from the child environment.

On the Kyle workers used for qualification, the `workspace-write` and
`read-only` command probes both exited 101 because bubblewrap was absent.
Kyle provisions `danger-full-access` there, so Codex tool commands run
without a Codex OS-level sandbox. The environment allowlist, configuration
filter and login copy apply in that venue. Codex 0.167.1 accepted
`default_permissions` with a filesystem `deny` in `config/read`, but neither
the allowed-read nor the denied-read command reached execution on the worker.
The legacy Landlock backend refused the policy. Read isolation is tracked as
deprioritised in [CPP #2033](https://github.com/cooneycw/claude-power-pack/issues/2033).
Read isolation of same-user credential files from Codex tool commands is not
enforced by the shipping runners in any mode or venue.

Review version and sandbox probes use their own filtered configuration
without a credential copy. The execution home gets its copy after the
probes. Each probe and execution run has its own process group, which the
runner can stop on interrupt before removing private files. The preferred
placement also keeps the execution home outside the default writable roots
of workspace-write. A same-UID command can change files in a writable
root even when their mode is `0400`.

On interrupt the runner sends `TERM` to the process group, waits up to about
two seconds, and sends `KILL` if the group remains. The version probe captures
its output privately and relays it on completion. Sandbox probes discard
their output. Implementation attempts prepare their captures and comparison
base after configuration and login admission. They keep backups through the
launch and restore the prior captures and base if preparation or the process
launch fails. They take nonblocking exclusive locks beside the worktree base
and the capture before staging anything. The locks are held through child
exit or rollback. The launcher passes only the two verified empty,
owner-private, singly linked lock descriptors in addition to standard I/O.
The child retains the locks if the launcher dies first. Process-group
shutdown bounds that interval on interrupt for processes in the group.
The inherited descriptors let the child release coordination early or a
detached descendant retain the locks. That limitation is tracked in
[CPP #2032](https://github.com/cooneycw/claude-power-pack/issues/2032).
Rollback compares the target's device, inode,
size and mtime against the staged object. It reports and preserves a change
it detects. The locks coordinate staging and execution. The post-child
worktree guard and output relay run after the launch transaction closes its
descriptors. A writer that ignores the locks can still change a file between
this comparison and the rollback rename and have that change overwritten.
Coordination with those writers is tracked
in [CPP #2032](https://github.com/cooneycw/claude-power-pack/issues/2032).
The plain copies keep the original path in place during staging and avoid a
second link to the original inode.
Review attempts create their capture files before the private execution copy.

The generated `config.toml` copies `model` and `model_reasoning_effort` when
present. Put these settings at top level in the caller's `CODEX_HOME/config.toml`
if they were previously selected through a profile. Codex 0.167.1 rejects
the legacy top-level `profile` key, and its replacement `--profile` flag
does not apply to app-server. The child omits both `profile` and `profiles`.

The runner reports known omitted source keys on one stderr line, using
fixed key names and the family label `*_env`. The allowlist keeps MCP
servers, shell environment policy, environment tables and `notify` commands
out of the generated file. `projects` belongs to the caller's trust rules,
`log_dir` to its logging, and `tui` and `check_for_update_on_startup` to its
interactive session. The runners choose the sandbox from the lane's
environment and pin approval to `never`, workspace-write network to `false`,
and web search to `disabled`. They also pin the file credential store on
execution and set the child shell policy so Git's indexed resets are retained.

The check parses the caller's `config.toml`, `/etc/codex/config.toml` and
each worktree `.codex/config.toml` from the Git root to the physical launch
directory. An existing file must be regular, readable and valid TOML. The
system and worktree checks refuse `mcp_servers`, `shell_environment_policy`,
`sandbox_workspace_write.network_access=true`, `notify`, `model_provider`,
`model_providers`, `requires_openai_auth`, `hooks`, `otel`, `profile`,
`profiles` and the `base_url`, `openai_base_url`, `chatgpt_base_url`,
`experimental_realtime_webrtc_call_base_url` and
`experimental_realtime_ws_base_url` connection settings, including in nested
tables and inactive layers. Refusals name the key and layer. Codex merges
table overrides, so the empty
MCP CLI override alone cannot clear a configured server. System and worktree
keys outside these families and managed `/etc/codex/requirements.toml` are
outside the check's scope. The standalone diagnostic
`codex-child-env.sh CODEX_HOME WORKTREE` also checks the source home against
the refused families because it does not prepare a filtered child.

The generated home drops the caller's `projects` trust table. In a local
0.167.1 `config/read` probe, Codex disabled the child worktree layer even
when that layer declared itself trusted. An explicitly trusted user config
enabled the layer in the positive control. System and managed trust settings
are independent of the generated home.

The private `sessions/` link writes rollouts to the original directory
used by CPP receipts and the original Kyle native-history mount. The private
SQLite caches, logs, installation ID and other state are discarded at cleanup.
The child Codex core can read the existing history through that link, with
the same reach as a direct `CODEX_HOME`. A command in full-access mode can
also write any original history permitted by the account. CPP receipts read
the original sessions root directly, so replacing the private link changes
where that run's rollout lands and can prevent its receipt. Features that
require the private state database or logs are outside the runner contract.
The runner cleans up its private home at exit and on `INT`, `TERM` and `HUP`.
The file-capture paths and exit markers belong to the caller.

`SIGKILL` and a host crash can leave the access-only copy in its `0700`
directory. On startup either runner scans its eligible parents for owned
`codex-auto-home.XXXXXX` and `codex-review-home.XXXXXX` directories older
than 24 hours. It skips directories with a live recorded PID and preserves
symbolic links, other owners' directories, and the original home and worktree.
The cleanup deletes directory entries without following their links.
The implementation runner also sweeps owned `.codex-launch-*` staging
directories beside the capture and in the worktree's Git metadata, using the
same age and PID checks. It records each per-run staging path before creation,
so the exit trap can clean that exact path after stopping the process group.

The installed Codex app-server wrote a rollout through the sessions link
outside its worktree without a model call. This measured the core process.
The worker lacked bubblewrap, so tool-sandbox execution remains unqualified
there. The link adds no sandbox write roots. A `danger-full-access` command
can still change writable files in the original history using the account's
filesystem permissions.
