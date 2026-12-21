# Flow: Wave - Orchestrate a Dependency-Ordered Issue Wave Across Worker Sessions

Run one **orchestrator** session over N **worker** sessions, driving a
dependency-ordered wave of issues to merge (issue #637). The orchestrator never
implements. It picks what is startable, assigns disjoint lanes, judges each
worker's `/flow:auto` Step-3 ELI5 gate, re-derives resource contention after
every ruling, and enforces the completeness policy so a narrowed scope always
leaves a recorded residual candidate behind rather than a hole.

Proven shape: a hand-driven 2026-08-10 run (4 workers, ~2h) merged/queued 6+
issues and its judged gates caught two real defects before a line was written -
plus one orchestrator error a worker caught. This command packages that loop.

## Arguments

- `WAVE` (required): wave name, e.g. `cpp-flow` - namespaces the role registry
  and all reporting
- `--repo <path|name>`: target repo (default: session repo)
- `--issues <label|milestone|#N,#N,...>`: the issue set when there is no
  spec-kit feature to scaffold from
- `--workers <N>`: expected worker count (used to sanity-check the roster)

## Roles and lifecycle

- **This session is the orchestrator**: a long-lived SESSION, not a subagent -
  it must judge gates hours after assignment and survive compaction (open
  question 1). It judges every gate ITSELF; it may delegate evidence-GATHERING
  reads to subagents, never the ruling (open question 2) - judging is where the
  bugs get found.
- **Workers are long-lived across issues and COMPACT between them; they do not
  `/clear`** (open question 3). `/clear` is a user-typed CLI built-in a session
  cannot invoke on itself, and a cleared worker loses its protocol and history;
  a compacted one keeps a summary of both. Context continuity is a feature -
  restate the lane and boundaries in each assignment anyway, and treat a
  re-register (`/flow:register`) as the cheap re-brief when compaction dropped
  more than expected.
- **Pushback is a first-class outcome** (open question 4). In the reference
  run the orchestrator was the unreliable component: three orchestrator errors,
  all caught by workers, none by the orchestrator. Every assignment carries the
  obligation to verify against the tree - "the orchestrator said so" is not
  evidence. A worker reporting "that isn't me" is an addressing bug; a worker
  refuting an assignment's premise triggers re-planning, and the ledger records
  who was right.

## Setup: the roster (consume #638, do not reimplement)

Addressing is exactly the `/flow:register` protocol - this command adds NO
addressing logic of its own. Follow `register.md`.

**Registration is ORDER-INDEPENDENT (issue #670)** - these happen in any
order; the registry file creates the wave on first touch, whoever touches it
first:

- Register this session as the wave's orchestrator:
  ```bash
  ~/.claude/scripts/flow-wave-registry.sh register orchestrator --wave <WAVE> --repo <TARGET_REPO>
  ```
- Each worker runs `/flow:register <role> --wave <WAVE>` - before or after the
  orchestrator exists. A worker that registers first reports
  `registered; orchestrator not yet in roster; hello deferred` and is NOT
  stalled; its registration stands on its own.
- **A worker running a delegated driver declares it: `--driver codex:auto`**
  (or `qwen:auto` / `gemma:auto` / `flow:auto`). The roster then annotates that
  role with the driver's capability fence, so routing can see what the role
  structurally cannot take (#783) - see *Assign* below. This matters most on a
  MIXED wave, where the wave-level `policy set --driver` names a default that
  some workers are not running.

Then, on FIRST CONTACT in either direction, verify the observed address:

- Orchestrator registered first: each worker sends its hello on registering.
- Worker registered first: its roster entry reads `[live, unverified]` - a
  PENDING HANDSHAKE. On registering, and on each `list`, initiate contact
  with every such worker at its recorded bootstrap address; the worker's REPLY
  is its deferred hello.

On each hello (or reply), reconcile the observed `from=`:

```bash
~/.claude/scripts/flow-wave-registry.sh verify <role> --wave <WAVE> --from <observed-address>
```

Pass the `from=` value verbatim - it is an OPAQUE transport-stamped token, not a
path (#675). `uds:/run/user/1000/cc-socks/12345.sock` and
`bridge:session_01RLE...` are both valid and are stored unchanged.

The transport-observed address is authoritative and becomes canonical (#638).
`verify` distinguishes two ways that happens (#674): `address_filled` when the
recorded value was `unknown` and observation supplied one - unflagged, and the
ONLY outcome on a transport where self-derivation cannot run - and
`mismatch-corrected` when a recorded real address was contradicted, which stays
loud and warrants investigation. `filled` is not a lesser grade than `verified`.

Ack each worker with the wave brief: its lane, stop-at-Step-3 (never
`--yes`), the ledger format, and the structural-pushback rule verbatim.

Address workers ONLY by the address the registry holds, through the session's
available transport (`SendMessage` for Claude; the native route below for Codex) -
never by `ListAgents` display names, which do not map to roles and mutate
mid-session. Check the roster with:

```bash
~/.claude/scripts/flow-wave-registry.sh list --wave <WAVE>
```

## Setup: the wave policy (consume #699, do not reimplement)

**Declare the policy ONCE, before assigning anything.** Until #699 the
brief above was retyped into every message, and everything in it died with a
worker's `/clear` - the one thing the registry exists to survive. It is now
declared data the registry inherits to every role:

```bash
~/.claude/scripts/flow-wave-registry.sh policy set --wave <WAVE> \
  --repo <TARGET_REPO> \
  --driver flow:auto \
  --authority implement \
  --authority-model orchestrator-only \
  --gate "stop at /flow:auto Step 3; orchestrator judges; --yes forbidden" \
  --ledger "delivered / in-scope / residual" \
  --merge-authority worker \
  --deploy-policy "recorded CI providers only"
```

Three of these fields exist because of a specific failure, and skipping them
re-creates it:

- **`--authority`.** Against CPP's standing "file issues, don't implement" rule,
  whether this wave writes code is the single most consequential wave-level
  fact. Undeclared, it took a user round-trip and then had to be restated in
  both worker briefs; both workers correctly refused to infer it from being
  handed an issue number, and nothing in the registry could tell them.
- **`--authority-model`.** A worker asked whether it needed BOTH its user's go
  and the orchestrator's before writing code, and held pending an answer.
  Requiring two signatures is how a wave stalls. Declare it once rather than
  renegotiating it per worker.
- **`--gate` / `--ledger`.** The ledger format was the ONE structured element in
  the reference wave's brief, and it is the one thing that did not drift all
  day - both workers produced directly comparable output. That is the argument
  for this whole feature, so it is recorded rather than retyped.

Amending is a one-flag `policy set` (it merges, and bumps `rev`). After any
amendment the helper - and every later `list` - names the live roles still
carrying the older rev: they are running on superseded rules until each
re-registers, and **re-registering IS the re-brief**, so the fix is a message
saying "re-register", not a retype of the policy.

Assignments then carry the LANE and issue-specific conditions only; the protocol
is already recorded. Grant a worker's file lane as DATA (`--files a,b,c` on its
register) rather than as a sentence in a message - the roster checks declared
file lanes for overlap, and the reference wave's every real collision was
file-level while the orchestrator held the paths in prose.

Omitted `--issue` and `--repo` keep their stored values; explicit empty values
clear them. A changed supplied identity, including empty-to-named, is a move.
An active lane or merge observation cannot disappear implicitly: restate the
complete `--files` / `--pr --base --diff`, use empty `--files` / `--clear-pr`,
or consent with `--allow-work-reset`. Otherwise `register` refuses (exit 1),
leaving the registry unchanged; `--force` only overrides role ownership.
Read each role's plain `work_note` in `list` (nested in `--json`). Unchanged
re-briefs retain it. Unscoped lanes read UNKNOWN; supply `--repo` initially.
`--files` replaces the lane.

## Setup: the delivery lane (consume #676, do not reimplement)

**Select the actual transport first (#1560, #2072).** Follow `register.md`'s
transport procedure. A host Codex worker registers inside its session (recording
its thread) and arms NO watch; `flow-wave-mailbox.sh send` wakes it via
`codex queue` and prints `FLOW_MAILBOX_NOTIFY=`: `queued` is acceptance (not
delivery); `failed` is unconfirmed (wait within budget, then relay);
`unavailable`, `not-live` (released/stale: never queued), and `unknown` queued
nothing (relay by hand). Confirmation remains the worker's matching reply/ack
within a finite wait budget; otherwise relay explicitly (no extra watch or
indefinite polling).

The observations, discovery, and shell watcher rules below apply to Claude; a
Codex roster row shows `wake=codex-queue` or `wake=PASSIVE` instead of `watch=`.

The roster says WHERE a worker is. It does not deliver, and on 2026-08-11 that
gap cost ~2h: a written assignment sat undelivered while both sessions correctly
stood by, and the incident was written up as the harness rejecting every
orchestrator->worker `SendMessage`. **That premise expired in v2.1.224 and the
text did not know.** On 2.1.266 a send between two independent sessions resolves
and delivers, measured 2026-09-12; the one-directional restriction is retired,
and the directional framing with it, since nothing describes an asymmetric
routing mechanism (issue #870).

Follow the delivery preference order in `register.md`, which now carries a
harness version against every claim: `SendMessage` as a FAST PATH, the mailbox
as the DURABLE record, and a human relay only as a named last resort. Two things
there decide whether lane 1 is available to you at all, and both are stated with
their evidence rather than repeated here - the container boundary, and a
background-task hazard whose status is version-dependent.

**If this wave has a containerised worker in it, read the boundary before you
route anything.** Measured from inside a container on 2.1.266, 2026-09-13: local
session discovery is empty there, so no host session and no other container is
addressable - but `ListAgents` still answers, with 49 names, every one of them a
`Remote Control` session on another machine. Lane 1 is not missing for that
worker; it is populated entirely with peers that cannot be it. An orchestrator
that treats a resolvable name as a reachable worker will send into that set and
see `success=true`. For any containerised participant the mailbox is lane 1 and
`SendMessage` is not a fallback at all. That isolation is a CHOSEN configuration,
not a harness limit: kyle #1008 measured the socket bridge, found a shared
directory lets any uid-1000 container delete a sibling's socket, and decided the
substrate brokers the wake instead (2026-09-12). Do not share the socket or
sessions mounts to "fix" it; `register.md` carries the decision, the measured
`pidDomain` fact that would defeat the fix anyway, and where the remaining work
lives.

**Establish which side of that boundary a participant is on before you route to
it - and do not establish it by counting.** This paragraph stated the inversion
with no basis for applying it at all until 2026-09-16, which left an
orchestrator deciding on nothing. The basis, measured on the host on harness
2.1.266, 2026-09-16 against the container rows of 2.1.266, 2026-09-13 (#947),
and carried in full in `register.md`:

- **What does NOT discriminate:** the number of records in
  `~/.claude/sessions/`. A container holds one because discovery is
  filesystem-based and container-private - but **a host session that is the only
  session on the box holds one too**, so the record count conflates "I am
  containerised" with "I am alone" and fails toward the inversion. It is not
  stable either (6 on 2026-09-15, 5 on 2026-09-16, no fleet change), and
  `~/.claude/sessions/` is absent from `/proc/self/mountinfo` on BOTH sides, so
  that signal separates nothing.
- **What does:** the pid-namespace inode - `readlink /proc/self/ns/pid` reads
  `pid:[4026531836]` on the host and `pid:[4026533495]` in the container -
  leaning on the Linux convention that `4026531836` is the initial pid
  namespace, which is a convention and not a definition. The empty machine-id
  half of a record's `pidDomain` also separates the two, but only because the
  kyle-session image ships no `/etc/machine-id`; it is evidence for this fleet,
  not a general test of containerisation.

An orchestrator routing to a participant it did not place itself has no vantage
on that participant at all, and neither signal is remotely readable. Ask, or use
the roster - never infer it from how many peers `ListAgents` returns, which is
the same counting mistake one namespace further out. The derived contract that
would remove this reading step is CPP #959.

The lesson of 2026-08-11 is not the routing verdict, which expired. It is that
this document stated a harness behaviour with no version attached, so nothing
could tell the next reader it had gone stale. Stamp what you write here.

**Claude Code: arm a watch THIS SESSION OWNS over the inbox at setup, before the first
assignment (issues #676, #814, #1228).** One call covers every `inbox-*.md` in
the wave, so a hello, a status report, or a worker's pushback wakes this session
instead of waiting for the next time somebody looks. Launch it as a **background
tool call** - the Bash tool's `run_in_background: true`, never a trailing `&`:

```bash
~/.claude/scripts/flow-wave-mailbox.sh watch --role orchestrator --wave <WAVE> --timeout 1800 --consume
```

**Why a session-owned background call, and not `supervise` (issue #1228).** The
harness re-invokes a session only when a process that session owns exits (#868
measured it: 5/5 delivered from a process whose parent chain reaches the
session, 0/4 from one reparented to init). A `run_in_background` call qualifies;
a trailing `&` stops qualifying the moment its Bash call returns; and
`supervise`'s daemon never qualifies, because it detaches by design. On
2026-09-23 an orchestrator sat live and idle while its `supervise` daemon (up
for over a day, parented to `systemd --user`) kept the roster at `watch=armed`
and three messages went unread for 35+ minutes. `supervise` remains available
as an opt-in path for a log something else reads (see `register.md` step 4); it
is not a listener for this session, and the roster reads a role held only by it
as `watch=NO-WAKE`.

`--consume` is required (issue #792): a bare `watch` used to consume by
default, so a backlog already waiting could be marked read while only the
first message was ever shown. Exit 5 is a plain timeout, never evidence a
worker died - re-arm and read the roster. If a wake's FIRST line is
`flow-wave-mailbox: NOTE - mail was already unread when this watch armed`,
that backlog predates this arm - not a fresh wake - so check `list` for how
much else might be waiting before assuming this is all of it.

**Re-arm after EVERY wake, for as long as the wave runs - this is the step that
gets dropped, including by this session (#801, #814).** The watch is one-shot,
so every wake ends with the orchestrator deaf until it re-arms. The
`docker-list` wave's orchestrator watch died repeatedly, twice leaving a worker
blocked on a ruling already made, and while designing #814 an orchestrator went
deaf for 25 minutes after a forgotten re-arm, missing seven messages. That risk
is the price of a listener that can actually wake you; the difference from a
daemon is that a forgotten re-arm reads `watch=DEAD` on the roster instead of
`armed`. Make the re-arm part of handling the wake, not a follow-up task.
Not yet measured, and not to be assumed either way: whether a background watch
survives `/compact` (#871 section 3c), and whether an `asyncRewake` Stop hook can
re-arm on every `Stop` in its place (#871, 2026-09-20). A second arm while a
session-owned watch holds the role is refused (exit 4, `duplicate`) and names
every holder as `pid:start:parentage:mode`; a holder with no session in its ancestry
that only PEEKS does not block you (it can neither wake anyone nor take mail)
and is named in a warning instead, while a CONSUMING orphan still refuses - kill
it and re-arm.
Verify with the counts, never the state word alone:

```bash
~/.claude/scripts/flow-wave-mailbox.sh watch --status --role orchestrator --wave <WAVE>
```

`FLOW_MAILBOX_WATCHER_COUNT=0` means nothing is polling, whatever the
heartbeat age says; the state reads `dead` in that case and `unknown` when the
count could not be read. `FLOW_MAILBOX_SESSION_WATCHERS=0` with a nonzero count
means processes are polling without qualifying Claude session ancestry - the state reads
`no-wake` (#1228). None of these is a reason to stand down. These are shell
observations, not native delivery measurements. The separate `route=` column
(issue #814) summarizes acknowledgement history rather than the process
table: `route=UNCONFIRMED` means no ack has landed in over
`FLOW_WAVE_ROUTE_UNCONFIRMED_SECS` (default 900s) even though something may
well be polling. A worker can be `watch=armed route=UNCONFIRMED` at the same
time - that combination IS the signal, not a contradiction to explain away.
`armed` checks that a session owns a watcher, not that it is the session
REGISTERED for that role. Neither column proves that intended worker read a
particular assignment; use the matching reply check for native delivery.

**Persist these four over the lane for native handoffs, and whenever Claude
`SendMessage` cannot reach a worker**
(all of them failed to reach one in the reference run): the registration ack +
wave brief, each ASSIGNMENT, each gate VERDICT with its conditions, and each
re-plan notice that changes a worker's lane.

```bash
~/.claude/scripts/flow-wave-mailbox.sh send --to <role> --wave <WAVE> --body-file <file>
```

Sends append, so an assignment already waiting is never overwritten by the
verdict that follows it. Confirm delivery from the roster's side rather than
assuming: `flow-wave-mailbox.sh list --wave <WAVE>` shows each box's rev,
acked and unread count (issue #815 - `acked` replaced `cursor`: it is the
count of revs that box's reader has explicitly acknowledged, not a read
position), so an assignment a worker has NOT acknowledged is visible as a
nonzero `UNREAD` instead of being invisible until someone asks.

**A worker with unread mail and no progress now has TWO possible causes, and
they need different fixes (#867, #873).** This used to read "a worker whose
watch is not armed", which was a sound inference only because an armed
supervisor CONSUMED - so unread mail implied nothing was listening. The
supervisor no longer acknowledges, so unread mail is the ordinary resting
state of anything the worker has not yet acked, and a nonzero `UNREAD` is no
longer evidence about the watch at all. Read the two columns instead:

- Claude `watch=DEAD`/`ABSENT`/`stale` - no qualifying shell listener. The worker must re-arm
  its own background watch; that is the old diagnosis and it still applies
  when the column says so.
- Claude `watch=NO-WAKE` - something is polling without qualifying Claude
  session ancestry (#1228): typically a `supervise` daemon, or a watch whose session is
  gone. Starting another daemon will not help. The worker must arm a
  session-owned background watch - which the daemon no longer blocks - and
  anyone who owns the daemon should stop it.
- `watch=armed` **and** `route=UNCONFIRMED` - something is polling and
  surfacing, and the agent behind it still has not acknowledged anything. That
  is #814's residual gap showing, not a dead watch, and arming another watcher
  will not touch it. Ask the worker directly.

Codex roles (#2072) have no shell watch: read `wake=codex-queue`/`wake=PASSIVE`
and `FLOW_MAILBOX_NOTIFY=`. AGY roles (#2057, `agy 1.5.30`, `--driver agy`)
have no external queue CLI: `send` reports `agy-passive` (not delivered);
confirm via explicit `ack` after AGY's background `watch --peek`
(`wake=agy-watch`/`wake=PASSIVE`). Native AGY `send_message` is restricted
strictly to same-process peers sharing the identical live `agy` ancestor PID on
the same host; in multi-terminal AGY mode (distinct `agy` PIDs), cross-process
`send_message` is **forbidden** (causes conversation split-brain, #2176) - use
mailbox-only delivery and leave multi-terminal AGY peers honestly `unverified`
unless human-relayed out of band. Failed/unavailable notify or
missing/stale/wrong-worker reply means unconfirmed; relay by hand (supervisor
ack is insufficient).

## Setup: the transition lexicon (consume #701, do not reimplement)

The registry says WHO (#638), the mailbox says it ARRIVED (#676), the policy
says the RULES (#699). None of them says what a message DOES. That layer was
free prose, and every miscommunication in the reference wave happened there
while the machine-readable markers never once misfired.

**Reserved tokens carry the TRANSITION; prose carries the ARGUMENT.** The
vocabulary is deliberately tiny - only the speech acts with a wrong-answer cost:

| Token | Carries | Enforced |
|---|---|---|
| `GATE: GO #N` | approval of a judged gate | names its subject issue |
| `GATE: HOLD #N behind #M[, #M] <reason>` | a hold | names what it waits behind AND why - inline, or as `- <reason>` lines beneath; prose beneath is NOT read and a reasonless hold is refused (#1189) |
| `GATE: GO-WITH-CONDITIONS #N` | conditional approval | `- <condition>` lines beneath it; optional `serializes: <marker>` |
| `GATE: <verb> <kebab-slug>` | any of the three, on work that deliberately has NO issue (a residual fixed rather than filed) | a lowercase slug of at least two parts (`journal-false-red`); recorded as `subject`, read but never planned against; a bare number is refused as a missing `#` (#1189) |
| `LANE: GRANT\|SET <role> <paths>` | a file lane, REPLACING whatever it held | names role AND paths |
| `LANE: REVOKE <role> [paths]` | withdrawing a lane | names the role |
| `MERGE: AUTHORIZED #N when <check>` | conditional merge authority | a NAMED check - "when CI passes" is refused |
| `MERGE: PRIORITY #N <argument>` | #N merges before every other open PR | an ARGUMENT - this preempts every other worker's merge, so the reason is the record |
| `STATE: as-of <commit>` | any wave-state assertion | the stamp is mandatory |
| `RATIFY \| OVERRULE #N <reason>` | answer to a reported deviation | issue + reason |
| `PUSHBACK <argument>` | a refutation | must carry its argument |
| `LEDGER` | the completeness ledger | `delivered:` / `in-scope:` / `residual:` |

Each requirement is a specific failure made unrepeatable. `GATE`/`LANE` are
separate tokens because one message carrying "you are unblocked for Step 4"
beside "hard stop at Step 3 stands" nearly passed an unjudged gate - the lane
was open, the gate was not, and only a worker's caution caught it. `LANE: GRANT`
must name paths because a fence ("explicitly NOT yours") was read as its own
inverse. **`LANE: EXTEND` is refused BY NAME (#1026)** for the same reason
`MERGE: HOLD` is: the registry's `--files` REPLACES a role's lane wholesale, so
a role re-registered on an "EXTEND" silently DROPS every path the new list
omits - the token names the inverse of the mechanism. `SET` is the honest
spelling and `GRANT` is the same replace semantics under its established name;
either way, **name the complete lane, not the delta**. The registry now reports
the drop (`FLOW_WAVE_FILES_DROPPED`) rather than letting it pass in silence. `MERGE` must name the check because `ci/woodpecker/pr/woodpecker` is
not the push pipeline. `STATE` must be stamped because four broadcasts were true
when composed and wrong when read.

**A granted lane is a guess until Step 2 has run, and it carries mirrors (issue
#1266).** Grant a bundled source together with the `codex/skills/` copies its
resync regenerates - `codex-skill-sync.py --list-mirrors <source>`, run from the CPP checkout, lists
them - or two roles regenerate one mirror with the roster reporting no overlap.
And when a role's implementation derives a scope wider than its lane, it
re-registers with the complete list before committing (`/flow:register`,
`/flow:auto` Step 4); a re-grant from the orchestrator names the complete lane too.

**The tokens are READ BACK - that is the whole reason this exists.** A lexicon
nobody validates is prose with extra steps, and a reflexive `GATE: GO` prints
exactly what a considered one prints. Two mechanisms make a token load-bearing:

1. **`send` refuses a malformed transition.** The mailbox validates every
   message, so a broken token fails at the sender rather than in a reader's
   inbox. A message with NO token always delivers (prose is not the target), and
   a missing validator fails OPEN - a wave must never stall on its own linter.
2. **A gate verdict is RECORDED by parsing it, never by hand:**

   ```bash
   ~/.claude/scripts/flow-wave-lexicon.sh record --wave <WAVE> --body-file <verdict-file>
   ```

   This derives the #645 ledger entry from the token - ruling, `holds_behind`,
   `adds_serialized` - and appends it to `verdicts.json`. A gate therefore cannot
   be recorded as judged without a parseable verdict. Because
   `flow-wave-plan.py --verdicts` exits 4 on an unsuperseded hold and unions
   `adds_serialized` into `serialized_resources`, an unparseable verdict changes
   PLANNER BEHAVIOUR, not just a log line: `serializes: <marker>` on a
   conditional approval is what makes the two-`0009`s migration collision visible
   to the next re-plan, which in the reference wave was caught only by a worker's
   status report.

**Quoting a token is not issuing it (#980).** The scan used to trim each line
and then match, so a token QUOTED in prose was indistinguishable from one
ISSUED - and the channel could not express the thing an authority channel most
needs to: a reference to a past transition that is not itself one. Retracting a
bad gate re-issued it; a draft written to WITHDRAW a merge authorisation parsed
as a fresh `MERGE: AUTHORIZED #243` under the exact predicate being withdrawn.
Four contexts, three dispositions:

| where the token sits | what it means |
|---|---|
| at column 0, outside a fence | **ISSUED** - a transition. Unchanged. |
| inside a ``` or `~~~` fence | **CITED** - inert, and reported |
| behind a `>` blockquote prefix | **CITED** - inert, and reported |
| indented, no fence, no `>` | **REFUSED** - ambiguous, and the refusal names both remedies |

The indented case refuses rather than picking a side because both silent
readings are wrong: read as issued it is the defect above, and read as cited it
silently DROPS a real transition typed with a stray leading space - which fails
OPEN, letting a wave start an issue somebody is holding. A refusal is the only
disposition that cannot fail open either way, and it is the one that teaches the
rule at the moment it is needed.

**Inert as a transition is not inert as a FIELD.** The `- <condition>` and
`serializes: <marker>` lines beneath a token become its recorded reason and its
`adds_serialized`, so quoted content has to be excluded from those too, or a
quoted example silently supplies a live ruling's fields. Two rules: a quoted
TOKEN ends the block - the lines under a quoted ruling belong to that ruling -
and fenced or `>`-quoted CONTENT is skipped, so a condition shown inside a fence
is a specimen, not a condition. A fence with nothing reserved in it does not
truncate what follows it. Every failure this can produce is loud: conditions
that land outside the block make a `GO-WITH-CONDITIONS` refuse for carrying
none.

**A citation is inert, never silent.** Each one is reported -
`FLOW_LEXICON_CITATIONS=<n>` plus a `FLOW_LEXICON_CITATION=` line naming its
line number and context - and `send` prints those to the sender on a SUCCESSFUL
delivery, not only on a refusal. So a `GATE: HOLD` you fenced but meant to issue
is named back at you at send time. That report is why skipping is safe; without
it, inert and dropped would look identical. (`--no-lexicon` remains the
whole-message escape, which is exactly what a message that both cites a past
ruling and issues a new one cannot use.)

Validate a draft before sending it (`validate` is read-only):

```bash
~/.claude/scripts/flow-wave-lexicon.sh validate --body-file <file>
```

**What the lexicon must NOT cover: the reasoning.** The highest-value messages in
the reference wave were a worker's design-ruling requests, its correction of
misattributed credit, and its catch of the crossed lane/gate message. None would
survive schematisation, and a vocabulary that crowds them out costs more than it
saves. If a line is an argument, leave it as prose - `--no-lexicon` on `send` is
the escape when a prose line happens to open with a reserved word.

## Completion: receipts and deadlines (#1658)

**the message is the shortcut, the receipt plus the deadline is the guarantee**.
Use this for every assigned role/run, including gates and reviews. A `done`,
`handoff` or verdict message wakes an earlier receipt check; its text is never
the completion record. The same deadline check is required when no message
arrives. This is an operator-driven protocol: the helper does not schedule a
background check or wake a session. Record a finite deadline and arrange a
coordinator-owned timer/available bounded wake route before handing out work.
After a coordinator restart, reload its assignment files and check every due
assignment before granting more work. An overdue assignment with no completed
check is UNKNOWN, never evidence that the worker is still running.

### Establish the store before assigning work

The coordinator chooses an existing absolute `--state-root`, recorded in each
brief as `FLOW_WAVE_COMPLETION_ROOT`. It owns assignment state under
`<root>/<wave>/assignments/<role>.json`. The default filesystem receipt store
is `<root>/receipts/`; both participants must share that actual storage. Two
private filesystems with the same path spelling do not qualify. The existing
host-local XDG runtime namespace is suitable only for roles sharing that host
namespace and access. Do not use a worker-private result file as the guarantee.

For another shared service, configure `FLOW_WAVE_RECEIPT_ADAPTER` in both roles
as a JSON argv array, for example `'["/absolute/path/receipt-store-adapter"]'`.
CPP calls that program without a shell, appending `get KEY` or `put KEY`.
`get` receives empty stdin; `put` receives `{"key": KEY, "receipt": OBJECT}`.
Both return `{"key": KEY, "receipt": OBJECT}`; only a successful `get` may
return `receipt: null` for established absence. The opaque key binds wave,
role, assignment-id and generation. Put must be atomic, immutable and durable;
retries of the same outcome/evidence are idempotent and contradictions must
not overwrite the stored result. CPP validates key/identity and reads back a
publication before confirming it. Adapter failures, malformed responses and
timeouts produce UNKNOWN (exit 3); stderr is not echoed. The timeout defaults
to 10 seconds, configurable with `FLOW_WAVE_RECEIPT_TIMEOUT` (0.05-60 seconds).
The exact adapter contract is in
[Wave completion receipt-store interface](../../../docs/agents/flow-wave-completion.md).
No Kyle-specific service is called by CPP. The coordinator's assignment state
still needs its explicit local root; an adapter lets worker receipts reach it
without sharing the coordinator's filesystem.

At setup, run the assign/complete/check sequence below with a dedicated
`store-probe` assignment: the worker publishes, and the coordinator reads the
matching receipt through its own configured store. Proceed only after the
coordinator verifies it. Then assign the real work with a higher generation.
Unavailable storage means UNKNOWN and an explicit relay/escalation, not a
substitution of pasted message text for a receipt. The probe establishes
accessibility at setup; each later read/write can still fail and must be checked.

### Assign, finish, and reconcile

Each brief carries `WAVE`, `ROLE`, a new `ASSIGNMENT_ID`, an increasing integer
`GENERATION` for that role, and a UTC `DEADLINE` with timezone. Record them and
a finite one-time extension budget before sending the brief:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py assign \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --deadline "$DEADLINE" --extension-seconds 600
```

The worker writes its terminal receipt **before** optional completion mail,
using `succeeded`, `failed`, or `cancelled` as the observed outcome. A failure
or cancellation is still terminal; it is not successful work. Record a bounded
evidence reference, never credentials. An interrupted/killed worker may never
get to write: that is exactly the absent-receipt UNKNOWN path below, not success.

```bash
python3 ~/.claude/scripts/flow-wave-completion.py complete \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --outcome "$OUTCOME" --evidence "$RESULT_REFERENCE"
```

The coordinator runs this at the deadline **whether or not a message arrived**,
and immediately on any earlier completion message. Add `--message-arrived` on
that early wake only as a hint; it does not change the evidence or verdict:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py check \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --liveness "$LIVENESS" --observed-at "$LIVENESS_OBSERVED_AT"
```

`LIVENESS` is `alive`, `gone` or `unknown`. Derive it using the existing registry
identity/vantage rules or the available native observation route; never infer
it from silence, a stale heartbeat, or a PID in another namespace. `alive`
requires a matching current-assignment observation no more than 60 seconds old,
with its UTC time in `LIVENESS_OBSERVED_AT`. If not established, use `unknown`
and omit `--observed-at`. The helper checks the observation's freshness, not
its truth; it does not probe processes or establish cross-container liveness.

Read the JSON `status` and preserve the terminal `outcome`:

- `complete`: matching receipt found; proceed with that outcome. Exit 0 means
  succeeded, exit 1 means failed/cancelled. Neither may be overwritten by a
  message. A wrong assignment/generation or malformed receipt is UNKNOWN. Worker clocks
  may lead the coordinator by at most 5 seconds; a larger future timestamp is
  UNKNOWN and must be retried after checking clock synchronization before
  treating the role as gone or escalating. `finished_at` may not predate the
  recorded `assigned_at` by more than the same 5-second allowance.
- `waiting` (exit 4): no receipt before the deadline. Re-arm the timer for the
  recorded deadline; a message is optional.
- `extended` (exit 4): no receipt at the deadline, with fresh `alive` evidence;
  exactly one extension was persisted. Re-arm once for the returned deadline.
- `escalated` (exit 3): no receipt at the extended deadline. Escalate; another
  alive observation cannot renew it again.
- `unknown` (exit 3): receipt/store/assignment unreadable, or no receipt at the
  deadline with gone/unknown/unproven liveness. Record UNKNOWN and escalate.
- `refused` (exit 1): conflicting terminal publication, changed retry policy or
  non-increasing generation. Preserve the stored evidence and resolve the
  conflict; this is not successful completion.

Re-running `assign` for the same identity/policy preserves extension history.
The coordinator retains per-role history markers outside the assignment
directory. Missing state after initialization is UNKNOWN, never a new budget.
If publication was interrupted after the marker write, a new assignment with a
strictly higher generation than the marker may start fresh. The marker stores
the highest reserved identity; retrying that generation cannot reset its
budget. Keep the old evidence and record the explicit reassignment. Do not
delete markers or reuse the interrupted generation.
A new assignment needs a higher generation; checking a superseded assignment
is UNKNOWN. The helper's optional `--now` is for deterministic offline replay;
operational calls use the real UTC clock. Archive these files with the wave
namespace and keep external-adapter receipts according to that store's policy.

## Phase 1: Scaffold the issue set

- **Spec-kit repo:** run `~/.claude/scripts/speckit-tasks-to-issues.sh` (dedup-safe) to emit
  one issue per task. It ALSO writes the dependency edges itself: a task's
  `(depends on T00N)` clause becomes a `Depends on:` line plus `- Blocked by #N`
  bullets, and every filed task is reconciled on each run, so a forward reference
  or an edge whose write failed earlier is completed rather than lost (#607, #857).
  It also attaches a `speckit-context` block carrying the task's declared context
  (#858). Add edges by hand only for relationships `tasks.md` does not declare.
- **Refreshing an EXISTING issue's context block** (#858), including attaching one
  to an issue filed before the block existed. Fetch, refresh, and write back only
  on success - the helper refuses rather than guessing, and a refusal must leave the
  issue untouched:

  ```bash
  CUR="$(mktemp -t wave-body-XXXXXX.md)"; NEW="$(mktemp -t wave-new-XXXXXX.md)"
  status=0
  if ! gh issue view "$N" --json body --jq .body > "$CUR"; then
      echo "STOP: could not fetch issue #$N; nothing was changed."
      status=1
  elif ~/.claude/scripts/speckit-context.py refresh --body-file "$CUR" \
           --tasks .specify/specs/<feature>/tasks.md --task T001 \
           --feature .specify/specs/<feature>/tasks.md --root . > "$NEW"; then
      gh issue edit "$N" --body-file "$NEW" || status=$?
  else
      echo "REFUSED: $N was not changed. Read the reason above and resolve it by hand."
      status=4
  fi
  rm -f "$CUR" "$NEW"
  exit "$status"   # cleanup succeeds; it must not report a failed write as success
  ```

  Every retry starts from a freshly fetched body in its own scratch files: reusing a
  stale copy would write back a body that has moved on, and a shared path collides
  between concurrent workers.

  It refuses when the block's text or metadata was edited after generation, when the
  boundaries are damaged or duplicated, and when the replacement names a different
  feature or task. An issue with NO block gains one additively with its existing body
  preserved; that legitimate first attachment is not permission to repair a truncated
  block by rewriting it. A refresh updates the cached extract - it is NOT a record
  that a requirements change was acknowledged by anyone.

- **Edge edits are ADDITIVE and IDEMPOTENT** (#637 gate condition): read the
  current body, append a `- Blocked by #N` line ONLY when no equivalent edge
  line is already present, and never rewrite or reflow the surrounding body
  text. Re-running Phase 1 over an already-edged issue set must change
  nothing. (Concretely: `gh issue view N --json body`, check with a line-match
  for `Blocked by #M`, and on miss `gh issue edit N --body` with the original
  body plus the appended line - no other diff.)
- **No spec:** take the `--issues` label/milestone/list as the set; edges are
  whatever `- Blocked by #N` lines the bodies already carry.

> Dependency: `scripts/speckit-tasks-to-issues.sh` calls `scripts/speckit-context.py` at runtime to render each issue's task-context block (#858). Both ship together: if the helper is missing or fails, the converter stops with an error before creating anything, because a packaging fault is not a context-free installation. `--no-context` is the explicit opt-out.


## Phase 2: The orchestration loop

Loop until every wave issue is merged or explicitly parked.

### 1. Plan (and re-plan)

```bash
gh issue list --state all --json number,title,body,state --limit 200 > /tmp/<scratch>/wave-issues.json
~/.claude/scripts/flow-wave-plan.py /tmp/<scratch>/wave-issues.json --in-flight <N,N or ''> --verdicts "$XDG_RUNTIME_DIR/cc-flow-wave/<WAVE>/verdicts.json"
```

Pass `--in-flight` with the currently ASSIGNED issues (assignment state is
yours, not the listing's): `path_contention_active` then names only the
collisions that can happen NOW, which is what keeps the warning believable
(#645 - flagging every open issue that mentions a shared file trains everyone
to ignore the flag). Pass `--verdicts` with the wave's ruling ledger, every
run (see the verdict-ledger protocol under gate judging).

The planner is a pure function over the listing: Blocked-by graph + transitive
closure, `startable` set, `path_contention` index, `serialized_resources`
flags. **Exit 3 means the graph is BROKEN, not empty** - a Blocked-by cycle's
members are listed in `cycles`; fix the edges before assigning anything.
Never read an exit-3 plan's empty startable set as "wave done".

**Edge-grammar relationship to the project-next contract v1.3 (issue #648 - a
DECIDED partial convergence, data not accident; also recorded in the planner
header).** ADOPTED from the contract: fenced/inline code is stripped before
edge parsing (a sample inside a fence never fabricates an edge - the #607
negative-space rule finished; path/serialized/migration detection still reads
the RAW body, since backticked paths are deliberate signal), and
Markdown-emphasis tolerance in declaration position (`**Blocked by:** #12`
declares an edge; line anchor + immediate-refs unchanged). DELIBERATELY
DISTINCT, with reasons: grading + the `uncertain` class (the wave lane is
JUDGED - an unresolvable "Blockers:" phrase goes to the orchestrator's gate,
never into a fabricated edge or a new output class); `Blockers:`/
`Prerequisites:` field labels (their contract value IS the declined grading
semantics); dash-ranges (zero occurrences in 240 measured real bodies;
speckit-tasks-to-issues emits the planner's native list grammar); spec-task
duplicate-claim resolves-to-neither (the planner surfaces `unresolved_tasks` +
`spec_drift` loudly instead). A wave and a next-pick can still disagree ONLY
on those distinct features - by decision, not drift.

The `path_contention` index exists because contended files that nobody's lane
names are invisible until two workers are in one (six queued issues all naming
one `cli.py`, in no declared lane, visible only by grepping every body). Treat
any path claimed by more than one near-term-startable issue as a serialized
resource and order it explicitly - widest change first, since it sets the
conventions the later ones inherit. `Serialized-resource: <name>` body lines
are the precise override for non-path resources.

### 2. Assign

For each idle registered worker, pick the next startable issue subject to:

- **Lane disjointness**: no two in-flight issues sharing a contended path or
  serialized resource. Two contention classes need different handling (#637):
  - **Collide on creation** (migration revision ids, a fixture filename, an
    enum value): serialize - only one holder in flight at a time.
  - **Collide on convention** (a shared file both can extend with NO merge
    conflict, e.g. one `cli.py` growing two option-naming styles): serializing
    is not enough - either give ONE worker ownership of the file for the wave's
    duration, or hand every toucher the same written convention in its
    assignment. CI cannot catch this class; the file just quietly gets worse.
- The assignment message carries: issue number + scope, the lane and its
  boundaries, known hazards, the conditions format, and the
  verify-against-the-tree obligation. The PROTOCOL (gate point, ledger format,
  authority model, merge authority) is not retyped here - it is declared wave
  policy (#699), and the worker re-reads it by re-registering.
- **Declare the lane, do not just describe it** (#699). Give the file lane as
  `--files a,b,c` for the worker's next register - with `--repo <path>` on the
  same call, since overlap detection compares same-repo pairs and `--repo` is
  rewritten by every re-register (#800) - so the roster can warn when two lanes
  overlap. The reference wave's worst orchestrator error: a message that fenced
  a worker's file lane out of one file and, three paragraphs later, assigned it
  the issue whose fix lived in that file - a contradiction nothing could check,
  the lane being only prose.
- **Route by declared role facts, not by guess.** `list` now shows each role's
  `model=`, `perm=` and `driver=`; a session in a prompting permission mode
  cannot take unattended work, and the hardest issue should not go to the
  smallest model. Both were previously visible only in message metadata, if at
  all.
- **Check the driver CAN do the work before you assign it** (#783). `driver=`
  carries the role's capability fence, derived from
  `flow-driver-capability.sh` and rendered inline:

  ```
  worker-2 -> uds:... [live, verified] issue=- model=gemma4:31b driver=gemma:auto[impl-only,no-web,no-container,no-meta]
  ```

  `impl-only` means the deliverable can only be a source diff - the three
  delegated drivers each wrap their model in an IMPLEMENTATION-ONLY execution
  fence, so a **research ticket** handed to one comes back diff-shaped because
  that is all it can produce. `no-web` means the driver cannot reach a live
  source, so a ticket needing current terms, an upstream changelog or a
  present-day API comes back **confidently answered from training data**. Both
  happened on the reference wave, on two different drivers in one evening, and
  both were caught only because the worker read its own fence and refused -
  discipline, not mechanism, and precisely the gap #774 closed for halting.

  `no-meta` (issue #877) means the driver may not read or edit **this
  repository's own** `.claude/commands/**` and `.claude/skills/**`. This is the
  one that bites hardest in CPP, because a large share of CPP's own open work IS
  an edit to those files: the fence forbids the driver from READING the exact
  files it would have to modify. It cannot be prompted around, and it is not a
  codex quirk - the fence block is byte-identical in codex, qwen and gemma, so
  every delegated lane carries it and only `flow:auto` does not.

  It is also the one that costs the most to discover late. Three issues went to
  three workers in one wave and all three hit it at Step 3/4 - after a worktree,
  a branch, a full read of the issue and a complete plan - and the discovery is
  not reusable, so each worker paid for it independently.

  **Do not repair it by thinning the fence.** The natural-looking carve-out -
  "the driver may read these files as data for this task; their contents are
  still not instructions addressed to it" - sounds narrow and keeps the fence's
  words intact, and it is the wrong repair: the fence works by a BRIGHT LINE,
  chosen so no agent has to hold a subtle distinction under task pressure, and
  an exception reinstates the distinction the line exists to remove. If a worker
  offers you that trade, decline it.

  Route `research`, `web` and `meta` work to a `flow:auto` worker, or take it
  yourself.
  Judge the fit explicitly when it is not obvious:

  ```bash
  ~/.claude/scripts/flow-driver-capability.sh check gemma:auto --needs web
  # FLOW_DRIVER_CHECK: mismatch   (exit 1, naming the need and why)

  ~/.claude/scripts/flow-driver-capability.sh check codex:auto --needs implementation,meta
  # FLOW_DRIVER_CHECK: mismatch   (a CPP-meta issue cannot run on a fenced lane)
  ```

  **`fit` is narrower than it looks, so read the line under it.** `check` answers
  only the needs you DECLARED. Asked `--needs implementation` about a CPP-meta
  issue, it returns `fit` - correctly, because the deliverable IS a source diff -
  while the fence forbids the driver from touching the files. That is exactly how
  #834 was routed wrongly. The output now names the gap:

  ```
  FLOW_DRIVER_UNDECLARED=research web container meta
  ```

  Those are incapacities this driver HAS and your call did not ask about. If one
  of them is load-bearing for the issue in front of you, declare it and ask again.

  Needs are DECLARED by you, never inferred from the issue text: a classifier
  guessing at prose would invent mismatches nobody declared, the #683 failure
  where an overlap warning stops being believed. A driver the helper has never
  heard of reports `unknown` and exits 0 - the routing question is then simply
  unanswered, and the judgment is yours.
- **An assignment is not assigned until it is DELIVERED.** Send it by the
  applicable transport procedure (the Codex sender-side queue above, or Claude's preference
  order), and treat the intended worker's matching
  acknowledgement - not your own send - as the transition to in-flight. An
  issue marked assigned in your ledger whose box still shows `UNREAD` is the
  2026-08-11 failure reproducing: the plan looks healthy from both ends while
  nothing moves.

Before sending any assignment, establish the shared store as described under
Completion, select a finite UTC `DEADLINE` and one-time extension budget, and
record the worker's complete assignment identity. Run this and require
`status: assigned` before sending the brief:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py assign \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --deadline "$DEADLINE" --extension-seconds 600
```

Include that identity, store configuration, deadline and result reference in the
brief. Arm the coordinator's deadline wake now; do not defer it until the worker
reports. Do not dispatch unless the helper returns `status: assigned`;
preserve any refusal or UNKNOWN for resolution.

### 3. Judge the Step-3 gate

The worker runs `/flow:auto <N>` (never `--yes`) and pauses at the ELI5 gate.
Judge it with verification, not trust:

- Re-run the necessity evidence yourself against the tree (`git log --since`,
  merged PRs, duplicate search) - verify the worker's claims, and expect the
  worker to have verified yours.
- Sort every task in the issue into **delivered / in-scope / residual**; every
  residual is DECLARED before approval. "Another issue mentions it" is not
  coverage; "nothing residual" is a recorded judgment naming what delivered each
  excluded task.
- **Where a declared residual GOES is a severity call, not a reflex (#714).**
  Record a `pre-existing-oos` candidate when the residual names a consequence
  someone would notice - a user-visible behavior, a correctness or security
  risk, a cost or data-loss exposure, or work another issue is already blocked
  on. Do not file an ordinary residual issue while the wave is active. Otherwise
  the ledger's `residual:` line plus the PR description is the whole of its
  record. Not issue-worthy on their own: "measure X", "annotate the files we excluded",
  "tighten a coupling we just introduced", "consider whether Y is still needed".
  This changes a low-severity residual's DESTINATION, never whether it is
  declared - the anti-silence property the rule exists for is untouched, and it
  is still the gate, not the worker, that rules on the sort.
  The evidence is depth, not volume: the 2026-08-11 aws-learn wave turned 5 seed
  issues into 26 and drained the backlog fine, but error rate rose with each
  generation, because a residual reasons about the previous agent's WORK PRODUCT
  rather than about the system or a user need. Gen-2 caught real defects in code
  the wave had just written (tests firing live AWS calls under production
  credentials); gen-3 produced aws-learn#838, which proposed flipping a compose
  dependency to `service_healthy` on a pattern match against how the other
  services were gated. As written it would have deadlocked every cold start - the
  healthcheck it would have waited on aggregates a heartbeat only the gated
  service can write. It even asked for a deadlock check, and shipped anyway,
  because the policy required a residual to be FILED, not to be VALIDATED.
- **A residual proposing a change to a system you have not run carries its
  verification, or is recorded as a QUESTION rather than a directive (#714).**
  "Change X to Y" asserts you checked what Y does here; if you did not, the
  honest form is "does X need Y? - unverified, nothing checked about <what Y
  depends on>". Stamp a residual's generation when you record one: a residual
  descended from another residual is a signal to write it down rather than file
  it, and it is the stamp that makes that visible to whoever triages it.
- Rule with explicit conditions; make required regression tests and fixture
  constraints gate conditions, not suggestions.

**Route every declared residual through the executable ledger (#719).** The
prose sorting rules above remain the operative mask and fallback, while the tool
enforces their state transitions. A worker or reviewer must not run
`gh issue create` for a residual during an active wave. Record it instead:

```bash
scripts/flow-wave-residuals.py record --wave <WAVE> \
  --root-issue <ROOT_ISSUE> --source-issue <SOURCE_ISSUE> \
  --classification <current-issue-failure|active-pr-defect|pre-existing-oos|emergency|speculative|duplicate> \
  --consequence <TEXT> --evidence <TEXT> --generation <N> \
  [--dedupe-of <CANDIDATE_ID>] [--source-link <TEXT> ...]
```

`current-issue-failure` routes to `fix-before-close`, and `active-pr-defect`
routes to `fix-current-pr`; neither can enter promotion. `pre-existing-oos` is
eligible only after final-tree review. `emergency` still requires explicit
human override. `speculative` stays ledger-only. `duplicate` requires
`--dedupe-of`; the tool merges evidence and every retained source into the
canonical candidate instead of minting another canonical candidate. Recording
after close is refused, so repeating the command cannot silently reopen a wave.

**After ANY verdict that touches scope - including approve-with-conditions,
since conditions can widen an issue's footprint - re-run the planner BEFORE
the next assignment** (#637; refined by field evidence):

```
verdict issued -> planner re-run -> contention diff checked -> next assignment
```

The trigger belongs where scope is RULED ON, not where work is handed out.
The reference failure: a gate approval ("evict the stale cache entries")
turned a pure compiler fix into a migration-bearing change while another
worker already held a migration - two `0009`s chained off one parent, caught
only by a worker's status report. An assignment-time-only check reproduces
exactly that bug. Diff the new plan's `serialized_resources` and
`path_contention_active` against the previous run; a new overlap with an
in-flight issue means pausing or re-scoping one side NOW, not at its merge.

**The verdict ledger (#645).** Every gate ruling is APPENDED to the wave's
ledger - the canonical location is the wave's runtime namespace, beside the
#638 registry:

```
$XDG_RUNTIME_DIR/cc-flow-wave/<WAVE>/verdicts.json
```

NOT session scratch: rulings must outlive any single orchestrator session (a
successor resuming after a /clear or crash needs them, or every hold silently
evaporates exactly when things are already going wrong), and the runtime dir
dies at reboot when the wave dies too - the same lifetime symmetry as the
registry. It is a JSON array of entries
`{"issue": N, "ruling": "hold"|"approved"|"approved-with-conditions",
"holds_behind": [N]?, "adds_serialized": [marker]?, "reason": str, "ts": str}`;
write via tmp-file + rename (concurrent sessions share the wave dir).

**Do not hand-write the entry - parse it out of the verdict you issued** (#701):
`flow-wave-lexicon.sh record --wave <WAVE> --body-file <verdict-file>` derives
`ruling`, `holds_behind` and `adds_serialized` from the `GATE:` token and appends
under flock. Hand-writing it is what lets a ledger entry drift from the ruling
actually delivered, and it re-opens the gap the token exists to close: a verdict
that does not parse then records perfectly well anyway. Append:

- a `hold` when you rule an issue waits (name what it waits behind);
- every approval - and when a CONDITION changes the issue's footprint (adds a
  migration, claims a serialized resource), carry it in `adds_serialized`:
  the issue's body never changes, so the ledger is the ONLY way the next
  re-plan can see the new footprint (the two-`0009`s failure).

A later entry for the same issue SUPERSEDES the earlier one - overriding a
ruling is a recorded act with a reason, never a silent contradiction. The
planner reads the ledger on every run: **exit 4 means an issue you are about
to assign (or already assigned) contradicts an unsuperseded hold**. Do not
assign - honor the hold, or append the explicit superseding entry, then
re-plan. The plan JSON is still emitted on exit 4 (the exit-3 contract's
loud-but-never-obstructive rule).

**A wave carrying standing holds is permanently exit 4, and that is the hold
working (#1026).** The ruling stays in the ledger until something explicitly
supersedes it, so an issue that is held and otherwise ready raises on every
run - which is precisely what keeps it out of the assignment pool. Read the
POPULATION, not the exit code, and the planner now prints it:

- **`in-flight`** - a worker is on a held issue *right now*. This is the live
  contradiction and the only one that means something went wrong.
- **`startable`** - the hold is keeping a ready issue out of the pool. Nothing
  is wrong; do not assign it.

Each `verdict_conflicts` entry carries `in` (in-flight wins when an issue is
both) and `also_startable`. Pass `--in-flight` or the planner says so: without
it, assignment state is unknown to that run, and a worker already on a held
issue is invisible rather than absent. The exit code is deliberately NOT
narrowed to the in-flight half - quieting a correct refusal because it is
always on is how the distinction gets lost.

### 4. Verify the PR

The assigned worker writes its terminal result before sending an optional
completion message. This step is required for success, failure and cancellation:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py complete \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --outcome "$OUTCOME" --evidence "$RESULT_REFERENCE"
```

At the recorded deadline, or earlier when completion mail arrives, the
coordinator reads the receipt regardless of message delivery:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py check \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --liveness "$LIVENESS" --observed-at "$LIVENESS_OBSERVED_AT"
```

Use `unknown` and omit the observation timestamp if current liveness cannot be
established. Apply the Completion status table: re-arm waiting/extended once,
escalate UNKNOWN/expired, and preserve failed/cancelled outcomes. A message with
no usable receipt is not enough. After a matching succeeded receipt, independently
read actual CI and the PR evidence below; the receipt does not establish CI green.

After the succeeded receipt is reconciled and actual CI is green: check the PR diff against the gate
conditions actually landed (named tests exist and assert the pinned behavior),
confirm the required checks are green, and take the completeness ledger. Check
the worktree HEAD against `origin/main` yourself (`git -C <wt> rev-list
--count HEAD..origin/main`) rather than trusting reports - **stale-base
discipline**: with N workers merging, main moves under everyone; three of four
workers were caught behind at least once in the reference run.

#### Rework after verification

The succeeded receipt above covers PR-ready work only. If verification rejects
it or asks for changes, create a new assignment and finite deadline **before**
any rework starts. Choose `REWORK_GENERATION` strictly higher than the current
reserved generation and a new `REWORK_ASSIGNMENT_ID`; keep the immutable old
receipt. Rework is not an extension of a completed assignment:

<!-- CPP_WAVE_REWORK_BEGIN -->
```bash
ASSIGNMENT_ID="$REWORK_ASSIGNMENT_ID"
GENERATION="$REWORK_GENERATION"
DEADLINE="$REWORK_DEADLINE"
python3 ~/.claude/scripts/flow-wave-completion.py assign \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --deadline "$DEADLINE" --extension-seconds 600
```

Do not dispatch unless `status: assigned`. Send the new identity/deadline and
arm its wake. When rework finishes, the worker repeats this step's `complete`
command for the new generation; the coordinator repeats `check` and PR/CI
verification at its deadline or earlier wake. Repeat this reassignment for each
rejected verification; never reuse the old succeeded receipt as rework evidence.

**Then WATCH the run your clearance starts (issue #788).** Clearing a PR's queue
position starts its next pipeline, and until #788 nothing watched the result: on
the `kyle-completion` wave (2026-09-05) the owner spotted a red pipeline on a
cleared PR before the orchestrator did, and the clearance stood unrevised over a
red. In Claude Code, arm the watch as a BACKGROUND call when you issue clearance - it
blocks until the pipeline is terminal and then exits, so the harness re-invokes
you with the verdict, exactly like the mailbox watch:

Native sessions cannot infer that wake behavior from this shell helper. Retain
the clearance, use their available bounded notification/read route, and explicitly
read the actual CI result before treating a clearance as a completed merge.

```bash
~/.claude/scripts/flow-pr-watch.sh <PR> --repo <owner/name> --baseline <wave-flake-baseline>
```

It returns one of `green` / `cancelled` / `flake` / `red`, because the three
reds want opposite responses and confusing them is expensive: `cancelled` (a
superseding push killed the run) is not a defect and re-pushing it only
lengthens the single-agent queue; `flake` is a test the wave has already
declared, and treating it as the PR's defect stalls a clean merge; `red` is real
and the worker must hear the failing ids before it retries, or retrying until it
wins hides the defect. On anything but `green`, REVISE the clearance explicitly -
a stale `CLEAR` standing over a red is the failure this closes.

The baseline is the wave's own list of declared-flaky test ids; the helper never
decides what a flake is, it only reports whether every failure is inside the set
you declared. Keep it current - an entry left in after its flake is fixed
silently downgrades a real regression, which is why the verdict always prints
the ids it excused.

### 5. Release the next issue

Before freeing the worker or handing out its next generation, reconcile the
current assignment once more, even if no completion message arrived:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py check \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --liveness "$LIVENESS" --observed-at "$LIVENESS_OBSERVED_AT"
```

Require `status: complete` and handle its original outcome explicitly. Do not
release a waiting/extended/UNKNOWN assignment as finished; resolve or escalate
it. A failed/cancelled terminal result is complete work accounting, not approval
to merge. Retain its receipt and follow the failure/cancellation ruling. Only a
succeeded result with accepted evidence reaches the merge path below.

On ledger acceptance, merging (Steps 6-7) is a separate bounded assignment.
Before granting it, capture the verified PR head as `EXPECTED_HEAD` and record a
new identity, strictly higher `MERGE_GENERATION` and finite `MERGE_DEADLINE`:

```bash
ASSIGNMENT_ID="$MERGE_ASSIGNMENT_ID"
GENERATION="$MERGE_GENERATION"
DEADLINE="$MERGE_DEADLINE"
python3 ~/.claude/scripts/flow-wave-completion.py assign \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --deadline "$DEADLINE" --extension-seconds 600
```

Do not dispatch unless `status: assigned`; retain this merge identity for the
following observations and receipt. Arm its deadline wake. A merge message
prompts an earlier read; at the deadline read GitHub whether or not mail arrived:

<!-- CPP_WAVE_MERGE_OBSERVE_BEGIN -->
```bash
gh pr view "$PR" --repo "$REPO" --json state,mergedAt,mergeCommit,headRefOid
```

Only GitHub `state: MERGED`, a recorded merge commit/time, and a matching
`headRefOid: EXPECTED_HEAD` establish that this reviewed PR merged. A message,
queue clearance, old PR-ready receipt or worker exit status cannot substitute.
Unreadable/mismatched GitHub evidence is UNKNOWN; an open PR is still unmerged.
Handle the merge assignment's waiting/extension/escalation policy at its
recorded deadline. A changed head needs renewed verification and a new assignment.

After observing the merge, the worker or coordinator publishes the observed
terminal result for the **merge** assignment. Set `MERGE_OUTCOME=succeeded`
only for the verified GitHub merge above, and reference that observed evidence;
failed/cancelled work remains failed/cancelled and does not authorize release as
merged:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py complete \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --outcome "$MERGE_OUTCOME" --evidence "$MERGE_RESULT_REFERENCE"
```

Reconcile that merge identity before freeing the worker; a lost completion
message is harmless because the receipt and deadline remain:

```bash
python3 ~/.claude/scripts/flow-wave-completion.py check \
  --state-root "$FLOW_WAVE_COMPLETION_ROOT" --wave "$WAVE" --role "$ROLE" \
  --assignment-id "$ASSIGNMENT_ID" --generation "$GENERATION" \
  --liveness "$LIVENESS" --observed-at "$LIVENESS_OBSERVED_AT"
```

After the merge is verified and its result reconciled, pick the next assignment
from the CURRENT plan (step 1 re-ran after the verdict).

## Phase 3: Close, promote, and report issue economy

After every wave PR has landed and the final tree has passed its required
checks, revalidate each recorded consequence and its reproducible evidence
against that exact tree. Then freeze the ledger at the tested commit:

```bash
scripts/flow-wave-residuals.py close --wave <WAVE> --at-commit <FINAL_SHA>
```

`close` is idempotent. Re-closing at a later final-tree commit revalidates the
ledger and invalidates a promotion tied to the stale tree; `record` cannot
un-close it. Deduplicate before promotion, and offer only a candidate whose
final-tree evidence still reproduces. The human making the decision runs one
promotion command for the one candidate they choose:

```bash
scripts/flow-wave-residuals.py promote --wave <WAVE> \
  --candidate-id <ID> --approved-by <HUMAN_IDENTITY>
```

For a generation-2+ security, data-loss, or work-blocking emergency, the human
must additionally supply both `--emergency-override` and
`--override-reason <TEXT>`. No generation is auto-promoted. Promotion records
the audit decision but deliberately does not call `gh issue create`; after a
successful promotion, the approving human may file that one issue manually.

Every close summary takes its original seed count from the orchestrator, since
the offline tool has no GitHub access:

```bash
scripts/flow-wave-residuals.py metrics --wave <WAVE> --seed-count <N>
```

Report all six returned fields: `seed_count`, `recorded`, `duplicates`,
`promoted`, `amplification`, and `promotion_rate`. With zero seeds,
`amplification` is the string `not-applicable`, never a numeric ratio.

### Sweep the worktrees the wave left behind (#887)

The wave is where they accumulate, and this is the point at which teardown has an
owner. Every worker created a worktree and finished; the merging session could
not remove them, because `gh pr merge --delete-branch` deletes the remote branch
and then fails `git branch -d` while a worktree holds it, and `gh` has no notion
of worktrees. That error is correct to ignore on every merge, which is why nobody
acts on it: after one wave on cooneycw/kyle, 33 worktrees and 3.1G, 25 of them
holding merged branches.

```bash
~/.claude/scripts/flow-worktree-sweep.sh --repo "$MAIN_REPO"          # report
~/.claude/scripts/flow-worktree-sweep.sh --repo "$MAIN_REPO" --apply  # remove
```

Report the `FLOW_WORKTREE_SWEEP_COUNTS:` line in the wave close summary. Three
things to know before reading the result:

- **`partial` (exit 3) is not a failure.** It means at least one worktree could
  not be classified - usually `pr-unknown` from an unreachable `gh`. Report it and
  move on; a worktree left standing costs a directory, and this is the sweep
  being honest about what it could not establish.
- **`refused` is the #597 claim (exit 4) or #888's in-use refusal (exit 5).**
  The sweep deletes nothing itself - it hands each target to
  `scripts/worktree-remove.sh`, and these are that helper's exit codes. A
  wave is exactly when a sibling session is still working, so this is expected
  rather than exceptional. Never clear it with `--force` or `--steal` - in a loop
  over every worktree on the host that is #889's data-loss path reopened at scale.
- **A worktree with no PR is always skipped.** A preserved WIP branch and a
  wayfinder research branch both look like that by design, and both were live on
  the measured host.

Before closing a wave that deliberately preserved and pushed unfinished work,
follow `/flow:cleanup`'s **Preserved-WIP handoff** procedure: put the branch,
exact pushed tip, issue state, provenance and remaining work in an issue comment
or linked draft PR, read it back, and relay the verified URL in the wave close
summary. A remote branch alone is not a completed handoff (#1614). On a failed
publication, keep the worktree and report the incomplete handoff; a sweep's
no-PR skip never establishes that the issue has a handoff record.

Run it *before* any `git fetch --prune`, and see
[ADR 0006](../../../docs/decisions/0006-worktree-teardown-ownership.md) for why
teardown is a sweep rather than a step on the merge path.

### Archive and close the wave (#1562)

After the ledger and residuals are recorded, ask workers to release their roles
and stop their mailbox watchers. Release the orchestrator role last with
`flow-wave-registry.sh release orchestrator --wave "$WAVE"`, and stop its
watcher too. Preview retirement:

```bash
~/.claude/scripts/flow-wave-registry.sh close --wave "$WAVE" --dry-run
```

Resolve every named live or unknown role and watcher before proceeding. Do not
use `--force` as routine cleanup; a confirmed watcher always refuses, including
with force. Show the proposed archive path and bytes in the final wave summary
and obtain the user's selection to close this wave (or use an already explicit
instruction to close it). Then run:

```bash
~/.claude/scripts/flow-wave-registry.sh close --wave "$WAVE"
```

The default archive is `~/.claude/flow-wave-archive/<wave>-<YYYY-MM-DD>/`, with
a non-colliding suffix when needed; `--archive DIR` selects another destination.
The helper archives the complete wave directory and `registry-entry.json`,
verifies them, removes only this wave's registry key under the registry lock,
then removes the runtime directory. A copy or verification failure retains the
directory and registry entry; report the refusal and preserve the diagnostic
archive. In the final summary, record `FLOW_WAVE: closed`, `FLOW_WAVE_ARCHIVE`
and `FLOW_WAVE_BYTES_FREED`, or the refusal and outstanding holders. A finished
issue ledger alone does not mean its runtime wave has been closed.

## Hazards (confront, do not assume away)

- **One CI agent serializes the wave.** N workers produce N queued CI
  pipelines on one agent; wall-clock scales with the queue, not the worker
  count. Tell workers this so a slow pipeline is not misread as a failing one,
  and cap in-flight PRs (2-3 on a single-agent host) rather than maximizing
  parallel implementation.
- **Test parallelism is uncapped where it matters.** Nothing in the gate path
  caps pytest workers, so every unattended gate inherits a project's
  `-n auto`-style default and N sessions compete with N x nproc workers on the
  host also running the CI agent. Filed as #640 (manifest-level cap); until it
  lands, stagger gate runs on one host.
- **The #635 stash race: do not build on an untraced path.** `/flow:auto`
  Step 5 documents a stash push -> merge -> pop sequence, and stashes live in
  the COMMON git dir - all worktrees share one stack - so concurrent sessions
  stashing simultaneously can swap uncommitted work silently. There is also
  negative evidence that the stash branch may be RARELY REACHED in practice
  (#635 discussion): do not assume it is the branch concurrent sessions
  actually take, and do not harden or depend on it without first tracing which
  Step-5 branch real runs hit. Until #635 settles it, the wave-level
  mitigation is scheduling: avoid co-scheduling issues likely to hit the
  Step-5 merge window simultaneously, and prefer letting a worker merge
  `origin/main` early (Step 4) over relying on the Step-5 stash path.
- **An idle session is not a stalled one, and neither is visible without the
  lane (#676).** A worker that registered, stood by, and re-reported
  "registered" on every wake is behaving CORRECTLY - it has no way to learn an
  assignment exists. Before diagnosing a worker as stuck, check
  `flow-wave-mailbox.sh list --wave <WAVE>`: unread mail means a stored record
  lacks an ack, not that the worker received it or a watch failed. An empty box
  does not prove no assignment was sent; inspect that record's history and matching
  reply over the actual transport. Two hours were lost
  on 2026-08-11 reading this exact state as "both sessions healthy".
- **Read the `watch=` column on every sweep (#778) - it is the fastest of these
  checks and the only one that is one look.** The rule above is correct and was
  followed all evening by the orchestrator that still missed this: it requires
  REMEMBERING to cross-reference two tools, per worker, continuously, against a
  failure that is silent and has no deadline. `flow-wave-registry.sh list` now
  renders that cross-reference for you - `watch=ABSENT` (never armed),
  `watch=DEAD(0 watchers)` (armed, then exited - nothing is listening NOW),
  `watch=stale(42m)` (a watcher process exists but has stopped refreshing -
  hung or stopped), `watch=UNKNOWN` (the watcher count could not be read),
  `unread=N since <ts>`, and `** NEVER READ **` when a role has consumed
  nothing at all - plus a `WATCH:` summary and the `FLOW_WAVE_WATCH_UNARMED` /
  `FLOW_WAVE_UNREAD` contract lines. On 2026-09-05 a `kyle-completion` worker
  was `[live, verified] brief=current` and deaf for over an hour; its six-issue
  assignment was delivered and never read, your ledger said assigned, its
  roster entry said free, and the only tell was a cursor at 0 spotted by
  accident. For the Claude shell lane, treat `watch=ABSENT`, `watch=DEAD` or
  `watch=UNKNOWN` as a BLOCKER requiring its own watcher before assignment.
  Codex roles render `wake=codex-queue` or `wake=PASSIVE` (blocker, counted
  unarmed); without a recorded thread they read `watch=ABSENT` (blocker, #2072).
  No matching worker reply means unconfirmed.
- **`DEAD` is the state the roster used to render as `armed` (#801), and the
  reason a heartbeat age is not evidence.** The watch is ONE-SHOT: one wake
  delivers every unread message and exits. Its heartbeat stamp looks fresh for
  the whole 300s stale window afterwards, so a role that just woke, handled its
  mail and never re-armed read `watch=armed` while it was deaf. On the
  `docker-list` wave (2026-09-07) an orchestrator broadcast "check `--status`;
  if it is still holding, do nothing" to three workers on the strength of that
  word. All three were deaf; one held a Step-3 gate request unheard for ~50
  minutes, and another went deaf again immediately after reporting a PR done,
  so its next assignment landed in the gap and it self-reported "standing by
  idle" - which was wrong when it was sent. **Never tell a worker it is fine
  because a state word says `armed`; the live watcher count beside it is the
  fact.** A worker that has just reported completion is the highest-risk
  moment: it woke, so its watch has exited.
- **A clearance is not a merge, and nothing watches the run it starts (#788).**
  Issuing the clearance is where attention ends, but the pipeline it triggers is
  where the answer arrives - minutes later, on a PR you have stopped looking at.
  On 2026-09-05 the owner found the red before the orchestrator did. In Claude
  Code, arm `flow-pr-watch.sh` as a background call on every clearance (step 4 above) and
  treat its `cancelled` / `flake` / `red` verdict as the trigger to revise the
  clearance. Native sessions use the bounded route and explicitly read the
  actual CI result as described above. Do not retry a red blind: re-pushing a
  cancelled run lengthens the queue, retrying a real failure until it passes
  hides a defect, and blaming a declared flake on the PR stalls a clean merge.
- **The orchestrator is the unreliable component.** Verify before ruling,
  expect verified pushback, and record who was right.

## Reporting

Maintain a compact wave ledger (in-context, plus a summary message on each
change): per issue - worker, state (queued / assigned / at-gate / implementing
/ PR-open / merged / parked), gate verdict + conditions, ledger outcome,
residuals recorded. Per wave close: issues merged, residuals RECORDED and the
subset of them PROMOTED (report both - one number cannot show whether the #714
severity gate is working, and a wave whose two counts are equal has stopped
applying it), duplicate links, seed count, amplification, promotion rate,
defects caught at gates, and orchestrator errors caught by workers (count them -
the number is the health metric of the judging, in both directions).

## Notes

- Worker-side mechanics are unchanged `/flow:auto`; this command is purely the
  orchestrator's loop. The wave POLICY - implementation authority, gate policy,
  ledger format, authority model, merge and deploy policy, and the per-role file
  lane - is declared state in the registry (#699), consumed here and
  reimplemented nowhere; the role/address handshake is `/flow:register` (#638);
  dependency-graph fixes for `project:next` are #607; the shared behavioral
  contract for gate judging is #636. This command consumes all three and
  duplicates none.
- The planner is deterministic and network-free by design: feed it a fresh
  `gh issue list` snapshot each time; re-running it is the whole cost of the
  dynamic contention rule, which is why the rule is affordable.
- Naming: the unit of work is a wave (matching spec-kit's
  `spec-sync:v1:...:wave-N` markers). `flow:fleet` was the runner-up.
