# claude-run

`scripts/claude-run.py` (library: `lib/claude_run.py`) owns `/claude:ask` and
`/claude:code_review` (#2061). It runs the Claude Code CLI headless (`claude -p`)
as a read-only second opinion from non-Claude harnesses (Codex, Antigravity/AGY,
pi, Qwen Code) and writes a structured packet.

```bash
claude-run.py ask         --root REPO --output PACKET [--network] [--model MODEL] < question
claude-run.py code-review --root REPO --base REF --output PACKET [--model MODEL]  < context
claude-run.py validate    --input PACKET
```

- **Exit 0**: answered; packet written outside the checkout and its git
  metadata (mode `0600`).
- **Exit 3**: unavailable or refused (`CLAUDE_RUN: refused (<reason>)` on
  stderr); nothing claimed and no packet written.
- **Exit 2**: usage error.

## Five read-only layers

1. **Tool allowlist & policy** (`tools`): `--tools Read,Glob,Grep` (plus
   `WebFetch,WebSearch` only on `ask --network`; `code-review` refuses
   `--network`), `--disallowed-tools` covering mutating/command/agent tools,
   `--permission-mode dontAsk`, `--permission-prompts none`,
   `--strict-mcp-config`, `--disable-slash-commands`, `--no-chrome`.
2. **Restricted & safe mode** (`restricted`): `--restricted` and `--safe-mode`
   confine file tools to the snapshot workspace, disable user/project/local
   settings, hooks, and plugins, and keep operator OAuth login active (unlike
   `--bare`, which disables OAuth/keychain).
3. **Committed snapshot** (`snapshot`): private `0700` scratch directory outside
   the checkout and its linked-worktree git metadata (`--absolute-git-dir` and
   `--git-common-dir`, checked before probing `TMPDIR`/`TEMP`/`TMP`), holding a
   `0444`/`0500` copy of ONE committed tree materialized via interleaved
   `git cat-file --batch` I/O (no pipe deadlock on large repos) with symlinks
   and submodules omitted. Prompts are delivered over bounded child stdin (never
   argv) so large diffs never hit Linux `MAX_ARG_STRLEN`. `code-review` refuses
   dirty checkouts.
4. **Observation** (`observation`): before/after fingerprints of the source
   checkout (HEAD, refs, index, status, tracked file/dir modes and bytes,
   untracked non-ignored content, and git metadata under git-dir/common-dir) and
   snapshot; any change refuses. Cleanup never follows a swapped workspace
   symlink.
5. **Stream & process supervision** (`stream`): strict UTF-8 decoding for
   accepted streams (with tolerant decoding preserved for egress observation),
   strict unique-key NDJSON `stream-json` verification (single `init` and
   `result`, consistent `session_id` on every event, role-specific content
   blocks, verified real `claude/<model>`, every completed tool inside the
   active allowlist, unknown and `server_tool_use` blocks fail closed with
   explicit egress disclosure), and full process-group `SIGTERM`/`SIGKILL`
   cleanup on auth prompt, timeout, or interruption.

## Credentials, auth, and quota diagnostics

The child environment is built strictly from an ALLOWLIST (`PATH`, `HOME`,
`LANG`, `TERM`, `XDG_*`). Foreign provider keys and proxies never reach Claude.
CPP never reads, copies, or moves Claude credentials.

Before materializing a snapshot or launching a turn, `check_login` runs
`claude auth status --json` and refuses missing or expired logins by name
(`claude is not signed in on this host; sign in interactively with claude auth
login, then retry`) without echoing account details or raw stderr. Quota or
rate-limit exhaustion refuses by name (`claude quota or rate limit is exhausted
on this host; wait for reset or check usage, then retry`), and generic non-zero
exits emit only closed fixed diagnostics (`raw stderr omitted`).

The quota classifier (`_classify_stream_auth_or_quota`) reads exactly these
stream keys, each still validated by the closed classifier: on a `result` event
`error`, `result` (only when `is_error` is `true`) and the `errors` list; on an
`assistant` event `error`. It never reads a `rate_limit_event`.

### Stream drift is observable, not blocking (#2220)

By owner direction (2026-12-23, accepted risk R1, #2220), drift in a frame
nothing reads warns instead of refusing. A `rate_limit_event` must still carry a
non-empty `uuid`, a dict `rate_limit_info` and the session's `session_id`, or the
run refuses. Beyond those required keys, an unrecognised top-level key, a
malformed optional `written_at`, or a `rate_limit_info` shape outside the
recorded allowlist (#2105, #2205) is ignored and named in one stderr line:
`CLAUDE_RUN_WARNING: claude rate_limit_event carries unrecognised fields
(ignored): <names>`, or `CLAUDE_RUN_WARNING: claude rate_limit_info has an
unrecognised shape (ignored): <detail>`. Key names are sanitized (at most 64
characters of `[A-Za-z0-9_.-]`, anything else shown as `<unrecognised>`); values
are never printed, and nothing reaches stdout or the packet. Unknown event
TYPES, unknown tools and unparseable streams still refuse: a new event type
could carry tool activity, so it is not drift.

## Counter-model receipt integration

`/claude:ask` runs with `--no-session-persistence`. `/claude:code_review`
passes an explicit `--session-id <uuid>`, frames the canonical `git diff`
inside `<cpp-review-patch>...</cpp-review-patch>` on stdin, validates the
answer against the shared `scripts/counter-model-receipt.py` findings parser
and canonical finding kinds (`correctness`, `security`, `edge-case`,
`test-adequacy`, `plan-bookkeeping`, `simplification`), and verifies that the
persisted `<uuid>.jsonl` transcript resolves through `ClaudeAdapter` before
emitting `provenance: "session-persisted"`. Pass `--scope diff-only
--reviewer-session-id <uuid>` to `scripts/counter-model-receipt.py write` to
render the receipt without ever enabling shell/Bash access.

## Packaging and qualification status

- **Helper installation**: `scripts/flow-helpers-install.sh` installs
  `claude-run.py` (and paired `lib/claude_run.py` + `lib/counter_model/` in
  non-checkout bundles) into `~/.claude/scripts/`.
- **Antigravity (AGY)**: `lib/antigravity_commands.py` packages `claude/ask`
  (`claude-ask`) and `claude/code_review` (`claude-code_review`).
- **Codex**: `scripts/codex-skill-sync.py` remains byte-frozen under the
  `#1889 B` / `#2023` option A ruling (`claude` is registered in
  `UNPACKAGED_FAMILIES`); Codex sessions invoke `~/.claude/scripts/claude-run.py`
  directly until the generator freeze is lifted.
- **Tests & controls**: `tests/test_claude_run.py` and `controls/claude-run`
  (`make claude-run-check`) verify all five layers, auth/quota/non-echoing
  refusals, `/codex:code_review` findings-schema parsing, and end-to-end
  `counter-model-receipt.py write --reviewer-session-id` rendering.
- **Live smoke qualification**: live headless Claude calls (capped at 5 calls)
  are queued for after the operator's weekly Claude quota reset and will be
  recorded under `docs/measurements/claude-run/`.
