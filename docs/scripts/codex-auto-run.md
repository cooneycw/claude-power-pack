# `codex-auto-run` - script reference

`codex-auto-run.sh WORKTREE PROMPT_FILE ISSUE [RETRY]` runs the initial
implementation or a numbered retry for `/codex:auto` (#2025).
The caller writes the prompt to a file outside the worktree and passes its
path. The session selects `workspace-write` (the default) or
`danger-full-access` through `CODEX_AUTO_SANDBOX`. Invalid values and extra
arguments stop before any Codex process starts.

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
