# Codex wave-worker wake on the host (#2072)

Measured 2026-12-13 on one Linux host. These claims expire on a changed Codex
version, a changed `codex queue` contract, or a failed handoff.

## Pins

- codex-cli 0.177.4 (standalone release, `codex app-server --managed-daemon`
  running), model `gpt-6.3-astra`, reasoning effort medium.
- Sessions: interactive TUI (`codex --no-alt-screen -s danger-full-access -a never`)
  in throwaway tmux sessions, in an empty scratch git repository, with a scratch
  mailbox/registry root. Turns are read from each session's rollout
  (`~/.codex/sessions/...jsonl`, `event_msg` `task_started` / `task_complete`).
- Sender: a Claude Code session's Bash tool on the same host, as a wave
  orchestrator would be.
- Thread ids below are the throwaway sessions' (archived afterwards).

## Arms

Session A `01a26efa-0609-...`, session B `01a26efa-11af-...`, each idle after one
`READY` turn (A 10:36:51Z, B 10:36:53Z).

| Arm | What was done (UTC) | Observed | Verdict |
|---|---|---|---|
| A- | 10:37:41.174 `send --to w-a`; no watch armed by A | No `task_started` in A by 10:40:45 (180 s budget) | Negative control holds: mail alone wakes nothing |
| B+ | 10:40:50.486 `codex queue --thread <A> --message ...` (plain, no `--resume`), exit 0 | A `task_started` 10:41:01.069 (**10.6 s**); the visible TUI pane showed the prompt and the reply; B took no turn | Queue wakes an idle session, in that session's own TUI |
| B+ (2) | 10:47:19.952 queue to A again | A `task_started` 10:47:21.069 (**1.1 s**) | Repeatable |
| B- | `codex queue --thread 01a26eff-0000-7000-8000-000000000000` (no such thread) | exit 1, `no rollout found for thread id`; no turn in A or B | A bad address fails loudly |
| A+ | B started `flow-wave-mailbox.sh watch --role w-b --wave m2072 --timeout 1200 --consume` as a Codex background terminal and ended its turn (10:41:55.937; TUI: "1 background terminal running"). 10:42:02.354 `send --to w-b` | The watch printed the mail and exited (process gone; its output item was recorded 10:42:03.318). **No `task_started` in B by 10:47:02** (300 s budget). Mailbox afterwards: `outbox-w-b.md rev 1 acked 1 unread 0`, `route=confirmed` | **Codex does not self-wake** on a background process exit. `--consume` also marked mail read that the model never saw |
| env | Queued to A: run `printf "%s\n" "${CODEX_THREAD_ID:-UNSET}"` | `01a26efa-0609-7000-a484-67d1d8956f56` (= A's thread id) | The thread id is available to the registry at register time |

## End-to-end on the shipped code

Session C (`01a26f06-9aad-...`) ran this branch's
`scripts/flow-wave-registry.sh register e2e-w --wave e2e2072` from inside Codex;
`get` then reported `FLOW_WAVE_CODEX_THREAD=01a26f06-9aad-70f1-9b16-17e83ddd6dc4`.
At 10:50:47.731 this branch's `flow-wave-mailbox.sh send --to e2e-w` was run from
the Claude session in a DIFFERENT working directory (the CPP worktree). It
printed `FLOW_MAILBOX_NOTIFY=queued`. C's `task_started` came at 10:50:53.066
(**5.3 s**). C ran the hinted absolute-path `read`, then
`ack --role e2e-w --wave e2e2072 --revs 1`, and replied with the probe word.
`list` afterwards: `rev 1 acked 1 unread 0`.

## Busy session and `/clear` (session D `01a26f0a-4ba2-...`)

| Arm | What was done (UTC) | Observed | Verdict |
|---|---|---|---|
| busy | D starts a turn running `sleep 25` in the foreground (turn 10:54:50.404). `codex queue` Q1 at 10:54:54.412 and Q2 at 10:54:58.635, both exit 0 | The busy turn ran to completion untouched (`BUSYDONE` 10:55:19.617, `task_complete` 10:55:19.623). Q1 became its own turn at 10:55:19.629, Q2 the next at 10:55:21.358, in order | Queueing never steers a running turn; it waits for turn end |
| coalesce | (same run) two queues during one busy turn | Two follow-up turns, not one | No coalescing. Accepted: each extra wake is one short turn that finds its box already read. `send` does not read Codex's private queue store to dedupe |
| `/clear`, old id | `/clear` typed into D; a new rollout `01a26f0b-ee1a-...` was created at 10:56:22. 10:56:28.558 `codex queue` to the OLD id: exit 0 | The visible pane stayed empty. The OLD thread's rollout gained a turn (10:56:34.999 to 10:56:36.912) answering the probe: the daemon ran it headless | A queue to a pre-`/clear` id is accepted AND runs an invisible turn with tools. That turn could read and ack the mail. Re-register after `/clear` |
| `/clear`, new id | In D, `printf "%s\n" "$CODEX_THREAD_ID"` printed `01a26f0b-ee1a-71d2-89a9-5b9f547d74a0`. 10:58:05.474 queue to it | Visible pane `task_started` 10:58:14.999 (**9.5 s**), reply shown | `CODEX_THREAD_ID` follows `/clear`; re-registering picks the new id up |

## What this establishes, and what it does not

- Gap 1 (orchestrator to Codex notify route): **closed for host sessions.**
  `codex queue` works from any shell on the host, including a Claude session's.
- Gap 2 (idle self-wake through the session's own watch): **does not work** on
  0.177.4. So a Codex worker's own `watch --consume` is refused (exit 11), not
  merely discouraged.
- A queue into a busy session waits for the turn to end; several queues give
  several turns. After `/clear` the worker MUST re-register: a queue to the old
  id is accepted (exit 0) and runs a turn on the abandoned thread that the
  visible session never sees.
- Not measured: `codex queue` across a container boundary (Kyle
  containers keep their substrate route, kyle#2098); any Codex version other
  than 0.177.4. `queued` is the CLI's acceptance, never proof the worker read
  the mail; confirmation remains the worker's reply or ack.
- Re-measuring on a newer Codex: `FLOW_WAVE_WATCH_ALLOW_CODEX=1` lifts the
  watch refusal for the A+ arm.
