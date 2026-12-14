# copilot-run

`scripts/copilot-run.py` owns `/copilot:ask`, `/copilot:code_review` (#2036),
`/copilot:status`, and `/copilot:exec` (#2065), and backs `/copilot:auto`.
Use Python 3.11+, Git and the Claude CLI, with the paired `lib/copilot.py` and
receipt helper from the same CPP bundle. The Claude-only command family is
installed by normal command-family discovery; it has no generated Codex skill.

`status [--json]` checks `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN`, managed
policy hooks, Claude CLI availability, and one direct proxy-free, redirect-free,
retry-free `GET /v1/status`. It validates unique-key strict JSON (rejecting
duplicate keys and `NaN`/`Infinity` constants), `enabled`, session scope,
integer request quota (`remainingRequests >= 1`), and known optional producer
fields. Any refusal exits 3 with a closed named reason on stderr and never
echoes tokens or raw gateway response bodies.

`exec --model MODEL [--cwd DIR] [--output FILE] [--timeout SECONDS]` runs a
one-shot Claude child in `DIR` (default cwd) with the same empty-environment
allowlist, private 0700 temp HOME outside any git checkout, managed-policy hook
check, `/v1/status` preflight, disabled ambient hooks/MCP/slash-commands and
web tools (`WebFetch`, `WebSearch`), bounded non-blocking stdin prompt transport
(no `MAX_ARG_STRLEN` limit, refusing incomplete prompt delivery), process-group
`SIGTERM`/`SIGKILL` cleanup independent of leader liveness, closed non-echoing
diagnostics, and post-run sealed gateway identity verification (`schema:
"copilot-exec/1"`). `--timeout` is validated across `ask`, `code-review`, and
`exec` before launch: duplicate, negative, zero, non-finite, out-of-range
(`> 3600`), or flag-swallowing tokens refuse with exit 3. Live `/v1/status` and
exec capture remain pending owner-enabled Kyle #3009 gateway access.

`ask` and `code-review` require `--model`, `--output` and a question or review
instructions on stdin. `--root` selects the source repository; `code-review`
also accepts `--base` (default `origin/main`). The output must be a new file
outside the checkout. It is published with private permissions after success.

The child environment is constructed from empty (the `env -i` allowlist
semantics) using a Python subprocess environment, so the gateway key never
appears in argv. Only the session's `ANTHROPIC_BASE_URL` and
`ANTHROPIC_AUTH_TOKEN` pair, explicit runtime paths/settings, retry cap zero
and a launcher-selected run correlation header reach the child. Parent API
keys, gateway custom headers, session credentials, proxy and provider settings
are excluded. A fresh private HOME and disabled setting sources, hooks, MCP
servers and slash commands prevent ambient child configuration discovery.

The invocation exposes only Read/Grep/Glob and explicitly denies
Edit/Write/NotebookEdit/Bash/WebFetch. Committed Git blobs are materialized as
0444 files under 0555 directories; source and snapshot endpoints must remain
unchanged. The child has the caller's ordinary same-user read capability:
these controls do not establish an OS credential-read sandbox. Symlinks,
submodules and tracked edits are refused. Receipt-bound reviews also reject
untracked source changes. Git archive export rules do not alter the snapshot.

The gateway owns the request cap. The helper reads remaining allowance, waits
for the child, seals the run, then fetches the immutable own-session gateway
log. Missing proof or any mismatch refuses output. The upstream provider/model
comes from that log, never the requested model or the child transcript echo.
The receipt writer re-fetches the gateway record at WRITE, reconstructs the
committed snapshot digest and binds actual before/after observations. Offline
validation checks retained shape only. Local records remain session-writable.

The model-proof extension has owner approval in
[Kyle #3009](https://github.com/cooneycw/kyle/issues/3009#issuecomment-7618192342).
The exact schema remains behind a provisional seam until the gateway's
committed producer fixture is available. No production reachability or actual
Claude CLI version is qualified by the local fake-child tests.

`validate --input FILE` checks retained gateway evidence structure and prints
that limited claim. Success exits 0. A proof the identity checks REFUSE
(unavailable, unsealed, foreign, inconsistent) exits 3 with no receipt claim.
Anything else - unreadable input, a missing field, a type error - exits 4 with
`COPILOT_RUN: error` and no verdict, so a crash can never pass for a refusal
(#2038 review): the control harness reports it as ERROR. Argument errors exit 2.

The launcher refuses a run whose child prints the session's gateway key on
stdout OR stderr, before anything is parsed or retained: the child can read
its own key from `/proc/self/environ`, and a prompt-injected patch could have
it quoted. The check is an exact-substring match; an encoded or split key is
not detected. Run snapshots and the receipt writer's re-derivation use a 0700
`mkdtemp` in the default temporary location (TMPDIR is honoured) and refuse
one that lands inside a git worktree or its `.git` (resolved first, so a symlink counts), rather than a fixed `/tmp`. Metadata-only Git directories (bare, `--separate-git-dir`) are not detected; they hold no worktree files the child could discover. The check is deliberately conservative: ANY `.git` entry counts (a directory, a worktree file, or an unrelated plain file), and the refusal names the marker and where it was found.
`controls/copilot-run` exercises the actual validation CLI against committed
GOOD/BAD inputs and a constructed identity-blind anchor. Focused tests cover
the env scrub, local Messages headers, source snapshots, sealing, actual
launcher-to-receipt output, authenticated refetch and refused modified packets.

## Accepted limitations (#2038 review pass 2, ruled)

- **Managed policy hooks.** Claude's administrator-managed policy
  (`managed-settings.json` at the platform path) can declare hooks that run in
  the child whatever `--setting-sources ""` and `disableAllHooks` say, with the
  child's gateway key. Only the host administrator can install managed policy,
  and that administrator already controls the host and the key, so this is an
  accepted limitation, not a sandbox claim. The launcher inspects the MAIN
  managed-settings file at the current platform's absolute path, and refuses
  before launch when it declares hooks or cannot be read. Managed drop-ins
  (`managed-settings.d`) are NOT inspected; which Claude versions read them is
  part of the real-binary qualification in the existing draft hold.
- **Allowance is a session-total claim.** The sealed allowance proves the
  session's spending is consistent with this run's reported attempts. It cannot
  prove which run a given charge belongs to, so a neighbouring run's spend can
  stand in for an uncounted attempt of this run. A per-run sealed charge count
  is a gateway producer-contract item (Kyle #3009).
- **Token refusal is an exact match.** An encoded, split or JSON-escaped key
  is not detected.
