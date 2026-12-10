# `codex-auto-run` - script reference

`codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]` runs the initial
implementation or a numbered retry for `/codex:auto` (#2025).
The caller writes the prompt to a file outside the worktree and passes its
path. The session selects `workspace-write` (the default) or
`danger-full-access` through `CODEX_AUTO_SANDBOX`. Invalid values and extra
arguments stop before any Codex process starts.

The command's Bash allowlist explicitly names the installed runner and also
retains the existing broad `Bash(python3:*)` and `Bash(PYTHONPATH=*)` rules.
Those rules permit interpreter launches and command-local environment
assignments. The runner validates the mode it receives. The caller's
environment supplies `CODEX_AUTO_SANDBOX`, so the runner cannot distinguish a
session-provisioned value from a command-local override.

Set `CODEX_HOME` to the caller's accessible login directory. It must contain
a readable file-backed login and an existing `sessions/` directory. The
runner prepares an access-only copy and keeps rollouts in the original
history. See [the private child home](codex-child-env.md).

## Implementation child environment

Both launches start with an empty environment and set only these variables.

| Variables | Purpose |
|---|---|
| `PATH`, `LANG`, `LC_ALL` | Use the selected Git, Make and project tools, with a UTF-8 locale. |
| `HOME`, `GH_CONFIG_DIR`, `GH_PROMPT_DISABLED` | Use a private temporary home and forge config directory with prompts disabled. |
| `CODEX_HOME`, `CODEX_AUTO_SANDBOX` | Use the private access-only login and the validated, selected mode. |
| `TERM`, `TMPDIR` | Preserve terminal capabilities and the selected temporary directory when supplied. |
| `SSL_CERT_FILE`, `SSL_CERT_DIR`, `NODE_EXTRA_CA_CERTS` | Preserve explicitly supplied trust stores for the login and project tools. |
| `UV_CACHE_DIR`, `UV_OFFLINE` | Use the explicit cache path when supplied. Otherwise, resolve `uv cache dir` in the caller's environment before switching to the private home. Honor an explicit offline setting. |
| `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_*`, `GIT_CONFIG_VALUE_*` | Use a generated config with the selected worktree's exact safe.directory and configured identity. Clear credential helpers, HTTP auth headers and proxies, including URL-specific settings and named-remote proxy and proxy auth method settings. |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | Preserve either role's explicitly selected Git identity when set. |
| `GIT_TERMINAL_PROMPT`, `GIT_ASKPASS`, `GIT_SSH_COMMAND` | Disable credential prompts and Git's SSH transport. |

The environment allowlist omits forge tokens, SSH agent sockets, Kyle tokens,
provider and cloud credentials, and proxy variables. The implementation lane
can run local Git operations. The approved workflow assigns committing and
publishing to the caller. The runner also
refuses HTTP(S) user information in worktree Git remotes, push URLs and URL
rewrites before launching Codex.

The filtered login copy keeps the refresh token out of Codex's own process
and prevents refresh through that copy. Tool commands can read the
original `CODEX_HOME/auth.json` and other same-user credential files by
absolute path in both supported modes. Accepted: Codex children run with the same trust as the Claude session (owner decision 2026-12-10, trust parity); secrets are scrubbed from the child environment. `workspace-write` restricts writes.
On the managed Kyle workers, bubblewrap is absent and the lane runs
`danger-full-access`, so Codex applies no OS-level sandbox to its tools there.
Credential-free proxy needs in the managed container remain an open
deployment question.

The initial run records `delegated-pre-exec-head` in the worktree's Git
directory. Its combined output goes to `/tmp/codex-output-ISSUE.jsonl`.
A retry leaves that snapshot in place and uses
`/tmp/codex-fix-ISSUE-RETRY.jsonl` with a sibling `.stderr` file.
Both runs give Codex stdin at EOF and run the paired
`flow-worktree-guard.sh --strict` before displaying the output.

The runner writes its own exit as `CODEX_AUTO_EXIT` on stderr. Exit 0
means it reached the final status line on stdout. It gives the Codex
child exit code and JSONL path for `delegated-run-check.sh`. Exit 3
means the worktree guard observed a leak. Guard exits 4 and 5 allow the
payload check with an explicit report that the main checkout was not
verified clean. Other guard failures stop the runner.

## Evidence carried forward from #1285

`tests/test_codex_auto_sandbox.py` originally ran shell fragments extracted
from the command document. The tests now execute the managed entrypoint and
check the argv recorded by a stub child. The document checks still verify
that both command lanes reach the entrypoint.

| Original test | Replacement behavior | Negative control |
|---|---|---|
| `test_both_execution_blocks_take_the_sandbox_from_the_guard` | `test_documents_use_managed_entrypoints` requires two installed helper calls. `test_actual_render_checks_each_child_and_precommit_boundary[codex]` requires one in the initial lane and one in the retry lane, before payload checks. `test_accepted_values_apply_to_initial_and_retry` checks that both child processes receive the env-selected mode. | `test_managed_retry_must_reach_the_runner_before_payload` removes the retry entrypoint. `test_argv_control_rejects_broken_sandbox_placement` catches a hard-coded flag in either lane. The invalid-mode controls check refusal before child execution. |
| `test_an_unrelated_example_does_not_move_the_verdict` | `test_managed_call_population_discriminates_unrelated_and_missing_commands` adds an unrelated shell example and confirms it does not count as a runner call. | The same test deletes both real invocation lines. The unrelated example cannot satisfy the required call count. |
| `test_a_hard_coded_invocation_is_caught` | `test_accepted_values_apply_to_initial_and_retry` checks actual sandbox argv for each lane with an explicit full-access environment. | `test_argv_control_rejects_broken_sandbox_placement[hard-coded]` fixes the child argv to workspace-write and the shared argv assertion rejects it for both lanes. |
| `test_a_flag_on_a_later_command_is_not_borrowed` | The same actual argv assertion reads only the child launch. | `test_argv_control_rejects_broken_sandbox_placement[flag-on-later-command]` removes the child flags, then puts the flag on a command after child status capture. Both launches fail the actual argv assertion. |
| `test_removing_the_invocations_is_caught` | The installed helper call count and the lane placement check both require active calls. | `test_managed_call_population_discriminates_unrelated_and_missing_commands` removes the calls. `test_managed_retry_must_reach_the_runner_before_payload` removes just the retry call. |
| `test_accepted_values` | `test_accepted_values_apply_to_initial_and_retry` covers unset, empty, explicit workspace-write and explicit danger-full-access for both lanes. | Hard-coded workspace-write fails the explicit full-access case. Missing child arguments fail the argv assertion even when a later command mentions the mode. |
| `test_any_other_value_is_refused_not_defaulted` | `test_any_other_value_is_refused_before_codex` exercises all three previous invalid values and checks refusal by name, no launch, and no output. | `test_mode_refusal_control_rejects_silent_fallback` changes the invalid branch to run in workspace-write. The shared refusal assertion catches the launch. |

The inline-command detector rejects planted commands in a Bash fence, an
unlabeled fence, a Zsh fence, a console fence, an indented code block and an
inline code span in each command document. A separate case covers a continued
command in a tilde fence.

The runner tests also check the recorded initial HEAD, stdin at EOF, the
initial combined log and separate retry stderr, and exit 37 reported as the
child's stdout status alongside runner exit 0 on stderr. The real payload
checker accepts the complete log with child exit 0 and rejects it with exit
37. Guard controls cover refusal on exit 3 and unexpected exits, and the
reported scope limits on exits 4 and 5.
