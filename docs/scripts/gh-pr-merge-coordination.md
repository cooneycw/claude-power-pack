# `gh-pr-merge-coordination`

Under service admission, the real merger acquires and renews `main-merge`,
records `begin-merge` before the first remote squash, and retains that intent
across base/admin retries. After confirmed MERGED state, it resolves the actual
squash SHA, records it using the same fence/barrier, and holds the lease until
that exact push/main CI is terminal. Success exits 0; terminal failure,
including normalized canceled CI, exits 1. A remote merge is named separately
by `GH_PR_MERGE_REMOTE`; red main CI never means the merge rolled back.

Admission OFF executes the legacy shell path without the coordinator, extra
GitHub reads or lock calls. Under admission ON the explicit coordinated
population is `cooneycw/kyle`, `cooneycw/skillc` and
`cooneycw/claude-power-pack`. The authority still decides eligibility;
CPP requires Kyle #2919's server allowlist before its merge path is activated.
Other repositories retain their existing behavior.
The invocation retains its entry profile; changing the rollout flag cannot
drop an already-owned durable barrier or hide its terminal main-CI result.

The Python parent starts no lease during the existing PR preflights. A private
local callback immediately before each real `gh pr merge` acquires once,
confirms the durable begin, and renews before proceeding. The parent renews
while a remote command or CI wait blocks. Local callbacks are bound to their
PR and working directory, so a nested merger cannot borrow another invocation's
intent. The parent stops its child process group on detected lease loss.
Callbacks are local coordination, not an authentication boundary.

The client is `CPP_KYLE_LOCK_BIN`, default `kyle-lock`, with the same explicit
transport configuration used by the finish gate. No production credential is
inferred or placed in arguments. Unknown authority/lease/begin/record/readback
or exhausted main-CI observation exits 75, never approval to merge. Queued
acquires are withdrawn before returning. Unknown durable remote intent is
preserved for authority-side reconciliation; this client never resolves a
barrier by guessing that a failed command could not have merged.

A repeat invocation for an already-merged PR checks that exact squash's main
CI before reporting success. It does not invent a new begin after a historical
merge, and it does not acquire an unrelated new merge lease for cleanup.

Defaults: client operations are bounded to 30 seconds, renewal runs every
15 seconds, CI polls every 10 seconds for at most 3,600 seconds. The positive
bounded overrides are `CPP_KYLE_MERGE_RENEW_SECONDS`,
`CPP_KYLE_MERGE_CI_POLL_SECONDS` and `CPP_KYLE_MERGE_CI_WAIT_SECONDS`.

## Evidence and limits

`make test-gh-pr-merge` drives the real shell and local callback path with
committed fake GH/lock commands. It pins lifecycle order and fence/SHA binding,
renewal while a fake remote command blocks, loss before/during work, retry
reuse, terminal red/canceled CI, pending/unavailable CI, and admission OFF.
The committed skip-begin mutant must fail the unchanged ordering assertion.
Registered controls independently plant unavailable acquire/begin and require
refusal before any merge; a late error after a merge is a missed refusal.

These checks establish the client contract. They do not exercise live service
authorization, real provider CI, production lease expiry or an actual merge.
The live rollout/merge remains with the owner after Kyle #2919.

## Installation and the exit-line contract (#2021)

`gh-pr-merge.sh` finds the coordinator in its own directory, so `/flow:repair`
(`scripts/flow-helpers-install.sh`) installs the two together. The coordinator
is tracked executable (`100755`), because the installer's `--check` requires
every installed non-JSON helper to be executable, and a checkout install
symlinks the file with its tracked mode.

The coordinator is an **internal** helper: it is invoked only by
`gh-pr-merge.sh`, never directly by a caller. So it declares no exit-line
namespace (#1031). The shell writes `GH_PR_MERGE_EXIT=` on standalone runs and
errors before it hands control to the coordinator. In coordinated runs, only
the outer coordinator writes that same marker, once, as the last stderr line
after cleanup. The supervised merger and local callbacks leave it to the parent.
If the merge lands and main CI passes but lease release is unconfirmed, the
warning precedes `GH_PR_MERGE_EXIT=75`. The process also exits 75. Wait for
confirmation before cleanup, even when the merge already landed (#2051).

The exemption rests on evidence, checked by `tests/test_helper_exit_line.py`
(`INTERNAL_HELPERS`):

- its named caller is an installed, namespaced helper that references it; and
- no caller-facing surface names it (command docs, skills, templates, the
  Makefile, `AGENTS.md` or `CLAUDE.md`).

If a command doc or skill ever invokes the coordinator directly, that check
fails. The coordinator must then leave the category and emit its own
`<NS>_EXIT=` line.
