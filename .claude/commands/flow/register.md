# Flow: Register - Declare This Session's Wave Role

A worker session announces its own role to the wave orchestrator; the
orchestrator records the authoritative return address and addresses the worker
by that address forever after (issue #638, companion to the #637 wave loop).

## Why this exists

Session identity is unresolvable from the orchestrator's side, and the failure
is silent. `ListAgents` prints `projects-xx [ref]` display labels that do NOT
map to assigned roles; guessing misrouted three times in one four-worker wave
(2026-08-10), and those labels MUTATE mid-session - a send that succeeded
against a label failed minutes later after the label silently changed, same
session, same ref (#672). The only address that cannot be gotten wrong is the
one the messaging transport itself stamps on a delivered message: the `from=`
value. Two facts make guessing unrecoverable: GitHub authorship cannot
disambiguate sessions (every worker commits as the same user), and a `/clear`ed
worker cannot vouch for its own history. So identity is DECLARED going forward
and stored outside any session's transcript.

**The address is an OPAQUE, transport-stamped token** (issue #675). The registry
stores whatever the transport put in `from=` and never parses or validates it -
`verify` is a string comparison. `uds:/run/user/<uid>/cc-socks/<pid>.sock` is
one form; a Remote Control lane stamps `bridge:session_<id>`; a future transport
will stamp something else again, and all of them work unchanged. Treat the token
as an identifier to carry, never as a path to interpret. The one genuinely
socket-specific mechanism is SELF-DERIVATION at registration (below), which
guesses this session's own address before any message has been delivered.

## Arguments

- `ROLE` (required for register/get/release/verify): a short role label, e.g.
  `1`, `A`, `orchestrator`
- `--wave <name>`: wave namespace (default `default`) so concurrent waves on
  one host cannot collide
  - Omitting `--wave` is loud (#671): `register`/`get`/`verify` into the
    literal wave `default` without an explicit flag print an advisory stderr
    line (register also names the likely intended wave when exactly one other
    wave has a live orchestrator - suggestion only, never auto-join), and
    `list` appends a `note:` line for live entries parked in other waves, so
    a worker stranded in `default` shows up in the orchestrator's roster view
    instead of requiring a raw-JSON dig. Advisory only - verdicts and exit
    codes are unchanged.
- `--list`: orchestrator side - show the roster instead of registering
- `--release`: leave the wave
- `--force`: take over a role held by a live session (deliberate override only)
- `--socket <addr>`: register an address learned by some means other than
  self-derivation (harness env, user relay) - the manual bootstrap lane for a
  session that cannot derive its own (#672). Always wins over derivation.
  Despite the name it takes ANY transport's address verbatim - `bridge:...` is
  as valid as `uds:...` (#675). The name predates the transport-opaque contract
  and is kept because it is a published flag; the same applies to the
  `FLOW_WAVE_SOCKET_*` output keys below.
- Role-level facts (#699), all optional and all flag-answerable:
  `--model <name>`, `--permission-mode <mode>`, `--files <a,b,c>` (this
  session's file lane), `--capacity <text>`
- Wave-level policy (#699), on the `policy set` verb only: `--driver`,
  `--authority`, `--authority-model`, `--gate`, `--ledger`,
  `--merge-authority`, `--deploy-policy`, `--repo`

## The wave policy: two tiers of declared state (issue #699)

The registry used to record a role, an address and a lane. Everything else a
wave RUNS ON - whether it may write code at all, where a worker stops for
approval, who judges, what a completion report looks like, which files each
worker owns - lived in prose the orchestrator retyped into every message. Three
consequences, all observed in the 2026-08-11 wave:

- **It does not survive a `/clear`.** The registry's stated purpose is
  surviving one. The protocol was the half that did not.
- **Retyping is where the errors were.** One message fenced a worker's file
  lane out of `flow-helpers-install.sh` and, three paragraphs later, assigned it
  the issue whose fix lives in that file. The worker refused to start and asked
  which was right. The cause was not carelessness - the lane existed only as
  hand-typed text, with nothing to read it back from.
- **The most consequential fact of all was established out of band.** Whether
  the wave writes code or files issues - against CPP's standing "file issues,
  don't implement" rule - took a user round-trip and then had to be restated in
  every brief. Both workers correctly refused to infer authority from being
  handed an issue number, because nothing in the registry could tell them.

So policy is DECLARED DATA, in two tiers.

**Tier 1 - wave-level, declared ONCE by the orchestrator, inherited by every
role:**

| Field | Flag | Why it is here |
|---|---|---|
| repo / project | `--repo` | a worker registered with `repo=""` |
| wave name | `--wave` | was INFERRED by a worker once, correctly, by luck (#671) |
| driver | `--driver` | `flow:auto` vs `codex:auto` determines the gate shape |
| **implementation authority** | `--authority` | `implement` or `file-issues-only`. The out-of-band fact above |
| gate policy | `--gate` | which step, who judges, whether `--yes` is forbidden |
| **authority model** | `--authority-model` | `orchestrator-only`, `user-and-orchestrator`, or `user-only`. Two required signatures is how a wave deadlocks (#676); `user-only` is the most restrictive answer and exists because every other escape from this enum was PERMISSIVE - an operator declaring a narrower authority than it offered had to leave it empty or store a value granting authority nobody delegated (#1026) |
| ledger format | `--ledger` | the one structured element that already worked - both workers produced comparable output all day |
| merge authority | `--merge-authority` | who authorises the merge |
| deploy policy | `--deploy-policy` | Recorded CI providers, #469 no-op, etc. |

**Tier 2 - role-level, declared per session on `register`:**

| Field | Flag | Why it is here |
|---|---|---|
| role, wave | positional / `--wave` | already recorded |
| model | `--model` | routing: do not hand the hardest issue to the smallest model |
| **permission mode** | `--permission-mode` | a session that will hit permission prompts cannot take unattended work; routing it there wastes a cycle. Previously visible only in message metadata |
| cwd, repo, issue, branch | `--cwd` etc. | already recorded |
| **file lane** | `--files` | the largest gap. `list` warned on repo/issue/branch/worktree overlap; every real collision in the reference wave was file-level. It **REPLACES** the lane wholesale - see the drop report below (#1026) |
| capacity | `--capacity` | whether this session can take a second issue |
| PR + base + diff | `--pr` / `--base` / `--diff` | merge starvation (#989). Under branch protection `strict: true` every merge invalidates every other open PR, so a long-verifying PR is overtaken during its own push and never reaches the front - #982 four times in one wave, each after a full green run. Pass all three when you push: if the BASE moved and the DIFF did not, `overtaken` increments and the roster shows it |

**Four anti-patterns this deliberately designs against**, because a template
that violates them trains people to paste anything:

1. **Nothing derivable is asked for.** Repo comes from the cwd's git root,
   the address from the pid walk, the model from the session. Every field
   above changes a downstream decision.
2. **Nothing that goes stale instantly is required.** Issue and branch before a
   worktree exists is the #683 trap; re-registration is normal instead.
3. **Everything is flag-answerable, never interactive-only.** An
   interactive-only path strands scripted startup - #677's lesson one layer up.
4. **A declared policy nobody checks is decoration.** This is the one that
   would make the whole feature worthless, so four things read it back:
   `register` reprints the policy (below); an undeclared policy is reported as
   `absent` rather than passing silently; a role briefed on a superseded rev
   reads `brief=STALE`; and declared file lanes participate in overlap
   detection like branches do.

**`--files` REPLACES the lane; the drop is now REPORTED (#1026).** A role that
re-registers for its next issue with a new list loses its claim on everything it
held - at the moment it is most likely to have just merged the file - and nothing
said so. After that the roster cannot distinguish *nobody has claimed this path*
from *nobody is in conflict over it*: both render as silence.

`register` now diffs the incoming lane against the stored one and emits
`FLOW_WAVE_FILES`, `FLOW_WAVE_FILES_DROPPED` and `FLOW_WAVE_FILES_ADDED` on every
registration (comma-separated, the same spelling `--files` accepts), with a loud
stderr line naming each dropped path.

The comparison is containment-aware, and it is ASYMMETRIC on purpose:

- **Re-spelling is not a drop.** `src` and `src/` are one declaration, and
  WIDENING (`src/a.py` -> `src`) drops nothing. A report that cried wolf on a
  respelling would be one nobody reads - which is the silence it replaced.
- **NARROWING is a drop, and is reported.** Replacing a directory claim with only
  a child path (`src` -> `src/a.py`) gives up the rest of `src`, so
  `FLOW_WAVE_FILES_DROPPED` names `src`. That is the whole point: the lane you
  end up with is exactly what you named, never what you named plus what you
  used to hold.

It is reported rather than prevented, deliberately: merging the lists would make
a lane only ever grow, so a role could never put a path down and `REVOKE` would
be the only way back. Replacement is the right mechanism; its silence was the
defect. **Name the complete lane, not the delta** - which is also why
`LANE: EXTEND` is refused by name in the wave lexicon.

`register` also echoes the role's own `--driver` back (`FLOW_WAVE_DRIVER` plus the
`#783` capability fence). It stored the flag and emitted nothing, so a
silently-accepted flag and a silently-IGNORED one were byte-identical at the one
moment a caller could still fix a typo.

**Merge starvation, and why one rebase is not it (#989).** The roster renders
`pr=#N` and `overtaken=N` once a PR is declared, and prints a `STARVATION:` line
only at **two** or more. Losing a base once is ordinary - somebody merged while
you were verifying. A warning that fired on that would fire on every wave, which
is the defect this signal exists to surface, one level up. The count is data and
is always shown; the threshold is the signal (`FLOW_WAVE_STARVATION_MIN`).

Scoped by `policy set --merge-strict yes|no|unknown`. **Undeclared resolves to
`unknown`, never to `no`**: `no` says branch protection was read and is not
strict, `unknown` says nobody read it, and a wave whose orchestrator never
declared it must not silently acquire a clean bill. Under `no` the signal reports
zero by definition rather than by suppression - without `strict` losing a base
does not cost a merge slot, so the observation is a rebase and not starvation.

**That shelf life is now BOUNDED (#1026).** Branch protection is repo state
anyone with admin can change, including from outside the wave, while this
registry is deliberately offline (it has to run in the CI image), so the reading
cannot be refreshed here - it can only be dated. `policy set --merge-strict`
stamps the observation, and **suppression requires a reading that is both stamped
and fresh**: past `FLOW_WAVE_MERGE_STRICT_TTL` (default 86400s), or with no stamp
at all, a declared `no` stops suppressing and the starvation signal comes back
on, loudly, naming what to re-read.

The asymmetry is deliberate. A stale `yes` only leaves a warning switched on,
which costs nothing; a stale `no` goes silently blind exactly when protection is
TIGHTENED - the change that makes starvation possible in the first place. Read
`FLOW_WAVE_MERGE_STRICT` for the DECLARATION and
`FLOW_WAVE_MERGE_STRICT_SUPPRESSING` for what actually governed the zero; they
differ precisely when a `no` has expired.

*Reversal trigger (recorded beside the constant in the script):* if waves start
re-declaring `no` purely to keep the signal quiet, RAISE the TTL. Do not remove
the expiry - that restores the unbounded staleness this bounds, and a
re-declaration is cheap where a blind wave is not.

**Check your diff against your own lane before you push (#985).**

```bash
~/.claude/scripts/flow-wave-registry.sh lane-check worker-B --wave cpp-completion
```

A stale payload silently reverts another worker's merged work, and **every
content-based gate is blind to it**: `make verify` passes, the controls pass, the
suite passes, because the stale tree is a previously-green commit and a suite
cannot object to work that is not there. Two mechanisms produce it and only one
is a diff-range problem - `git reset --soft origin/main` with a stale index makes
the merge base BE `origin/main`, so every diff form agrees with every other and
agreement reads as confirmation. So this compares NAMES against your declared
lane, which is the only signal that survives both.

Three outcomes, and the third is why it exists:

| verdict | meaning |
|---|---|
| `ok` | every touched path is inside the declared lane |
| `extra` | a path you never claimed is in your diff - the stale-payload signature. Verify the two changes are DISJOINT before repairing; if they overlap it is a real merge |
| `unknown` | no lane declared, so there is nothing to compare against. **Not a pass** |
| `ungranted` | your lane claims a path the grant never handed over (only with `--granted`, below) |

**Check your lane against the grant that authorised it, too (#1026).**

```bash
~/.claude/scripts/flow-wave-registry.sh lane-check worker-B --wave cpp-completion \
  --granted 'scripts/flow-wave-registry.sh,tests/test_flow_wave_registry.py'
```

Everything else here compares a lane against other LANES, or against a DIFF.
Neither ever compared it against the grant it came from - and the grant is the
side that changes shape on the way in: a grant is prose in a message, a lane is
data in the registry, and the hop between them is exactly where a path gets
dropped or silently widened. Two counts, and they are NOT symmetric:

| Line | Meaning |
|------|---------|
| `FLOW_WAVE_LANE_UNGRANTED` | lane entries the grant never covered. **Refuses** (exit 1, `ungranted`) - a lane wider than its grant is how one role quietly takes another's file, and this fires before a line is written |
| `FLOW_WAVE_LANE_UNCLAIMED` | granted paths missing from the lane. Loud and counted, but **not** a refusal: the registry is not protecting them, yet the worker's diff may be perfectly correct |

Both read `-` when no `--granted` was passed - never `0`, which would claim a
comparison nobody asked for. The comparison normalises both sides and uses the
same containment predicate as the rest of the file, so two legitimate spellings
of one path (`src` and `src/`, or a file inside a granted directory) do not read
as two different files. It needs no git, so it still answers where the diff
check cannot.

It also reports `LANE_UNUSED` - paths declared but not touched - as **data, not a
finding**, because a wide lane is common and usually innocent. The rare
actionable subset is named separately: declared, untouched, and claimed by
another LIVE role. That pair is how a lane silently takes a file somebody else is
working in.

**A declared directory contains the paths under it** in overlap detection. That
is not prefix guessing - containment is anchored on a separator, so `scripts/foo`
does not contain `scripts/foobar` - it is what declaring a directory means. A
role declaring a bare `codex/skills` claimed three other roles' live mirror trees
while the roster reported no overlap at all.

**A granted path carries its generated mirrors (issue #1266).** Editing a bundled
source (`scripts/<name>`, a bundled doc, a command document) regenerates its copies
under `codex/skills/` - that is the Step-5 mirror resync running,
not a choice. So the lane for a bundled source must include those mirror paths, or
the roster cannot see two roles regenerating the same mirror. Enumerate them rather
than guessing, and declare them with the source: in the CPP checkout,
`codex-skill-sync.py --list-mirrors scripts/flow-wave-registry.sh` prints every
mirror of that one source.

**Re-register when your scope grows (issue #1266).** A lane declared before Step 2
is a guess; when `/flow:auto` Step 4 reaches a file outside it, re-register with
the full list before committing that file (see `/flow:auto` Step 4). `--files`
replaces the lane, so pass every path still held.

**Escalating an unanswered message (#971).**

```bash
~/.claude/scripts/flow-wave-mailbox.sh escalate --role worker-B --wave cpp-completion
```

`route=unconfirmed` has been computed since #778 and nothing acted on it.
`escalate` fires only when ALL THREE hold: an unacked message exists, it is older
than `FLOW_WAVE_ROUTE_UNCONFIRMED_SECS`, and this rev has not already been
escalated. Silence alone never escalates - silence PLUS outstanding work does.

**It cannot send.** `SendMessage` is a harness tool, so the script resolves the
target (registry socket to pid to the name `SendMessage` accepts) and prints a
ready payload; you perform the send. A target with no matching session record
FAILS LOUDLY rather than guessing: a send to a plausible neighbour returns
success against the wrong session.

**Ack what you answered elsewhere**, or the escalation cries wolf by
construction:

```bash
~/.claude/scripts/flow-wave-mailbox.sh ack --role orchestrator --wave W --revs N --answered-elsewhere
```

Lane 1 is the documented fast path, so answering there while the durable copy
sits unacked is the ORDINARY healthy shape - this wave ran most of a session with
`route=UNCONFIRMED unread=8` on a row that was replying to everything.

### Declaring the policy (orchestrator, once)

```bash
~/.claude/scripts/flow-wave-registry.sh policy set --wave cpp \
  --repo /home/user/Projects/claude-power-pack \
  --driver flow:auto \
  --authority implement \
  --authority-model orchestrator-only \
  --gate "stop at /flow:auto Step 3; orchestrator judges; --yes forbidden" \
  --ledger "delivered / in-scope / residual" \
  --merge-authority worker \
  --deploy-policy "recorded CI providers only, never a manual deploy"
```

`policy set` MERGES: fields not given are left alone, so amending one field is
a one-flag call rather than a restatement of the whole policy (restating it is
how a field gets silently dropped). Every set bumps `rev`, and the helper names
any live role still carrying the older rev - an amendment nobody re-read is
exactly the drift a declared-but-unread field would hide.

`--authority` and `--authority-model` are validated against their enums (a typo
is exit 2, not a stored value nobody can act on). `--authority-model` takes
`orchestrator-only`, `user-and-orchestrator` or `user-only`; the last is the
NARROWEST value and was added because its absence was a one-way hazard (#1026) -
with only the first two on offer, an operator whose session answers to its own
user and to nobody else had to either leave the field empty, which reads as
undeclared, or store a value delegating authority that was never delegated. The rest are free text: they
are read by humans and the wording is the content. Read it back any time with
`policy show --wave cpp` (`--json` for the object).

### The re-brief: what makes this more than a JSON file

`register` REPRINTS the wave policy on every registration. That is the whole
mechanic. `register.md` already called re-registering "the cheap re-brief" for
addressing; a `/clear`ed or compacted worker now recovers the PROTOCOL the same
way, by re-registering, instead of waiting for an orchestrator to retype it.

A worker reading `FLOW_WAVE_POLICY=absent` should say so rather than infer:
nothing in the wave has declared whether it may write code, and being handed an
issue number is not that declaration.

## Select the delivery transport first (#1560)

Shell watcher state, native tool availability, and a worker reading an assignment
are distinct observations. `watch=` measures Claude's shell-watcher lane; a Codex
role shows `wake=` instead (#2072). Choose the session's actual procedure below.

**Native Codex sessions on the host (#2072, codex-cli 0.177.4):** the SENDER
wakes Codex, never a worker-owned watch (`docs/measurements/flow-wave/issue-2072-codex-wake.md`):
an exited background `watch` triggered no turn in 300 s, whereas
`codex queue --thread <id>` from any host shell (including Claude) started a turn
in 1-11 s.

1. Register INSIDE Codex: `flow-wave-registry.sh register` captures
   `CODEX_THREAD_ID` (`FLOW_WAVE_CODEX_THREAD=`) automatically; Claude takeover
   clears it.
2. Arm NO watch: `watch --consume` inside Codex is refused (exit 11) so mail is
   not silently consumed; `--peek` wakes nothing.
3. `flow-wave-mailbox.sh send` stores mail then runs `codex queue`, printing
   `FLOW_MAILBOX_NOTIFY=queued | failed | unavailable | not-live | unknown`.
   `queued` is CLI acceptance, not delivery. `failed` leaves the wake UNCONFIRMED
   (wait within budget, then relay). `unavailable`, `not-live` (released/stale:
   never queued), and `unknown` queued nothing (printed as ERROR; relay by hand).
4. The worker runs the hinted absolute-path `read`, runs `ack`, and replies.
   Confirmation remains that matching reply/ack (wave, role, revision, assignment).
5. **Re-register after `/clear`**: `/clear` mints a new thread id; queueing the
   old id succeeds (exit 0) and runs an invisible headless turn on the abandoned
   thread.
6. Busy sessions finish their current turn first; multiple sends yield multiple
   follow-up turns (not coalesced).
7. Roster renders `wake=codex-queue` or `wake=PASSIVE` (counted in
   `FLOW_WAVE_WATCH_UNARMED` when `codex` is absent); a Codex role registered
   without a thread reads `watch=ABSENT`.

Host-only: container boundaries are not measured (Kyle containers keep their
substrate route, `kyle#2098`). `send_message_to_thread` (#1560) is not required.

**Antigravity (AGY) sessions (#2057, `agy 1.5.30`):** measured in
`docs/measurements/flow-wave/issue-2057-agy-wake.md`. No external `agy` queue
CLI exists, so non-AGY senders cannot push a CLI wake (`send` emits
`FLOW_MAILBOX_NOTIFY=agy-passive`). Instead:

1. Register inside AGY (`--driver agy`): `flow-wave-registry.sh register`
   captures `ANTIGRAVITY_CONVERSATION_ID` (`FLOW_WAVE_AGY_CONVERSATION=`),
   self-derives opaque `agy:<id>` (reconciled by `verify --from`), and resolves
   the `agy` ancestor PID.
2. Arm a session-owned background `watch --peek` (never `--consume`, refused
   exit 11): AGY reactively wakes on task exit (< 1 s measured), then run
   explicit `ack` once read and re-arm.
3. **Same-process AGY only (#2176):** native `send_message` to `<id>` is
   permitted ONLY when sender and recipient share the identical live `agy`
   ancestor PID on the same host (single-process parent/child mode). In
   multi-terminal AGY mode (distinct `agy` PIDs), cross-process `send_message`
   is **forbidden** because the sender's server loads the target conversation
   from disk and causes conversation split-brain: use mailbox-only
   `watch --peek` + explicit `ack`, do NOT elicit a `verify` observation via
   `send_message` or verify self-asserted mailbox/bootstrap addresses, leave
   multi-terminal AGY peers honestly `unverified` unless human-relayed out of
   band, and confirm delivery via `wake=agy-watch`, matching `ack`/reply, and
   receipts. Roster renders `wake=agy-watch` or
   `wake=PASSIVE(agy, no watch armed)`. Unread mail stays unconfirmed until
   explicit `ack`; otherwise relay by hand.

**Claude Code sessions:** use the session-owned shell watcher below; preserve its
ancestry, detached/orphan, and unknown-state guards. Native replies never relabel
a shell watcher `armed`.

## Instructions

All state lives in the wave registry, managed by ONE audited helper invoked
BARE at its stable path (#581 invocation discipline - never wrapped, chained,
or followed by `echo $?`):

```bash
~/.claude/scripts/flow-wave-registry.sh <verb> ...
```

(Exit 127 - helper not installed: fall back to
`${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/flow-wave-registry.sh}`, else the CPP-checkout
copy; tell the user to run `/flow:repair` to restore the prompt-free lane.)

The registry is a host-level file OUTSIDE any repo and outside transcripts
(`$XDG_RUNTIME_DIR/cc-flow-wave/registry.json`): it survives a worker's
`/clear`, can never become shared mutable repo state (the #635 hazard class),
and is wiped by the OS at reboot - exactly when every session's address dies too.

### Worker side - `/flow:register <role> [--wave W]`

1. Register, passing what this session knows about its lane and itself
   (literal values):

   ```bash
   ~/.claude/scripts/flow-wave-registry.sh register 1 --wave cpp --cwd /path/to/worktree --repo /path/to/repo --issue 42 --branch issue-42-slug --model opus --permission-mode bypassPermissions --driver flow:auto --files scripts/flow-wave-registry.sh,tests/test_flow_wave_registry.py
   ```

   Omitted role facts, including `--issue` and `--repo`, keep their stored
   values. Explicit empty values clear them; cwd and branch are still rewritten.
   Changing a supplied issue or repo is a work move, including empty-to-named
   and named-to-empty. An active file lane or merge observation must be restated
   (`--files` and complete `--pr/--base/--diff`) or explicitly reset: empty
   `--files` clears the lane, `--clear-pr` withdraws the observation, and
   `--allow-work-reset` consents to resetting omitted components on a move.
   Otherwise registration refuses with exit 1 and leaves the registry unchanged.
   `--force` overrides ownership only. Successful work changes print one plain
   line and retain a `work_note` under the role, shown by `list` and `list --json`.
   `--files` replaces the complete lane. An unscoped lane still reads UNKNOWN;
   supply `--repo <path>` when first declaring it.

   The helper self-derives this session's address by walking ancestor pids
   against the socket dir. **This step is genuinely uds-specific** and is the
   only one that is (#675): it can produce a `uds:` address or nothing, because
   guessing an address before any message has been delivered means looking for a
   socket file on disk, and no other transport leaves one. Everything downstream
   - storing, verifying, addressing - is transport-opaque.

   That self-derived address is **bootstrap only** - an assertion, not an
   observation (see the trust model below). If it cannot be derived, the entry
   records `unknown` and registration still succeeds - but read
   `FLOW_WAVE_BOOTSTRAP` before assuming the address arrives later (see "When
   there is no address" below). On a transport that exposes no sockets this is
   the NORMAL path, not a fault: the address arrives from the first delivered
   message instead.

2. Act on the verdict line, and READ THE POLICY BLOCK it prints (#699). The
   registration output carries the wave's declared protocol - implementation
   authority, gate policy, ledger format, merge authority - which is the
   compaction-proof re-brief. Two states matter:
   - `FLOW_WAVE_POLICY=declared` - those are this wave's rules; follow them,
     and check `FLOW_WAVE_BRIEF` (`current` means nothing has changed under you).
     `FLOW_WAVE_POLICY_LEDGER` is the one line here this session must PRODUCE
     rather than merely obey - see "What a worker EMITS" below for the block
     shape the validator enforces against it.
   - `FLOW_WAVE_POLICY=absent` - the wave has declared nothing. Do NOT infer
     implementation authority from having been handed an issue number: say the
     policy is undeclared and ask the orchestrator to `policy set` it. This is
     the failure the field exists to remove.
   Then the address verdicts:
   - `FLOW_WAVE: registered` / `updated` - proceed.
   - `FLOW_WAVE: refused` (exit 1) - read the diagnostic: ownership is held
     or a work move lacks reset consent. **STOP** and report. `--force` applies
     only to an ownership conflict after the user confirms takeover; for work
     refusal, restate the protected facts or give explicit reset consent.
     A proven-dead owner's entry is taken over automatically.


3. For native Codex, send the hello through the mailbox (`send --to orchestrator
   --from <role>`); a Codex orchestrator is woken by that send's `codex queue`
   (#2072). The following hello branches describe Claude messaging.
   Send the orchestrator a registration hello stating the role, wave, cwd,
   repo, and current issue/branch, following the DELIVERY PREFERENCE ORDER
   below. A hello delivered by `SendMessage` is what lets the orchestrator
   OBSERVE the real address; a hello delivered by mailbox does not carry a
   `from=`, so say so in the message and let the orchestrator's own first
   contact supply the observation. Pick the first branch that applies:
   - the orchestrator's address from `get orchestrator` - `SendMessage` it
     directly;
   - no usable address, but the orchestrator has messaged this session before -
     reply to its most recent message's `from=`;
   - `get orchestrator` says `free`, or its address is `unknown` - the
     orchestrator has not (usefully) registered yet. This is NORMAL, not an
     error (issue #670): registration already succeeded in step 2 and never
     depends on the hello landing. **Write the hello to the mailbox anyway**
     (lane 2 below). Delivery is pending until the appropriate transport reaches
     that session and it replies; storage alone does not wake it. Report
     `registered; orchestrator not yet in roster; hello left in the mailbox`
     and carry on. The address handshake still fires on FIRST CONTACT from
     either side: when the orchestrator arrives it initiates contact (see the
     orchestrator side), and this session's REPLY carries the
     transport-stamped `from=` that `verify` needs.

4. **Claude Code: ARM A LISTENER THIS SESSION OWNS before standing by (issues
   #676, #814, #1228).** Native Codex arms NO watch (refused, #2072):
   its senders wake it. The remainder of this step describes the Claude shell lane. A Claude worker with no
   listener is exactly the 2026-08-11 failure - it stands by correctly, forever,
   while a written assignment sits undelivered, because an idle session polls
   nothing. Arm `watch` as a **background tool call** - the Bash tool's
   `run_in_background: true`, NEVER a trailing `&`:

   ```bash
   ~/.claude/scripts/flow-wave-mailbox.sh watch --role 1 --wave cpp --timeout 1800 --consume
   ```

   **Why it must be a background TOOL CALL (issue #1228).** The harness
   re-invokes a session only when a process THAT SESSION OWNS exits. A
   `run_in_background` call is owned by this session, so when mail lands the
   watch prints it, exits 0, and you are woken with the message in hand. A
   trailing `&` is not owned by anything once its Bash call returns - it is
   reparented, keeps polling, and wakes nobody (#868 measured the rule on the
   session's messaging socket: delivered 5/5 from a process whose parent chain
   reaches the session, 0/4 from one reparented to init).

   **Arm it from a directory that outlives this work, never a flow worktree
   (Nit Store, issue #1402).** Worktree removal is the normal end of every
   `/flow:auto` issue, and a worktree removed while `watch` blocks from inside
   it does not kill `watch` itself - `watch` has no `pwd` call to fail - but it
   DOES break the harness's own trailing re-anchor in that same shell, which
   then exits non-zero AFTER your watch already printed delivered mail and
   exited 0. The exit code lies; the output does not. If you armed from a
   worktree and a background task reports failure, read its output file
   before assuming the mail was lost - `FLOW_MAILBOX: mail` (or any message
   body) present means delivered regardless of what ran after. Avoid the
   whole class by arming from the repository root, or any directory this
   session's work will not remove.

   **Re-arm it after EVERY wake, for as long as this session is in the wave
   (issues #801, #814).** The watch is one-shot: one wake delivers every unread
   message and exits, so handling a wake without re-arming leaves you deaf with
   a heartbeat that looks fresh. Re-arming is part of handling the message, not
   a separate task. This is the cost of this design, plainly: #814 was
   filed because three sessions forgot exactly this step in one run, one of
   them for 25 minutes with seven messages unheard. The difference now is that
   a forgotten re-arm is VISIBLE - the roster reads `watch=DEAD` - where the
   daemon below reads healthy while nobody hears anything. Two things are not
   yet measured and should not be assumed either way: whether a background
   watch survives `/compact` (#871 section 3c), and whether an `asyncRewake`
   Stop hook - a session-owned waker that re-arms on every `Stop` without
   anyone remembering (#871, 2026-09-20) - can replace the manual re-arm.

   `--consume` is required (issue #792) - `watch` no longer has a default, so
   say explicitly that this arm marks mail read on wake. Exit 5 is a plain
   timeout, NOT evidence the orchestrator is gone - re-arm and check the roster
   before concluding anything. Release by simply not re-arming (the watch is
   bounded, so a wave can never leave one spinning after it ends).

   **A duplicate refusal names its holder (issue #1228).** A watcher that can
   wake this session - one with a session in its ancestry, or whose ancestry
   could not be read - refuses a second one (exit 4, `duplicate`) rather than
   silently competing with it for the same mail, and the refusal lists every
   holder as `pid:start:parentage:mode`. A holder with NO session in its ancestry
   (`orphan`: a `supervise` daemon, or a watch whose session is gone) does NOT
   block you as long as it only PEEKS: it cannot wake anyone or take your mail,
   so the arm proceeds with a warning naming it. An orphan that CONSUMES still
   refuses you, because it would acknowledge your mail before your watch saw
   it - kill it (its pid is in the refusal) and re-arm. Kill a peeking one too
   if it is yours. A common way to collide with your own watch by
   accident is bundling one onto the tail of another command
   (`... register ; ... watch`).

   **`supervise` is an opt-in legacy path, and it CANNOT WAKE YOU (issues #814,
   #1228).** It detaches a daemon that re-arms `watch --peek` on its own, so "a
   process is polling for this role" stops depending on anyone remembering.
   But the daemon is detached by design - that is how it outlives the turn -
   so no harness wake path runs through it: it notices your mail, logs it, and
   you hear nothing. In the field (2026-09-22/23, three waves, two repos)
   sessions sat deaf for 20-35 minutes while the roster read `armed, 0s ago`,
   and one daemon outlived its session by 18 hours. Use it only when something
   OTHER than this session reads its log:

   ```bash
   ~/.claude/scripts/flow-wave-mailbox.sh supervise --role 1 --wave cpp --timeout 300 --interval 3
   ```

   The roster reads a role held only by `supervise` as `watch=NO-WAKE`, never
   `armed`. The daemon never acknowledges your mail (#867, #873), so `unread`
   and `** NEVER READ **` stay honest. It shuts itself down **within one
   `--timeout` of** this role being released (issue #1033), and - since #1228 -
   within one `--timeout` of the session that launched it exiting (logged as
   `owner-gone`; a reused pid does not count as that session). A live
   supervisor refuses a second `supervise` for the same role (exit 4). A
   session watch armed alongside it makes the daemon's own inner watch refuse
   as a duplicate and back off, which is harmless; stop the daemon if you do
   not need it. Pass `--registry-required` when this wave is supposed to be
   registered (issue #1107): the launch is then refused when nothing was ever
   registered in `--wave` (exit 7, `misconfigured` - a typo, or `supervise`
   run before `register`) or when the registry cannot answer (exit 8,
   `unverified`).

   **Skipping the listener is VISIBLE to the orchestrator (issues #778, #814,
   #1228).** `flow-wave-registry.sh list` renders `watch=armed`,
   `watch=NO-WAKE(N watchers, 0 session)`, `watch=DEAD(0 watchers)`,
   `watch=stale(42m)`, `watch=ABSENT` or `watch=UNKNOWN` against every live
   role - plus `unread=N` and a loud `** NEVER READ **` when the role has never
   acknowledged anything (issue #815). `armed` means at least one watcher has
   a Claude Code session in its ancestry (or its ancestry could not be read);
   `NO-WAKE` means no polling process has qualifying Claude session ancestry.
   It says nothing about native thread availability or a matching native reply.
   What `armed` does NOT check is that the session is the one registered for
   the role. Alongside it, a SEPARATE `route=` column answers what `watch=`
   cannot: `route=UNCONFIRMED` means no acknowledgement has been seen for
   longer than `FLOW_WAVE_ROUTE_UNCONFIRMED_SECS` (default 900s) - the honest
   report that the notification route to this session cannot be confirmed
   working, not a claim that it is broken. Neither column, nor both together,
   establishes that the intended worker read this assignment. For one role,
   `watch --status` prints
   the same verdict plus `FLOW_MAILBOX_SESSION_WATCHERS` and
   `FLOW_MAILBOX_WATCHER_HOLDERS`, which are the facts it rests on.

5. Confirm back to the user which orchestrator was registered with once the
   ack arrives - or that the hello is waiting in the mailbox because no
   orchestrator has registered yet. Native sessions report the matching handoff
   or pending/unavailable disposition; Claude sessions separately probe whether
   their own watch is armed. Neither report substitutes for the other.

### What a worker EMITS - the two transition tokens (issue #701)

Everything above is how a worker JOINS a wave. This is what it SAYS once it is
in one, and it is the half that is already enforced. #701 gave the wave a
reserved vocabulary for the speech acts that are state transitions with a
wrong-answer cost, and two of those tokens are emitted by the WORKER. The rest
(`GATE:`, `LANE:`, `MERGE:`, `STATE:`, `RATIFY`/`OVERRULE`) are the
orchestrator's and are documented in `wave.md`.

**Both are refused at SEND, not at read.** `flow-wave-mailbox.sh send` validates
every body: a malformed reserved token exits 6 with `FLOW_WAVE_MAILBOX: refused`
and the box is left untouched, so the message does not arrive late and wrong -
it does not arrive at all. That is why the shapes belong here rather than only
in the orchestrator's file: the guard fires correctly, and until it was written
down it fired at a reader who had never been told the rule. Reserved lines are
LINE-ANCHORED (the token opens the line), so a mention inside a sentence is
never mistaken for a declaration, and a message carrying NO reserved token
always delivers - prose is not the target.

**Column 0 issues; quoting must be spelled out (#980).** Leading whitespace used
to be allowed, which made a token QUOTED in prose indistinguishable from one
ISSUED - so a report that quoted a ruling back in order to argue with it
re-performed it. Now: a token at column 0 outside a fence is a TRANSITION; one
inside a ``` fence or behind a `>` prefix is a CITATION - inert, and reported to
you as such on a successful send; and one merely INDENTED is REFUSED as
ambiguous, naming both remedies, because reading it as cited would silently drop
a transition typed with a stray leading space. Quote the token you are arguing
with; do not indent it. A quoted token also ENDS the continuation block, and
fenced content is skipped, so put a `PUSHBACK` argument or a `LEDGER` section
above the thing you quote, not below it.

**`PUSHBACK <argument>` - refuting an assignment's premise.** The orchestrator
side of this file already states the rule ("pushback is structural, not
polite"); this is its shape. The argument is MANDATORY - a bare `PUSHBACK` is
refused - because the token exists precisely so that a refutation cannot be
skimmed past as agreement. Put the argument on the same line, or on the lines
beneath it: continuation lines belong to the token and run to the next reserved
line or EOF, so a multi-paragraph refutation needs no terminator.

<!-- lexicon-example: pushback -->

```
PUSHBACK the assignment fences my lane out of scripts/flow-wave-registry.sh,
but the fix for the assigned issue lives in that file - the lane and the issue
contradict each other. Verified against the tree: `policy set` is defined in
that script and nowhere else, so I cannot close the issue without writing to
the fenced path. Which of the two is authoritative?
```

**`LEDGER` - the completeness ledger.** A block carrying `delivered:`,
`in-scope:` and `residual:`. All three sections are REQUIRED and a missing one
is refused BY NAME, because this is the one structured element that already
worked in the reference wave - formalised rather than invented. It is the same
format the wave declared once with `policy set --ledger` (#699) and that this
session reads back as `FLOW_WAVE_POLICY_LEDGER` on every register: the policy
line is what the wave expects to RECEIVE, this block is how a worker PRODUCES
it. The orchestrator takes it when verifying the PR, and accepting it is what
releases the next issue - so it is the report itself, not a courtesy summary.

<!-- lexicon-example: ledger -->

```
LEDGER
delivered: PUSHBACK and LEDGER shapes documented in the worker-side section,
  with the pre-send check that verifies a draft before the mailbox sees it
in-scope: nothing further - the assignment named two tokens and both are
  covered, including the enforcement each one carries
residual: none. The other reserved tokens are orchestrator-emitted and were
  already documented in wave.md when the lexicon shipped
```

State `residual: none` explicitly rather than omitting the section: an empty
residual is a recorded JUDGMENT, and this line is where every narrowing gets
declared BEFORE approval.

**Declaring a residual is mandatory; FILING it is a severity call (#714).** File
an issue - and name its number on this line - when the residual names a
consequence someone would notice: a user-visible behavior, a correctness or
security risk, a cost or data-loss exposure, or work another issue is already
blocked on. Otherwise this line plus the PR description is the whole of its
record. Not issue-worthy on their own: "measure X", "annotate the files we
excluded", "tighten a coupling we just introduced", "consider whether Y is still
needed". Filing those anyway is what bred the third-generation residual that
proposed a compose-dependency change which, as written, would have deadlocked the
stack on every cold start (aws-learn#838) - a residual reasoning about the
previous agent's work product rather than about the system. So: a residual
proposing a change to a system you have not run carries its verification, or is
worded as a QUESTION rather than a directive, and one descended from another
residual carries its generation - that is the signal to write it down instead of
filing it.

**Validate a draft BEFORE sending it.** `validate` is read-only and runs the
same parser `send` runs, so a report can be checked without spending a delivery
attempt. Invoke it BARE at the stable path (#581 discipline):

```bash
~/.claude/scripts/flow-wave-lexicon.sh validate --body-file /tmp/report.md
```

It prints one `FLOW_LEXICON_TRANSITION=` line per recognized token and ends in
`FLOW_LEXICON: ok | invalid | none`. `invalid` (exit 1) names the offending
line number and what is missing. `none` (exit 0) means the body declares no
transition at all - correct for ordinary prose, and worth a second look on a
message you MEANT to carry a token, since a token mis-typed out of
line-anchored position reads as prose rather than as a broken block. Check
`FLOW_LEXICON_CITATIONS=` on that second look: a non-zero count means a token
was read as a CITATION (fenced, or behind a `>`), and the
`FLOW_LEXICON_CITATION=` lines above name each one's line and context (#980).

(Exit 127 - helper not installed: fall back to
`${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/flow-wave-lexicon.sh}`, else the CPP-checkout
copy; tell the user to run `/flow:repair`. The validator FAILS OPEN by design -
`send` delivers unvalidated rather than blocking when the helper is missing or
itself broken, since a wave stalling on its own linter is the #676 failure in a
different hat. A missing validator is therefore not permission to skip the
shape; it only means nothing will tell you.) If a prose line legitimately opens
with a reserved word, `send --no-lexicon` is the per-message escape.

### The delivery lane - mailbox + wake (issue #676)

The versioned observations and preference order in this section concern Claude
messaging and its shell lane. Native Codex uses "Select the delivery transport
first" above: durable record, sender-side `codex queue` wake, intended-worker
matching reply (#2072).
Do not infer a Codex route from Claude socket discovery or watcher ancestry.

Everything above is the ADDRESS BOOK: who a role is, where it lives, whether
the address can be trusted. None of it delivers anything.

**Every claim in this section carries the harness version it was established
on, next to the claim.** That is not housekeeping. The order this section used
to give rested on a single incident of 2026-08-11, written as a property of
"the harness" with no version anywhere near it: the harness rejected every
orchestrator->worker `SendMessage`, reportedly routing only to subagents the
calling session spawned, and an assignment sat undelivered ~2h while both
sessions correctly stood by. Cross-session messaging between independent
sessions then shipped in **v2.1.224**, and the premise expired without anything
in the text able to say so (issue #870). An unversioned claim about harness
behaviour is the defect that produced this section; do not add one.

**Established on 2.1.266, 2026-09-12** (`claude --version`), from a session
running **on the host**:

| Claim | How established |
|---|---|
| A cross-session message ENQUEUES and drains at the receiver's next tool round | installed tool contract, read 2026-09-12 |
| The address is any peer name from `ListAgents` - "subagent, another local Claude session" - with no spawn relationship required | installed tool contract, read 2026-09-12 |
| `ListAgents` resolves independent sessions on this machine, by name, including their tmux pane | run 2026-09-12 |
| worker->orchestrator `SendMessage` between two independent sessions RESOLVED and DELIVERED | **measured** 2026-09-12: the RECEIVING session reported the message arrived, and the target was named "another Claude session on this machine". `success=true` alone is NOT the basis - it is consistent with delivered, held, and held-then-released (see the notice channel under `crossSessionInbound`, #1272) |

The first two are CONTRACT facts - what the installed harness documents about
itself - and they are labelled that way because they are not measurements. They
contradict the August premise directly (enqueue is not reject; any listed peer
is not only-my-subagents), which is enough to retire it, and is NOT enough to
tell you what a send does in the field. The fourth row is the field check, and
it is the one that actually retires the premise. Keep the two kinds apart when
you update this: replacing an expired reading with a fresher reading repeats the
mistake at a later date.

The August claim was DIRECTIONAL - worker->orchestrator reliable,
orchestrator->worker not - and only one direction was re-measured here. Nothing
in the contract, in the upstream thread, or in the original incident describes
an asymmetric routing mechanism, so the directional framing is dropped rather
than re-asserted for the untested direction. If you find a direction that fails,
that is a new measurement and it belongs in this table with its own stamp.

**Vantage is the second stamp, and the rows above shipped without it.** A
version says WHEN a claim was established. It does not say FROM WHERE, and the
two stop being interchangeable the moment the fleet stops being one population.
Every row above was taken from a session running on the host. Kyle's target
placement for every managed session is a per-session container (its ADR 0004),
so the host vantage is the shrinking half of the fleet this section advises. The
rows below were taken on the SAME harness version, one day later, from inside a
container - so any difference between the two tables is vantage and cannot be
version.

**Established on 2.1.266, 2026-09-13**, from inside a per-session Kyle container:

| Claim | How established |
|---|---|
| `ListAgents` resolves NO local peer at all - zero sessions on this machine | **measured** 2026-09-13 |
| The same call resolves 49 peers, and EVERY one is a `Remote Control` session - which is to say off-box | **measured** 2026-09-13, same call |
| `~/.claude/sessions/`, the local discovery directory, is NOT a mount and holds exactly one record inside a container: the session's own | **measured** 2026-09-13, `/proc/self/mountinfo` and `ls` |
| Five sessions independently known alive - same group, same host, one of which had just delivered mail to the measuring session - are ABSENT from that list | **measured** 2026-09-13, boot roster + delivered message |
| `~/.claude/settings.json` inside the container is a READ-ONLY bind mount of the host's file | **measured** 2026-09-13, `/proc/self/mountinfo` |

**These are decidable from one end, which is the only reason they are stated as
measurements.** The `crossSessionInbound` mechanism below is contested precisely
because delivered and queued look identical from either end alone. Absence of an
ADDRESS is not that kind of question: a name that does not resolve cannot be
sent to, and the sender establishes that by itself, with no cooperating observer
and no dialog it cannot see. Keep the distinction when adding rows here - it is
what separates these from a one-ended report dressed as a measurement.

**Delivery preference order. Follow it in order; do not skip to the end.**

1. **Direct session messaging** (`SendMessage` to the `ListAgents` name) -
   routes between independent sessions on 2.1.266, measured
   worker->orchestrator 2026-09-12. The reverse is no longer believed blocked
   (the v2.1.224 expiry, and the current contract) but was NOT re-measured;
   ceasing to believe a direction is blocked is not the same as establishing it
   works. It is a FAST PATH, not a record: nothing is stored,
   there is no receipt, and a message delivered to a session that never acts on
   it leaves no trace either end can audit. Use it to make something already
   written arrive sooner.
2. **Mailbox + watch** - the host-local lane below, and the DURABLE one. It
   holds a record, survives the receiver being dead at send time, and gives an
   explicit ack. Lane 1 going first does not demote it: anything that must
   still be true in an hour belongs here, and past the container boundary below
   this is the only lane that reaches a fleet peer at all.
3. **User relay** - the DOCUMENTED LAST RESORT. On 2026-08-11 it was the first
   resort, which is the bug. Reaching for a human means lanes 1 and 2 both
   failed, and that is worth saying out loud rather than doing quietly.

**The container boundary, stated here because it decides lane 1. Re-measured
from inside a container on 2026-09-13, and half of what this paragraph said was
wrong.**

The mechanism holds, and is now confirmed rather than inferred. Native session
discovery is filesystem-based; `~/.claude/sessions/` is container-private - not
a mount - and inside a container it holds exactly one record, the session's own.
So a containerised session and a host session cannot see each other at all: not
a permissions failure, and not something a setting fixes.

It is, however, a CHOSEN configuration, not a limit of the harness - and this
paragraph said "no path between them" until 2026-09-15 as if it were a law.
The path exists and was measured: kyle #1008 (2026-09-12) relocated the socket
directory with `XDG_RUNTIME_DIR`, bind-mounted it, and connected to a container's
socket from the host. It then found that every session container runs as uid
1000, so in a shared directory any container can list, write into, and delete a
sibling's socket - mode 700 separates nothing between the same user. The Kyle
owner decided (kyle #1008, option b): **the substrate brokers the wake**; a
shared socket directory and pairwise mounts between peers are REJECTED. What
runs today is that decision: each container's `/run/user/1000/cc-socks` is a
per-session host directory (`/dev/shm/kyle-socks-1000/<session pk>`, measured
2026-09-15 from `docker inspect` and the container's `/proc/self/mountinfo`), so
the substrate outside every container can knock, and no sibling has a path to
it. Do not "fix" this by sharing the mount: that reverses a recorded decision
and re-opens the deletion hazard it closed. The wake itself - the substrate
ringing a containerised worker - is kyle #1008's remaining work, not this
document's.

One more fact makes the obvious fix not a fix even if that decision were
reversed. A session record carries a `pidDomain` field naming the machine and
pid namespace its `pid` is meaningful in. Measured 2026-09-15, harness 2.1.266,
one container (kyle session 48), one vantage: the host's records read
`linux:<machine-id>:pid:[4026531836]`; the container's own record reads
`linux::pid:[4026533495]` - a different namespace inode and an EMPTY machine-id,
because the kyle-session image has no `/etc/machine-id`. A shared records
directory would hand each side a pid from a domain it cannot verify, and the
harness reads the peer pid from the connection (`SO_PEERCRED`), never from the
payload. So even with the mounts shared, discovery would list peers that
delivery cannot vouch for.

Two sessions inside one container should be able to, and that half is carried
over from the previous text UNMEASURED - this fleet runs one session per
container, so the case did not arise and no honest stamp can be put on it. It is
left in because it follows from the mechanism, and flagged because a paragraph
headed "re-measured" is exactly where an inherited claim would go unnoticed.

What does NOT follow - and what this document asserted until now - is that lane
1 "does not exist" for a containerised session. It exists, and it is populated.
From inside a container `ListAgents` returned 49 live peer names, and EVERY one
was a `Remote Control` session, which is to say on another machine. The local
set was empty; the remote set was not, because Remote Control is an
account-level path over the network and owes nothing to the filesystem.

That is worse than absence, and it is why the wording mattered rather than being
a quibble. A session told "lane 1 does not exist for you" which nonetheless
calls `ListAgents` - to check, or out of habit - gets a long list of plausible
running names, not one of which can be the groupmate it is trying to reach, and
all of which are off-box. A lane that is missing gets noticed. A lane that
answers with the wrong population gets used.

**So past this boundary the order inverts: for a containerised session the
mailbox is lane 1, and `SendMessage` is not a degraded fallback but an address
space containing no fleet peer whatsoever.** That is a decision this measurement
makes, not a caution it adds. Check your own vantage before routing - not after
the silence. The next block says how, and says which check cannot.

**Establishing vantage - and the check that cannot, which this paragraph
recommended until 2026-09-16.** It said `ls ~/.claude/sessions/` "answers it in
one call". It does not answer it at all, and it fails toward the dangerous
verdict, so the correction is recorded here rather than made quietly - the same
reason the refuted lane-1 absence claim above is kept beside its refutation.

**Measured on the host, harness 2.1.266, 2026-09-16**, against the container rows
established on 2.1.266, 2026-09-13 (issue #947; one container, kyle session 48):

| Signal | Host | Container | Discriminates? |
|---|---|---|---|
| `~/.claude/sessions/` in `/proc/self/mountinfo` | no - 0 matches | no | **NO - identical both sides** |
| Number of `.json` records | 5 | 1 | **NO - conflates with "I am alone"** |
| `readlink /proc/self/ns/pid` | `pid:[4026531836]` | `pid:[4026533495]` | yes, by convention |
| machine-id half of the record's `pidDomain` | 32 chars, same in all 5 records | EMPTY | yes - for THIS image only |

**Record count is the signal that looks decisive and is not.** A container holds
one record because discovery is filesystem-based and container-private. **A host
session that is the only session on the box holds one record too** - and those
are different facts with opposite routing consequences, so the record count does
not discriminate and no amount of counting more carefully rescues it. It is not
even stable on one vantage: 6 records on 2026-09-15, 5 on 2026-09-16, with no
fleet change between; and that 2026-09-15 reading was 6 records against 16 live
`claude` processes, so it does not track live sessions either. A lone host
session that counts records concludes container, inverts to the mailbox, and
never finds out - because the mailbox works. That is the shape stated just
above: a lane that is missing gets noticed; a lane that answers with the wrong
population gets used.

**Both working signals carry a caution, and neither is a general test of
containerisation.** The pid-namespace inode discriminates because `4026531836`
is the conventional initial pid namespace on Linux - a convention being leaned
on, written down as one here rather than passed off as a definition. The empty
machine-id is evidence for this fleet only and not a general test, because it is
a property of the **kyle-session image**, which ships no `/etc/machine-id`.
Another image ships one, `pidDomain` then reads `linux:<id>:pid:[...]` on both
sides, and the signal says nothing at all.

**The command also does not print what it is read as printing.** Records are
PAIRS - `<pid>.json` and `<pid>.<hash>.key` - so `ls ~/.claude/sessions/` emits
2N lines: measured 2026-09-16, 10 raw lines for 5 records. A reader who
calibrated on the `holds exactly one record` row above, which counts sessions
correctly, then runs `ls` and sees 2 inside a container, with nothing saying
which number was meant.

**The derived contract now exists - run it instead of reading this table (#959).**
`scripts/flow-vantage.sh` makes the signals above executable, so the lane
decision stops depending on anyone reading the right paragraph and believing it:

```bash
~/.claude/scripts/flow-vantage.sh          # or scripts/flow-vantage.sh in a CPP checkout
```

**Established on 2.1.266, 2026-09-20**, from the host, against the container
rows established on 2.1.266, 2026-09-13:

| Line | Values |
|---|---|
| `FLOW_VANTAGE_BASIS:` | which signals had an opinion, named individually - never a count |
| `FLOW_VANTAGE_SOURCE:` | `measured` or `declared`; a `FLOW_VANTAGE_DECLARE` override is reported as `declared` and NEVER merged into a measured basis |
| `FLOW_VANTAGE:` | `host` (exit 0), `container` (exit 3), `unknown` (exit 4) |

It derives, it does not accept a substrate flag as the default, and the reason is
the same one this section keeps running into: absent cannot mean host. A missing
indicator is `unknown`, and a flag whose absence is indistinguishable from the
negative case decides nothing.

**`unknown` IS REACHABLE, and its routing cost is decided rather than left
open.** The two usable signals can disagree - the pid namespace says host while
`/etc/machine-id` is absent, which is an ordinary minimal Linux host - and the
namespace may be unreadable entirely. **Route `unknown` to the MAILBOX**, lane 2
above. The asymmetry is the whole argument: a host session on the mailbox loses a
little speed and fails quiet, while a containerised session on lane 1 addresses a
population that returns success and delivers nothing. And keep it VISIBLE when
you do - a default that is safe in every case is one nobody notices firing, which
is how a three-state answer quietly becomes a two-state one. `flow-wave-registry.sh`
renders it on the roster row (`vantage=unknown[route-mailbox]`) for that reason.

**The orchestrator sees it before assigning.** `flow-wave-registry.sh register`
derives vantage once, on the worker's own machine, and STORES it on the role;
`get` and `list` serve what was measured rather than re-deriving it, because a
`get` run by the orchestrator would otherwise measure the orchestrator's own
placement and print it under the worker's name. So `vantage=container[lane1-empty]`
is visible at ASSIGNMENT time, not after the silence.

**A hazard on lane 1 whose status is version-dependent - read the stamps.**
Cross-session message delivery has been observed to kill the receiver's
in-flight *harness background Bash tasks* (upstream
anthropics/claude-code#91139, open; thread read 2026-09-12). Two independent
reports, and they do not describe the same trigger:

| Report | Harness | Finding |
|---|---|---|
| original | 2.1.252, macOS | six kill events across four sessions in ~90 min; only harness-TRACKED tasks die, `nohup`-detached survive |
| second | 2.1.258, Linux | sharper discriminator: the kill lands at the END OF THE TURN the message started, not at delivery, and only when that task is the session's ONLY live background task or subagent; a `setsid` grandchild survives every time |
| same reporter | 2.1.263, Linux | no longer reproducing |

**The `setsid` exemption does not cover the common case in this fleet.**
`/kyle:boot` instructs every Kyle session to arm its mailbox watch *as the
background call itself*, and explicitly forbids appending `&`, because a
detached watch leaves the harness recording the task complete and nothing
re-invokes the session when mail lands (boot skill, line 146, read 2026-09-12).
So a session booted that way has its ONLY wake mechanism in precisely the object
the original report describes as dying - and a deafened session looks identical
to a quiet one from outside. Anyone reading the upstream issue and concluding
the fleet is covered by the `setsid` exemption has it backwards: the boot
procedure mandates the vulnerable shape.

**What was observed here, and why it does not settle the question.** On
2.1.266, 2026-09-12, a worker->orchestrator send was delivered to a receiver
holding a watch in exactly that vulnerable shape. The watch survived, and the
evidence is its **exit code 0** on mail arrival: a task that exits 0 having
delivered its payload cannot have been reaped, whenever the kill window fell. A
liveness check taken at delivery time was also run and is deliberately NOT
recorded - the 2.1.258 report puts the kill 0-13s after the TURN ends, so a
process alive during the turn samples the wrong window and implies a rigour it
does not have.

That is one observation and it does NOT generalize, for three separate reasons,
of which the first and third are each sufficient alone:

1. **This host is not in the default configuration.** It sets
   `CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP=1` (in the environment and in
   `~/.claude/settings.json`), which was already there before any of these
   sessions booted. If the kill path runs through background-shell pressure
   reaping, the mechanism is disabled here and survival is a property of this
   host rather than of 2.1.266.
2. **The upstream discriminator was not deliberately controlled for.** The
   second report puts the kill at turn end, not delivery, and only when the task
   is the session's sole live background task. The receiver reports that its
   watch WAS its sole live background task, so that condition held - but it held
   by circumstance rather than by design, which is weaker evidence than an
   experiment and is recorded as such. This reason alone would not disqualify
   the observation; 1 and 3 do.
3. **It may simply be fixed.** The same reporter stopped reproducing at 2.1.263,
   and this host runs 2.1.266.

**So: routing generalizes, no-kill does not.** That lane 1 resolves and delivers
between independent sessions is a property of the harness and retires the August
premise. That it does not deafen the receiver is, on the evidence available
here, **not measurable on this host** - the most plausible mechanism is disabled
in this configuration. Recording it as "safe on 2.1.266" would be the exact
defect this section exists to correct, one version later.

Practical consequence meanwhile: keep your watch a session-owned background
call (step 4 - `supervise` cannot wake you, #1228); after receiving a
cross-session message, assume your watch may be gone and re-arm rather than
checking; and do not increase lane 1 traffic to a session
whose wake mechanism you have not confirmed.

**Two settings decide whether lane 1 works, and neither is set on this host**
(read 2026-09-12; `~/.claude/settings.json` carries no `crossSessionInbound`,
no `isolatePeerMachines`, no `dialogExpiry`).

- **`crossSessionInbound`** - unset, so delivery falls to a default computed
  from both sessions' permission classes. **Recommended: `accept`**, so that
  delivery does not depend on a default nobody declared and nothing checks.

  **The MECHANISM behind that default is CONTESTED as of 2026-09-12, and the
  justification below should not be relied on until it is settled** (#871
  sweep). Two readings state opposite triggers:

  | Source | Which side triggers holding |
  |---|---|
  | this document, until now | a *prompting* SENDER is held; a bypass receiver delivers |
  | changelog 2.1.224 | a message sent TO a session with BYPASSED permissions is held for approval; messages to other sessions auto-deliver |

  What is NOT in doubt is that the lane works: a bypass-to-bypass message
  between two fleet sessions was received under default settings on 2.1.266
  (2026-09-12). What is in doubt is why, and the reason it stays in doubt is
  worth more than the datum. `success=true` is the START of a send's lifecycle,
  not a verdict: a message queued for approval returns it too. **The sender CAN
  see the rest of it** (2.1.266 / 2026-09-22 / host, #1272): the harness delivers
  an unprompted `[Cross-session delivery notice]` into the SENDING conversation
  when a message is **held** for the recipient user's approval, and another when
  it is **approved and released**, both naming the recipient by the address the
  registry holds. So:

  | state | what the sender sees |
  |---|---|
  | held | a notice: held for approval, not delivered yet |
  | released | a second notice: approved and released |
  | never held | **unobserved** - no one has recorded whether an auto-delivered send emits a notice |

  The third row is the bound: until a never-held send is watched, silence after
  a send is ambiguous between auto-delivered and a notice that has not arrived
  yet, so do NOT read "no notice" as delivered. And a THIRD candidate trigger
  sits beside the two above: on one host the sessions that gate were exactly the
  ones carrying a Remote Control bridge (`bridgeSessionId` present, 8 of 8). That
  is a correlation on one host, not a mechanism.

  Until it is settled, treat the held case as possible in BOTH directions and
  do not rely on a permission class to guarantee delivery - which is the same
  practical advice either reading produces, and is why `accept` is still the
  recommendation while its stated reason is suspended.
- **`isolatePeerMachines`** - unset, so a send beyond this machine leaves
  without approval. Same-machine messages never touch Anthropic servers;
  cross-machine and cloud ones do. `ListAgents` on this host resolves 43 peers,
  most of them Remote Control sessions on other machines, so the set of
  addresses a typo can reach is large and mostly off-box.
  **Recommended: `true`**, making an off-box send a deliberate act rather than
  the default outcome of picking the wrong name from a long list.

  **From inside a container this stops being about typos** (measured
  2026-09-13). The host vantage above is "large and mostly off-box"; the
  container vantage is 49 of 49, because the local half of the address book is
  empty there. Every lane-1 send a containerised session can physically make
  leaves the machine. So this setting is not tidiness for that population - it
  is the only thing standing between a mis-addressed fleet message and
  Anthropic's servers, and it is unset.

These are recommendations recorded for a human to apply, deliberately not
applied by any session. `~/.claude/settings.json` is host state shared by every
session on the machine: a value written there takes effect for all of them, is
not reviewable as a diff, and does not arrive through the change that reviewed
the reasoning. The artifact is fine; the delivery path is what bypasses review.

A containerised session could not apply them in any case: the file is bind
mounted READ-ONLY into the container (measured 2026-09-13). That is a
convenience, not the reason - the reason above is about review, and it would
stand if the mount were writable tomorrow. Noted only so nobody reads the
refusal as a limitation being dressed up as a principle.

**Withdrawn as host-wide values on 2026-09-15 (#870 closed).** The owner's
objection stands on its own: `~/.claude/settings.json` is one file for every
session on the machine, host and container alike, so a single value cannot
express a per-placement choice - `accept` would change interactive host
sessions on a justification the contested-mechanism block above suspends, and
`true` happens to be right in both placements by luck rather than design. The
two recommendations stay recorded here with their reasons; neither is owed as
an edit to that file. Where each now lives: `isolatePeerMachines` is held on
kyle #1008 (its recommendation 4 - containers are already reachable off-box
over Remote Control, and whether they should be is a decision with no home
yet); `crossSessionInbound` for containers is kyle #1161, which measured that a
container loads `--settings session-settings.json` carrying exactly two keys,
`hooks` and `statusLine`, so the scope a container actually reads has nowhere
this value could go today.

**The lane.** Beside the registry, same lifetime, same host-local scope
(`$XDG_RUNTIME_DIR/cc-flow-wave/<wave>/`), one audited helper invoked BARE
(#581 discipline):

```bash
~/.claude/scripts/flow-wave-mailbox.sh send  --to 1 --wave cpp --body-file /tmp/brief.md
~/.claude/scripts/flow-wave-mailbox.sh send  --to orchestrator --from 1 --wave cpp --body "..."
~/.claude/scripts/flow-wave-mailbox.sh read  --role 1 --wave cpp
~/.claude/scripts/flow-wave-mailbox.sh watch --role 1 --wave cpp --timeout 1800 --consume
~/.claude/scripts/flow-wave-mailbox.sh list  --wave cpp
```

(Exit 127 - helper not installed: fall back to
`${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/flow-wave-mailbox.sh}`, else the CPP-checkout
copy; tell the user to run `/flow:repair`.)

- Orchestrator writes to a worker: `outbox-<role>.md`. Worker writes back:
  `inbox-<role>.md` - one file per WRITER, so two workers reporting at the same
  moment never contend, and the orchestrator watches all of them at once with
  `--role orchestrator`.
- Sends APPEND a rev-stamped block; nothing already unread is ever overwritten.
  (`--replace` exists for a box that holds current state rather than a log, and
  still bumps the rev so a replace can never read as already-consumed.)
- `read` prints every message this role has not yet ACKNOWLEDGED (issue
  #815); `--all` additionally re-shows already-acknowledged history, `--peek`
  reads without acknowledging anything so an armed watch still fires - AND a
  dropped tool response leaves the message recoverable through the very next
  read or watch, instead of silently gone. A bare `read` / `watch --consume`
  still acknowledge what they print in the same call, same as before #815 -
  fine for routine traffic. For an assignment or a verdict a dropped response
  must not lose, prefer `--peek` and then a separate, explicit
  `flow-wave-mailbox.sh ack --role <role> --wave cpp --revs <the rev(s) you
  just confirmed you have>` once you actually hold the content - never ack
  before you have genuinely seen it.
- **A mailbox with no watch is not a lane.** The wake is the half that makes
  this different from the ad-hoc 2026-08-11 workaround, which still needed a
  human to say "go read your outbox". Arm the watch (worker step 4 above;
  orchestrator side below) as a background call and let the harness re-invoke
  the session on exit. Where a harness Monitor-style tool is available it works
  equally well - the contract is "something blocks on this box and wakes the
  session", not one specific tool.
- **An unarmed watch is no longer silent (#778), and neither is an EXITED one
  (#801).** `watch` stamps `.watch-<role>` in the wave dir on arm and on every
  poll, and the state fuses that stamp with the live watcher count, so `list`
  reports `armed` / `stale` / `dead` / `absent` / `unknown` per role and the
  roster joins it onto every live entry. One that was never armed reads
  `absent` - the case that cost an hour on 2026-09-05. One that armed and
  exited reads `dead`, with its heartbeat age still shown: that combination is
  what read `armed` before #801 and left three sessions deaf in one wave, one
  of them for ~50 minutes.

The lane is HOST-LOCAL, exactly like the registry. Two sessions on different
machines still have no transport between them; that is out of scope here.

### When there is no address - the bootstrap lanes (issue #672)

`FLOW_WAVE_BOOTSTRAP=deadlock` on `register`, `get`, or `list` means the
address in question is `unknown`. **This is blocked, not pending.** `verify`
needs a transport-observed `from=`, which needs a delivered message, which
needs somebody to already hold an address - so when neither side has one, no
amount of waiting produces it. The 2026-08-11 wave lost ~2 hours to exactly
this, reading a healthy-looking verdict while both sessions stood by.

`FLOW_WAVE_SOCKET_REASON` names the cause, and the two causes differ:

- **`no-sock-dir`** - the socket dir does not exist on this host. It is created
  **lazily**, so this is a point-in-time answer, not a permanent verdict: on
  2026-08-11 the same host had no dir at 07:52 and self-derivation succeeded at
  10:27. Registration is idempotent and re-derives, so the first lane below
  usually just works.
- **`no-match`** - the dir exists but no ancestor pid of this session owns a
  socket in it. A retry alone will not change that; use lane 2 or 3.

**Order the lanes by the evidence in front of you** (#675). `no-sock-dir` does
not distinguish "not yet" from "not this transport", and the two want opposite
first moves. Let the OBSERVED traffic decide rather than a verdict about the
host: if messages are arriving stamped with a non-`uds:` scheme, that is
evidence this host's live transport is not uds, so retrying self-derivation is
unlikely to pay and lanes 2/3 are the better first move. With no such evidence,
`no-sock-dir` really may be the lazily-created dir and lane 1 is the cheap try.
Neither reading is a permanent claim about the host - a host with no dir at
07:52 had one at 10:27, and this wave ran on that host's later state.

Four lanes produce an address without self-derivation:

1. **Re-register.** Re-run the same `register` command. It re-derives and
   adopts a socket that has since appeared (`FLOW_WAVE_SOCKET_SOURCE=self`).
   Only this lane depends on a uds transport.
2. **`register --socket <addr>`** - the manual lane, and the one that works on
   any transport. Pass an address learned by any means (harness env, or the user
   relaying it from the other session), in whatever form that transport stamps;
   an explicit `--socket` always wins (`SOURCE=explicit`).
3. **Mailbox hello (issue #676).** Write the hello to the wave mailbox and arm
   the watch. This does not itself produce an address - a mailbox write carries
   no `from=` - but it is the lane that reaches a counterpart with no address at
   all, and the counterpart's REPLY over the real transport is what `verify`
   needs. Prefer it over lane 4: it needs no human, and it wakes the other side.
4. **User-relayed hello.** The DOCUMENTED LAST RESORT. The user pastes this
   session's `FLOW_WAVE_*` block into the counterpart session; the counterpart's
   reply arrives over the real transport, and its `from=` is what `verify`
   needs. Reaching for this means lanes 1-3 all failed - say so rather than
   quietly making the human the transport, which is how ~2h were lost on
   2026-08-11.

**A failed derivation never downgrades a recorded address.** Re-registering as
the cheap re-brief is safe: if the walk comes back `unknown` while the roster
already holds an address, the recorded one is KEPT and reported as
`SOURCE=preserved`. A known address always outranks `unknown` - you cannot
message `unknown` - which is the #638 trust model read in its other direction.

### Orchestrator side

For a native Codex participant, send the hello/brief through the mailbox (its
`codex queue` wake rides on the send, #2072) and observe the intended worker's
matching reply before confirming the route.
The Claude discovery and watcher details below do not replace that check.

**Registration is order-independent (issue #670).** Workers registering before
the orchestrator is NORMAL practice - a user opens worker terminals first, or a
worker session outlives an orchestrator restart. On registering as
`orchestrator`, and on each `list`, treat every pre-existing unverified LIVE
worker as a PENDING HANDSHAKE (the roster's `[live, unverified]` entries are
exactly this list): initiate contact with each one at its recorded bootstrap
address. The worker's REPLY is its deferred hello, and the reply's
transport-stamped `from=` feeds `verify` below - so verification is reachable
from whichever side makes first contact. A worker whose address recorded as
`unknown` cannot be contacted orchestrator-first; that is the address-bootstrap
gap (#672), not an ordering problem - it waits until either side can produce a
usable address - see "When there is no address" above for the three lanes that
produce one, and pick the lane by the evidence described there.

**On receiving a worker's hello** (or its reply to your first contact),
reconcile the recorded address with the address the transport actually stamped
on that message:

```bash
~/.claude/scripts/flow-wave-registry.sh verify 1 --wave cpp --from <observed-address>
```

Pass the `from=` value VERBATIM, whatever its shape. Two forms seen in the field
(#675) - neither is privileged, and the registry stores either unchanged:

```
uds:/run/user/1000/cc-socks/12345.sock     # unix socket lane
bridge:session_01RLE...                    # Remote Control lane
```

**Trust model (gate condition, #638): the transport-observed `from=` is
authoritative.** Whatever `verify` observes REPLACES what was recorded and
becomes canonical - the reverse never happens, and "flagged but self-derived
kept" is not an outcome. That principle is transport-independent: it rests on
observation outranking assertion, never on which transport did the stamping.

`verify` reports which of two things happened, and the distinction is about
PROVENANCE, not trust: `address_filled` when the recorded value was `unknown`
and observation supplied one (the documented bootstrap fallback succeeding -
unflagged, and the only possible outcome on a transport where self-derivation
cannot run), `mismatch-corrected` when a recorded REAL address was contradicted
(loud, flagged, investigate it). Neither is a lesser grade than `verified`: the
address is transport-observed either way, and the word records how it was
established, never how much to trust it. The output contract below defines both
verdicts in full.

**Claude Code: arm the inbox watch (issue #676).** Native orchestrators use the
bounded native handoff above and report its exact confirmation or pending state.
Before assigning anything through the Claude shell lane, arm the
orchestrator's own watch as a BACKGROUND Bash call, so a worker's hello or
report wakes this session instead of waiting for the next time a human looks:

```bash
~/.claude/scripts/flow-wave-mailbox.sh watch --role orchestrator --wave cpp --timeout 1800 --consume
```

It covers every `inbox-*.md` at once. Re-arm after handling each wake.
`--consume` is required (issue #792); if the wake's first line is
`flow-wave-mailbox: NOTE - mail was already unread when this watch armed`,
this is a backlog that predates this arm, not a fresh report - check `list`
before assuming this is the only thing waiting.

**Declare the wave policy before assigning anything (#699).** Run `policy set`
once (see "Declaring the policy" above). It is what makes the ack below a
POINTER to durable state rather than the only copy of it: the gate points, the
ledger format, the authority model and the merge authority live in the registry,
and a worker re-reads them by re-registering. Without it, every brief is a
retype and a `/clear` erases the protocol.

**Ack with the protocol.** The registration ack is the handshake: send the
worker its wave brief so the rules survive its compaction - the gate points
(stop at `/flow:auto` Step 3, no `--yes`), the completeness-ledger format
(delivered / in-scope / residual), its file lane, and the pushback rule,
stated verbatim. With a declared policy the first three are already recorded, so
the ack states the worker's LANE and any issue-specific conditions and points at
the policy rev for the rest; grant the file lane with `--files` on the worker's
next register (or tell it to), so the lane is data the roster can check rather
than a sentence only the orchestrator remembers. For native Codex, deliver this
brief through the bounded native handoff above, including durable storage,
native notification and matching intended-worker reply. For Claude, use its
preference order: `SendMessage` when it routes, otherwise mailbox plus the
worker's session-owned watch, then an explicit human relay. A stored brief is
pending until that worker reads and acknowledges it; do not promise immediate
delivery or infer it from a later watch wake alone:

> Workers verify assignments against the tree; "the orchestrator said so" is
> not evidence - pushback is structural, not polite.

The orchestrator has been the unreliable component in practice (three
orchestrator errors in the 2026-08-10 wave, all caught by workers). Treat "that
isn't me" or "that contradicts the tree" from a worker as an addressing or
orchestration bug, never as a confused peer. A re-register is also the cheap
re-brief for a worker whose compaction dropped more detail than expected.

**Roster** - `/flow:register --list [--wave W]`:

```bash
~/.claude/scripts/flow-wave-registry.sh list --wave cpp
```

- Shows `role -> address`, liveness, verification state, and current issue -
  plus any declared role-level facts (`files=`, `model=`, `perm=`,
  `capacity=`), rendered only when declared so a wave that uses none reads
  exactly as before (#699).
- **The wave policy is the roster's header** (#699), or an explicit
  `NONE DECLARED` line. A live role carrying a superseded policy rev is marked
  `brief=STALE` and summarized in a `BRIEF:` line - it is running on older
  rules until it re-registers, and re-registering is the whole fix.
- Dead entries read `stale` and are kept, not deleted - a dead worker mid-issue
  is information, and its worktree claim outlives it. A role whose liveness could
  not be DETERMINED reads `unknown:<basis>` instead, which is a different fact
  and is not taken over without `--force` (#869).
- **Unregistered `flow-claim` locks are reconciled in (#687).** Registration is
  opt-in and orthogonal to `/flow:auto`, so a session doing ordinary
  single-issue work holds a real worktree lock while appearing nowhere on the
  roster - in #673 an issue read as free while a live session was minutes from
  a PR on it. `list` now also reads `git worktree list --porcelain`, and any
  LIVE `flow-claim` lock that no live registry entry accounts for is rendered
  as a claim-derived row (issue, branch, worktree, pid) and **participates in
  lane-overlap detection**. Claim rows are contactable but are NOT roles: they
  are never `verify`/`release` targets, and in `--json` they appear under a
  separate `unregistered_claims` key rather than in the roles map.
  - Their address is **observed, never derived**: a socket actually present for
    that pid is reported; otherwise the row says it has no address. Computing
    one from the pid would re-introduce the uds assumption this file dropped.
  - **Coverage bound, stated so it is not mistaken for completeness:** repos to
    scan come from the wave's own LIVE entries, plus an explicit `--repo <path>`.
    A host where nothing is registered has nothing to scan and stays invisible.
    #673 WOULD have been caught, because the orchestrator was registered with a
    repo - that is the shape of the coverage, and the reader should not have to
    guess it.
- **Lane overlap warnings fire on the useful signal only**: same repo + same
  issue, same branch, same/nested worktree paths, or overlapping declared FILE
  LANES between LIVE entries. Sharing a repo alone is the NORMAL wave shape (all
  workers, one repo, separate worktrees) and prints as info, never a warning - a
  warning that fires on the normal case trains everyone to ignore it. Roles that
  have DECLARED NO LANE are exempt from the pairwise checks entirely (#683): the
  `orchestrator`, which never implements and so cannot collide with a lane
  whatever its cwd, and any live role with no issue, no branch, no file lane,
  and a shared-parent cwd. The exemption is announced in the roster rather than
  silent - a skipped check nobody can see is a blind spot, not a quiet win -
  and it lapses the moment the role declares a lane. It is narrow on purpose:
  a declared branch, a genuinely nested worktree, or a granted file lane is a
  lane even with no issue number yet.
- **An overlap check that could not RUN is reported as UNKNOWN, never as
  clean** (#800). The same-issue and FILE-LANE arms compare same-repo pairs, so
  a LIVE role holding a declared lane with an EMPTY repo matches nothing and
  falls out of the report in silence - and silence there is indistinguishable
  from a clean verdict. Such roles are NAMED in the roster, counted in
  `FLOW_WAVE_OVERLAP_UNSCOPED`, and said aloud on stderr; `register` and `get`
  answer the same question per role as `FLOW_WAVE_LANE_SCOPED`. This is
  deliberately NOT fixed by preserving `repo` across a re-register: `repo` is a
  lane fact and lane facts go stale (the #683 trap), so preserving it would make
  a worker that moved repos cry wolf, and would still leave a never-declared
  repo silent. Fail loud instead - an unscoped role becomes visible rather than
  invisible. The branch and same/nested-worktree arms are repo-independent and
  are unaffected.
- **File-lane overlap is EXACT-MATCH on declared paths** (#699), not glob
  expansion, prefix guessing, or realpath resolution - with ONE exception since
  #985: a declared DIRECTORY contains the paths under it, anchored on a
  separator (see "A declared directory contains the paths under it" above). Two lanes that mean the
  same directory but spell it differently do not collide here - declare the same
  string on both sides. The narrow rule is deliberate: a comparison that guesses
  invents collisions nobody declared, and this warning has to be believed to be
  worth having. Every real collision in the reference wave was file-level (two
  workers in `register.md`, two PRs regenerating `codex/skills/**`, one issue
  whose fix lived in another worker's file), and all of it was managed by the
  orchestrator holding paths in prose and checking by hand.
- **`FLOW_WAVE_BOOTSTRAP=deadlock`** counts LIVE roles with no address. Those
  are unreachable from either direction, so the orchestrator-first contact
  above has no target for them either - work the bootstrap lanes before
  assigning anything to those roles (#672).

**Addressing rule: registry-address-only.** Address workers exclusively by the
address the registry holds, in whatever form the transport stamped it, via
`SendMessage`. Never address by `ListAgents` display names (`projects-xx`) -
those labels do not map to roles AND they mutate mid-session, so a send that
worked once can silently reach the wrong session later; name-addressing is the
misrouting failure this command exists to remove. The rule was written as
"socket-only" (#675); the intent was always "not by display label", never a
claim that the address must be a socket.

The mailbox lane (#676) does not weaken this rule - it obeys it from the other
end. A mailbox is addressed by ROLE, the same declared identity the registry
keys on, so `send --to 1` reaches whoever holds role 1 in this wave and cannot
be misrouted by a label that changed since the last send. It is the registry's
addressing model with a delivery mechanism attached, not a second addressing
scheme.

### Release - `/flow:register --release`

Native sessions report their pending/acknowledged assignment disposition and
release their registry role; watcher probes below apply only to shell watches
they actually own. A native release does not prove any shell watcher stopped.

```bash
~/.claude/scripts/flow-wave-registry.sh release 1 --wave cpp
```

Run on leaving the wave. Release clears the role's lane - issue, PR, branch,
base, diff and files - and keeps what it held under `released_lane`, so the row
stays auditable without reading as a current claim (#1222). Re-registering onto
a different issue or repo likewise resets each lane fact the call omits.
Sessions that die without releasing are caught by
staleness detection; their entries persist as `stale`. Releasing a role owned by
another LIVE session refuses without `--force`.

**A stand-down report's "watch stopped" / "lane released" claims must be
PROBED, never stated from memory (Nit Store, issue #1402).** A real incident:
a worker's final report said "Watch: stopped at stand-down" and "Lane:
RELEASED" while its armed watch was still running (reparented, outliving the
session) and the registry still showed `released=false` for it, because both
claims came from what the worker believed it had done earlier, not from
checking. A different session then reads that report as evidence of cleanup.
Before writing either claim:

- Quote `release`'s own emitted verdict (`FLOW_WAVE_REGISTRY: released`), not
  a recollection of having run it.
- Quote `watch --status --role <role> --wave <wave>`'s `FLOW_MAILBOX_WATCH_STATE`
  line and confirm it reads `dead` or `absent` - anything else means a
  listener is still live and the "stopped" claim is false.

**Liveness is decided by the process table, on every transport** (#675, #689,
#869). The proof is the recorded pid on the recorded host - but `kill -0` has
TWO failure modes behind ONE return code, and they are opposite answers rather
than degrees of one:

| errno | meaning | verdict |
|-------|---------|---------|
| `ESRCH` | no such process | **gone**. Definite. |
| `EPERM` | not permitted | the process **exists**; we merely may not signal it. Positive evidence of life. |

`/proc/<pid>` is consulted first where it exists, because it answers directly:
the kernel keeps an entry for every live process whoever owns it.

This SERVES #675's purpose with a correct instrument rather than reversing it.
#675 introduced a socket-file second factor to cover "a pid the helper cannot
signal" - that is the EPERM row above, now answered by evidence about the
process itself. What is retired is only the mechanism: a socket FILE could
override a definite `ESRCH`, because the kernel does not unlink a unix socket
when its owner dies, so a SIGKILLed session read `live` for as long as the file
sat on disk. #675 never claimed that; it was a bug in the mechanism.

**The #689 asymmetry is gone, not documented.** #689 recorded that only `uds:`
addresses have a file to stat, so other transports got one factor - "a property
of the design, not an oversight". Errno needs no socket, so every transport now
gets the same primary evidence and the asymmetry has no remaining cause.

The socket file survives as CORROBORATION only, reported in
`FLOW_WAVE_LIVENESS_BASIS` and never changing a verdict.

**On a host with no `/proc`, the errno is read from `kill`'s message text.**
That is prose, not a fact, and `strerror()` is translated: the lookup pins
`LC_ALL=C` so the common case is deterministic, but a message this code does not
recognise resolves to `unknown` rather than to a wrong answer. The corner is
narrow - `/proc` is consulted first, so this runs only where there is none - and
it degrades in the safe direction, since `unknown` refuses a takeover instead of
inventing life. Stated here because a documented contract that silently depends
on the operator's locale is the same species of unstated assumption #869 exists
to remove.

**`unknown` is a third state, not a polite `stale`.** A host that can neither
read `/proc` nor classify `kill`'s errno has an UNENUMERABLE process table, and
rounding that down to "dead" is the mistake the sibling mailbox refused when it
moved off pid liveness (#814): never checked and checked-but-undecidable are
different facts. A role whose owner reads `unknown` is **not** taken over
without `--force` - only a PROVEN death frees a role, because not knowing an
owner is gone is not the same as knowing it is. The refusal and the forced
takeover both name the basis.

**pid EXISTENCE is not pid IDENTITY (#1094).** Everything above answers "does a
process with this number exist", never "is it the SAME process this entry
recorded" - a registered pid that exits and is later reused by the kernel for
an unrelated process reads `alive` either way, exactly as genuinely as the
process that actually registered it. `register` also captures a **start-time
witness** (`pid_started`, `/proc/<pid>/stat` field 22, clock ticks since boot)
for the pid it records; a later liveness check compares the CURRENT process's
start time against that recorded one, and a mismatch means the pid was
recycled - the role is actually gone, not alive, whatever `kill -0`/`/proc`
existence alone would say. This closes the gap without a lifetime `flock` or a
persistent daemon: `register` is a one-shot invocation with nothing that could
hold a lock for the life of the session it records, unlike the sibling
mailbox's `supervise`, which can because it explicitly forks one.

**A blank witness is never read as a match.** Every registry entry that
predates #1094 has no `pid_started` field at all, and treating "never
recorded" the same as "recorded and equal" would report the strongest basis
this instrument can give - `pid-present` - for every one of them, on no
evidence at all. `FLOW_WAVE_LIVENESS_BASIS` therefore carries four distinct
values for a pid that currently exists, not two:

| basis | meaning |
|-------|---------|
| `pid-present` | exists, AND its start time matches what was recorded - identity confirmed |
| `pid-present-witness-absent` | exists, but the entry has no recorded witness to compare against - identity **not** confirmed either way |
| `pid-present-witness-undeterminable` | exists, but the CURRENT start time could not be read - identity not confirmed |
| `pid-recycled` | exists, but its start time does NOT match what was recorded - a different process now holds this number |

Only `pid-recycled` reads `stale`; the other three all read `live` -
deliberately, not by the errno table's "only a proven fact promotes" default.
The witness can only ever ADD a positive finding (a proven mismatch); it never
subtracts one. `pid-present-witness-absent` and `pid-present-witness-undeterminable`
are both "no evidence either way", and no evidence of recycling is not evidence
of anything - reporting `unknown` for them would not give any reader a new
decision to make, since every consumer of `liveness_of` (five call sites, as of
#1094) tests it as a plain `= "live"` binary; it would only silently reclassify
every entry written before this field existed, fleet-wide, from live to
not-live. The basis still carries the distinction for anyone who reads it,
exactly as `ManagedSession.credential_state` does - the careful reader consults
the field, the binary reader consumes the word.

## Output contract

Every verb ends with a machine-readable verdict:
`FLOW_WAVE: registered | updated | refused | released | listed | verified |
address_filled | mismatch-corrected | free | unknown | policy_set |
policy_shown | policy_absent | error`, preceded by `FLOW_WAVE_*=` detail lines.
Exit 1 = refused (live-owner conflict), exit 2 = usage error, else 0.

`policy_absent` is a STATE, not a failure, and exits 0 (#699) - a wave that has
not declared its policy yet is a normal early condition, and the point is that
it is visible rather than implicit. A new verdict must never become a new exit
code, or a `set -euo pipefail` caller aborts on it; that is the #674 rule, kept.

`verify` splits its non-matching outcomes (#674). `address_filled` means the
recorded address was `unknown` and observation SUPPLIED one - the documented
bootstrap fallback succeeding: no warning, `address_mismatch` stays false, and
`list` renders `filled`. It is a fully verified state, not a lesser grade than
`verified` - the address is transport-observed either way, and the word records
how it was established, never how much to trust it. `mismatch-corrected` is
reserved for a recorded REAL address CONTRADICTED by the observed one, which
stays loud and flagged. Both keep the observed address as canonical (trust model
unchanged); neither changes the exit code, which stays 0.

Three detail lines describe the address itself (#672), so an unaddressed
session is never reported as a healthy pending handshake:

| Line | Values |
|------|--------|
| `FLOW_WAVE_SOCKET_SOURCE` | `explicit` (`--socket`) / `self` (derived) / `preserved` (derivation failed, recorded address kept) / `unknown` (no address) |
| `FLOW_WAVE_SOCKET_REASON` | `-` / `no-sock-dir` (no socket dir on this host - see the lane-ordering note above before assuming a retry helps) / `no-match` (dir exists, no ancestor socket) |

Both keys carry `SOCKET` for historical reasons and are published contract, so
they are not renamed (#675). `SOURCE` describes any address whatever its
transport - only the `self` value implies uds, since self-derivation is the one
uds-specific step. `REASON` is inherently uds-specific: it explains why a
socket-file guess failed, and is `-` when no guess was needed.
| `FLOW_WAVE_BOOTSTRAP` | `ok` / `deadlock` (the address is `unknown`, so `verify` cannot fire - blocked, not pending) |

Wave-policy detail lines (#699), emitted by `register`, `get`, `list` and
`policy` - present or absent, so a consumer can always tell "no policy declared"
from "this call does not report policy":

| Line | Values |
|------|--------|
| `FLOW_WAVE_POLICY` | `declared` / `absent` |
| `FLOW_WAVE_POLICY_REV` | current revision (`0` when absent); every `policy set` bumps it |
| `FLOW_WAVE_POLICY_AUTHORITY` | `implement` / `file-issues-only` |
| `FLOW_WAVE_POLICY_AUTHORITY_MODEL` | `orchestrator-only` / `user-and-orchestrator` / `user-only` (the narrowest, #1026) |
| `FLOW_WAVE_POLICY_DRIVER` / `_GATE` / `_LEDGER` / `_MERGE_AUTHORITY` / `_DEPLOY` / `_REPO` / `_TS` | free text as declared |
| `FLOW_WAVE_POLICY_MERGE_STRICT` / `_TS` / `_AGE` / `_STALE` (#1026) | the branch-protection reading, when it was taken, its age in seconds, and whether it has expired (`yes` / `no` / `unknown` = declared but UNSTAMPED, so not datable and therefore not fresh / `-` = nothing declared). The stamp travels with the value everywhere the value does |
| `FLOW_WAVE_MERGE_STRICT_SUPPRESSING` (`list`, #1026) | `yes` / `no` - whether the declaration was still usable enough to switch starvation detection OFF. Differs from `FLOW_WAVE_MERGE_STRICT` exactly when a `no` has gone stale, which is the case worth seeing |
| `FLOW_WAVE_FILES` / `_DROPPED` / `_ADDED` (`register`, #1026) | the lane as now recorded, and what this registration dropped from / added to it. `-` for none. `--files` REPLACES, so a drop is the routine hazard this reports |
| `FLOW_WAVE_DRIVER` / `_SCOPE` / `_WEB` / `_CONTAINER` / `_META` / `_CANNOT` | the role's own driver and its #783 capability fence. Emitted by `get` **and by `register`** (#1026), so a declaration can be read back by whoever made it |
| `FLOW_WAVE_BRIEFED_REV` | the rev THIS role was briefed on (`register` / `get`) |
| `FLOW_WAVE_BRIEF` | `current` / `stale` / `none`. `stale` = the policy was amended after this role registered; re-register to take the re-brief |
| `FLOW_WAVE_LIVENESS` | `live` / `stale` / `unknown` / `released`. An entry recorded on ANOTHER host is `unknown` with basis `other-host` (#1014): this host cannot observe a remote pid, so `register` and `release` refuse it without `--force`. It read `stale` until #1014, which let any session on this host take it over silently |
| `FLOW_WAVE_LIVENESS_BASIS` (#869, #1094) | WHICH RULE decided the liveness, so a proven death is never read as an undecidable one: `pid-present`, `pid-gone`, `pid-recycled`, `pid-present-witness-absent`, `pid-present-witness-undeterminable`, `other-host`, `released`, `self`, or `pid-undeterminable-{socket-present,socket-absent,no-socket-proof,no-address}`. The socket-file terms record CORROBORATION of an already-undeterminable pid - they never promote it to `live`. `pid-present` now additionally requires a matching start-time witness - see below |

Two lane-scoping lines (#800), so an unknowable overlap answer is never read as
a clean one:

| Line | Values |
|------|--------|
| `FLOW_WAVE_LANE_SCOPED` (`register`, `get`) | `yes` (a repo-scoped lane fact is declared and a repo is recorded) / `no` (a lane is declared with NO repo - it cannot be compared with anybody) / `-` (no repo-scoped lane fact declared, or the `orchestrator`, which the pairwise checks exempt) |
| `FLOW_WAVE_OVERLAP_UNSCOPED` (`list`) | count of LIVE roles whose declared lane could not be overlap-checked. Emitted as a VALUE on every `list` exit - including `0`, the empty roster, and `--json` - so a consumer can tell "none" from "this call does not report it". A non-zero count means the roster is NOT a clean verdict |
| `FLOW_WAVE_DRIVER_UNDECLARED` (`list`, #1026) | count of LIVE non-orchestrator roles running an undeclared driver **under a wave that declared one**. `-` when the wave declares no policy driver - not `0`, which would claim a measurement nobody took. A wave-level driver is inherited doctrine, not a stored per-role value, so a worker quietly running something else produces a byte-identical roster row |
| `FLOW_WAVE_LANE_UNGRANTED` / `_UNCLAIMED` (`lane-check`, #1026) | the declared lane versus the grant that authorised it. `-` when no `--granted` was passed. `UNGRANTED` refuses (exit 1); `UNCLAIMED` is loud and counted but never blocks |

Neither changes an exit code: advisories add lines, never exit codes (#674), or
a `set -euo pipefail` caller aborts mid-script.

`list --json` gains a `wave_policy` sibling key when a policy is declared -
alongside `unregistered_claims` and for the same reason: roles are top-level
keys, so policy is hung beside them rather than nested, and the key appears only
when there is something to report, so a wave without a policy emits
byte-identical JSON to before. The same caveat the #687 precedent accepted
applies: a role literally named `wave_policy` would collide.

## Notes

- This command is the address-exchange half carved out of #637; the assignment
  loop, gate judging, and lane-disjointness ENFORCEMENT live there. This
  command only records lanes and warns on overlap.
- Registration is idempotent for the owning session: re-running refreshes the
  entry (new issue/branch/cwd) without ceremony.
- Roles are free-form labels; `orchestrator` is just a role, so workers can
  `get orchestrator` to discover where to send their hello - or learn it is
  not there yet and defer the hello to first contact (#670).
- The wave policy covers declared STATE (#699). Its companion #701 covers state
  TRANSITIONS - gate verdicts, lane grants, merge authorizations - and the two
  carry the same load-bearing caveat: a declared policy or a reserved token that
  nothing reads back is decoration, and its broken version is indistinguishable
  from its working one. Which is why every field here has a named reader. The
  two WORKER-emitted tokens, `PUSHBACK` and `LEDGER`, are documented above under
  "What a worker EMITS"; the orchestrator-emitted rest live in `wave.md`.
- The helper needs `jq` (already a CPP bootstrap prerequisite).
