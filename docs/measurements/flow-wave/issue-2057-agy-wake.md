# Antigravity (AGY) wave-worker wake, identity, and capability measurement (#2057)

Measured 2026-12-14 on one Linux host. These claims expire on a changed `agy`
CLI version, a changed `ConversationService` RPC surface, or a failed handoff.

## Pins

- Antigravity CLI: `agy 1.5.30` (`/home/user/.local/bin/agy`).
- Host container runtime: Docker client/server `29.10.1`.
- Scratch wave directory: disposable `mktemp -d` under `/tmp` via
  `FLOW_WAVE_MAILBOX_DIR` and `FLOW_WAVE_REGISTRY_DIR` (no live waves,
  sessions, or user credentials touched).

## Measurements

### 1. Session identity and process ancestry

- Inside an AGY `run_command` shell, the runtime exports:
  `ANTIGRAVITY_CONVERSATION_ID`, `ANTIGRAVITY_AGENT`,
  `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CSRF_TOKEN`,
  `ANTIGRAVITY_LS_VERSION`, `ANTIGRAVITY_ROOT_CONVERSATION_ID`,
  `ANTIGRAVITY_TRAJECTORY_ID`, and `ANTIGRAVITY_APP_DATA_DIR`.
- AGY does not create a Claude Code socket under
  `$XDG_RUNTIME_DIR/cc-socks/`; `flow-wave-registry.sh self-address` returns
  `unknown` (`no-sock-dir` or `no-match`) without AGY support.
- Each `run_command` invocation runs in a short-lived `bash` child whose parent
  is the long-lived `agy` session process (`bash -> agy -> ...`). Recording
  `$PPID` alone would point at the transient shell and immediately decay to
  `stale`; resolving the nearest `agy` ancestor PID and keying session
  ownership on `agy:<ANTIGRAVITY_CONVERSATION_ID>` keeps liveness and
  same-owner re-registration accurate across turns.

### 2. External sender-side wake (`agy` CLI and `ConversationService`) — NEGATIVE

- `agy --help` subcommands on `1.5.30`: `acp`, `agent(s)`, `changelog`,
  `conversations`, `help`, `install`, `login`, `logout`, `mcp`, `mic-serve`,
  `models`, `plugin(s)`, `remote-control`, `update`, `usage`.
- `agy conversations --help` subcommands: `list`, `clean`, `compact`.
- `ConversationService` (Connect HTTP+JSON over `ANTIGRAVITY_LS_ADDRESS`)
  exposes `CreateConversation`, `ListConversations`, `GetConversation`,
  `UpdateConversation`, and `DeleteConversation`.
- **Result:** No external host shell command (`agy queue` / `agy send`) and no
  `ConversationService` RPC exists to inject a turn into an already-running
  idle AGY conversation. Unlike host Codex (`codex queue`, #2072), a non-AGY
  orchestrator (Claude or Codex) cannot push a CLI wake to an idle AGY worker.
- **AGY-to-AGY native fast path:** Two AGY conversations in the same instance
  can notify each other via AGY's native `send_message` tool addressed by the
  recipient's conversation ID (from `agy:<conversation-id>`). Like Claude
  `SendMessage`, this is a fast-path notify, never durable delivery or
  confirmation.

### 3. Session-owned background `watch --peek` wake — POSITIVE

- Armed `flow-wave-mailbox.sh watch --role probe-agy --wave agy-probe --peek --timeout 15 --interval 1`
  as a background `run_command` task (`WaitMsBeforeAsync: 500`) inside an AGY
  `1.5.30` session against a disposable `/tmp` mailbox directory.
- Sent one message (`probe-wake-payload-2057`, rev 1) after a 1.5 s delay and
  ended the turn so the AGY session went idle.
- **Result:** AGY's reactive wakeup automatically resumed the idle session on
  task completion within `< 1 s` of the mailbox write (total task duration
  `2 s`), delivering `FLOW_MAILBOX: mail` with the message body while
  preserving `FLOW_MAILBOX_UNREAD=1` and `FLOW_MAILBOX_ACKED=-` until an
  explicit `ack` call.
- **Why `--consume` is refused inside AGY (exit 11):** `--peek` + explicit
  `ack` ensures a dropped task notification, compaction, or crash never marks
  an unread assignment as acknowledged.

### 4. Negative control (unread assignment)

- Writing an assignment via `flow-wave-mailbox.sh send` to an AGY role stores
  the message in `outbox-<role>.md` and reports `FLOW_MAILBOX_NOTIFY=agy-passive`
  (never `queued` or `delivered`).
- Without an explicit `ack` from the AGY worker, `flow-wave-mailbox.sh list`
  and `flow-wave-registry.sh list` report `UNREAD=1`, `acked=0`,
  `** NEVER READ **`, and `route=pending` (aging to `route=UNCONFIRMED` past
  `FLOW_WAVE_ROUTE_UNCONFIRMED_SECS`).

### 5. Driver capability probe (`agy 1.5.30`)

- `scope`: `general` — AGY drives `/flow:auto` directly with no
  `IMPLEMENTATION-ONLY` execution fence.
- `web`: `yes` — native `search_web` tool available.
- `container`: `yes` — `docker version` ran directly from `run_command`
  against host Docker `29.10.1` (exit 0, no sandbox denial).
- `meta`: `yes` — no execution fence barring `.claude/commands/**` or
  `.claude/skills/**`.
