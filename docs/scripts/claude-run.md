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
   `0444`/`0500` copy of ONE committed tree with symlinks and submodules omitted.
   `code-review` refuses dirty checkouts.
4. **Observation** (`observation`): before/after fingerprints of the source
   checkout (HEAD, refs, index, status, tracked bytes) and snapshot; any change
   refuses. Cleanup never follows a swapped workspace symlink.
5. **Stream & process supervision** (`stream`): strict UTF-8 decoding for
   accepted streams (with tolerant decoding preserved for egress observation),
   strict NDJSON `stream-json` verification (single `init` and `result`,
   consistent `session_id`, verified served `claude/<model>`, every completed
   tool inside the active allowlist, unknown tools fail closed), and full
   process-group `SIGTERM`/`SIGKILL` cleanup on auth prompt, timeout, or
   interruption.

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

## Counter-model receipt integration

`/claude:ask` runs with `--no-session-persistence`. `/claude:code_review`
passes an explicit `--session-id <uuid>` and frames the canonical `git diff`
inside `<cpp-review-patch>...</cpp-review-patch>` so Claude persists
`<uuid>.jsonl` under its `projectsDirectory` and records `session_id` and
`claude_projects_dir` in the output packet. Pass `--scope diff-only
--reviewer-session-id <uuid>` to `scripts/counter-model-receipt.py write`,
which uses `lib/counter_model/claude.py` (`ClaudeAdapter`, supporting
`role="reviewer"`) to derive the verified Claude reviewer identity and render
the receipt without ever enabling shell/Bash access.

## Packaging and qualification status

- **Codex**: `scripts/codex-skill-sync.py` generates `claude-ask` and
  `claude-code_review`.
- **Antigravity (AGY)**: `lib/antigravity_commands.py` packages `claude/ask`
  (`claude-ask`) and `claude/code_review` (`claude-code_review`).
- **Tests & controls**: `tests/test_claude_run.py` and `controls/claude-run`
  (`make claude-run-check`) verify all five layers, auth/quota/non-echoing
  refusals, `/codex:code_review` findings-schema parsing, and end-to-end
  `counter-model-receipt.py write --reviewer-session-id` rendering.
- **Live smoke qualification**: live headless Claude calls (capped at 5 calls)
  are queued for after the operator's weekly Claude quota reset and will be
  recorded under `docs/measurements/claude-run/`.
