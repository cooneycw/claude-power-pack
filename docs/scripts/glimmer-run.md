# glimmer-run.py

Runner for `/glimmer:ask`, `/glimmer:code_review`, `/glimmer:status`, and
`/glimmer:exec` against Glimmer, the model the owner hosts (#2255, #2256, epic
#2253). It starts Claude Code as a child against the Glimmer endpoint (or
probes readiness directly for `status`) and writes a `0600` packet only when
every check for that verb holds.

**What a packet establishes, and what it does not.** The claims are kept to
what a Python wrapper around an unsandboxed command-line tool can decide:

- The child was offered exactly Read, Grep and Glob, and the run contains no
  call to any other tool.
- The fingerprints of the checkout and of the read-only snapshot were the same
  after the run as before.
- Every reply in the stream names the model that was asked for, and the answer
  is the model's last reply.

It does not establish that nothing was written anywhere else, that the child
read only the snapshot, or that the model is what the endpoint says it is. The
packet carries the same statement.

```
glimmer-run.py ask           --output PACKET [--root DIR] [--effort LEVEL] < question
glimmer-run.py code-review   --output PACKET [--root DIR] [--base REF] [--effort LEVEL] < context
glimmer-run.py status        [--json] [--model ID] [--preflight-timeout SEC]
glimmer-run.py exec          --output PACKET [--stream-output JSONL] [--cwd DIR] [--permission-mode MODE] < prompt
glimmer-run.py validate      --input PACKET
glimmer-run.py validate-exec --input PACKET
```

Exit 0: answered, ready, or valid (`0600` packet written outside the checkout
or `--cwd` for `ask`, `code-review`, and `exec`). Exit 3: refused or not ready
(`GLIMMER_RUN: refused (<name>: <detail>)`, or `GLIMMER_STATUS: not_ready` /
`ready: false` for `status`), and no packet is written. A refusal says nothing
about what the child did: `source-changed`, for one, means something DID write
into the checkout. `--timeout` (`1..3600` on `exec`, `1..86400` on
`ask`/`code-review`) and `--preflight-timeout` (`0 < s <= 60`) are validated
before `argparse`, so negative, non-finite, missing, or duplicate values exit 3
(`timeout-invalid`).
Exit 2: usage error. The last line on stderr is `GLIMMER_RUN_EXIT=<n>`.

The measurements behind every choice here are in
[the qualification](../measurements/glimmer/2027-01-01-qualification.md),
[the read-only runner's live evidence](../measurements/glimmer/2027-01-01-runner-live.md), and
[the status and exec live evidence](../measurements/glimmer/2027-01-01-status-exec-live.md).

## It runs from a CPP checkout only

The script imports `lib/glimmer_run.py`, which imports the shared machinery
from `lib/claude_run.py` in the same bundle: the snapshot, both fingerprints,
the safe temporary directory, the prompt and patch construction, the packet
writer and the findings check. Nothing in `lib/claude_run.py` was changed, and
nothing Claude-specific is taken from it - the stream parser, the version
check and the child process runner are Glimmer's own.
`tests/test_glimmer_run.py` names every imported function and fails if one
disappears or changes its parameters.

Installing the script under `~/.claude/scripts/`, with an integrity check that
covers both library files, is #2259. Until then the command documents run it
from the checkout.

## The endpoint

- It comes from `GLIMMER_BASE_URL`. The session's `ANTHROPIC_BASE_URL` is never
  read: `/copilot:*` uses that variable for its own gateway, and a session may
  itself be running on Glimmer.
- It must be a loopback address. With a placeholder credential, a wrong URL
  would send the prompt and the source to whoever answers. A name is not
  trusted by its spelling: `localhost` is resolved, counts only if every
  address it resolves to is loopback, and is then replaced by one numeric
  address for both the preflight and the child, so the two cannot resolve it
  differently. `127.0.0.1` is taken when the name offers it, because an
  `ssh -L 127.0.0.1:...` forward listens on IPv4 only. Port 0 is refused, and
  so is `https` with a loopback host name (pinning the name to its address
  would break certificate checking): use a numeric address. Under
  `--allow-non-loopback`, an `http` host name is pinned to its resolved numeric
  address so preflight and the child connect to the same host, whereas an
  `https` host name is kept as spelled for TLS certificate verification. A name that cannot be
  resolved in time is its own refusal (`endpoint-unresolved`): not knowing
  where a name points is not the same as knowing it points elsewhere, and the
  message does not suggest the override.
- `--allow-non-loopback` overrides the check. It is a flag only - there is no
  environment variable for it. A packet for an endpoint that is not loopback,
  which only the flag allows, records `loopback: false` and
  `non_loopback_override: true`, and its `network` label reads
  `NON-LOOPBACK endpoint by explicit override, unattested`, never "local".
  The flag given with a loopback endpoint changes nothing and is not
  recorded: the field says where the prompt went, not which flags were typed.
- The runner's own output never contains the address: not its refusal
  messages, and no packet field that the runner fills in. The packet's label
  is `GLIMMER_BASE_URL (value withheld)`, and what the endpoint lists at
  `/v1/models` is counted, not repeated.
- **A relayed answer may name the endpoint on the read-only verbs.** On `ask`
  and `code-review`, the answer is the model's text and is passed on as it is;
  the runner does not scan it, and does not scan a server's error message
  quoted in a refusal. An earlier version tried to, and failed review three
  times in three different ways: a loopback address with a port is not a secret
  worth a guarantee that keeps leaking. On `status` (which runs no model
  conversation) and `exec`, configured and normalized endpoint spellings are
  withheld from status output and `exec` refusal diagnostics and refused in
  `glimmer-exec/1` packets (`endpoint-echo`), though arbitrary model
  rephrasings cannot be ruled out.
- `GLIMMER_MODEL` names the model; the default is `glimmer`.

## Preflight

One `GET /v1/models` under one deadline (`--preflight-timeout`, default 5
seconds), which also covers resolving a host name and nothing else: it starts
after the local work on the repository, which can be slow and is not the
endpoint's doing. The whole of it runs in a
short-lived process of its own, and that process is killed when the time is
up: resolution, the connection, headers that never finish and a body that
never ends all stop at the same moment, and nothing is left running.

Three distinct refusals, by definition:

| Refusal | Meaning | How it was tested |
|---|---|---|
| `unreachable` | no COMPLETE response arrived in time: no connection, a status line whose headers never finish, or a body still arriving | stub, and live: the GET fails at once when the forward is closed |
| `not-ready` | a complete response that is not a usable model list: HTTP 503 or any other non-200, a body shorter than it declared, an unreadable or empty list | stub only |
| `model-not-served` | a complete list that does not contain the model id | stub only |

A server that sends `503` and then never finishes its response is
`unreachable`, not `not-ready`: until a response is complete, nothing is known
about it.

`not-ready` is a definition. That such an endpoint is a model still loading is
an inference: producing the real state means restarting the model, which was
not done.

## What the child is given

- **Argv:** the read-only shape qualified in #2254. Only Read, Grep and Glob
  are offered; Edit, MultiEdit, Write, NotebookEdit, Bash, WebFetch, WebSearch
  and Task are removed; no MCP servers, hooks or slash commands; the prompt on
  stdin.
- **Environment:** built from empty. Only `PATH` comes from the caller. `HOME`
  and `CLAUDE_CONFIG_DIR` are a fresh private directory. The Anthropic
  variables are set for the child alone. `CLAUDE_CODE_MAX_CONTEXT_TOKENS` is
  pinned to 262144, because without it the harness assumes 1,000,000.
  `MAX_THINKING_TOKENS` is never set.
- **Credential:** a random value made for each run, not a fixed word. The run
  refuses (`credential-echo`) if it appears in the child's output, and an
  ordinary word would refuse honest runs.
- **Effort:** `--effort` takes `low`, `medium`, `high` or `xhigh` and is checked
  before launch. Glimmer rejects `max`, and the harness silently turns an
  unknown value into `high`, so nothing downstream would catch a mistake.
- **Claude Code:** 2.1.358 or later, the only version with a captured run. It
  is the `claude` found on the caller's `PATH`; the script has no flag to name
  another executable.

## Read-only: two layers, neither a sandbox

1. The child has no tool that writes, runs a shell, reaches the web or starts
   a subagent, and a run in which the model asks for one is refused.
2. Committed HEAD is materialised read-only outside the checkout, and the
   checkout and that snapshot are fingerprinted before and after the run. A
   change to either refuses (`source-changed`, `snapshot-changed`).

A write outside the checkout and the snapshot, by a tool the argv did not
remove, would not be seen by the fingerprints. The packet says so. No sandbox
is available on the hosts this was measured on.

`code-review` refuses a dirty tree, because it reviews committed content.
`ask` allows one and records `source.dirty`. Committed symlinks and submodules
are not copied into the snapshot; the packet lists them under `source.omitted`.

## Stream validation

The run is accepted only if the stream is one conversation, started on the
requested session and model, ending in exactly one `result`.

- **Error shapes are recognised first.** An HTTP error from the endpoint
  (`api-error`) and auto-compact thrashing (`context-thrashing`) each carry the
  server's or the harness's own message. They are checked before the model id,
  because an API error's assistant record names the model `<synthetic>` and its
  usage is empty. The runner does not retry a 400 and does not strip fields:
  the harness has already sent a rejected request four times by then.
- **The child must have been offered exactly Read, Grep and Glob.** A shorter
  or longer list refuses (`tools-not-read-only`).
- **The answer must be the model's final reply.** In every captured run the
  terminal record repeats the text of the model's last reply, the one after
  its last tool result. An answer that is not that text, including a remark
  the model made before a tool call, refuses (`answer-not-from-model`).
- **Order and roles.** A conversation record before the run's init record, or
  a record whose message carries another role than the record's own type,
  refuses (`stream-malformed`).
- **A server-side tool counted in the result refuses** (`tool-not-offered`).
  A web search or fetch that runs on the server leaves no tool call in the
  stream, only a count in the result's usage; a count above zero refuses.
- **Any call to a tool outside the three refuses the run**
  (`tool-not-offered`), whatever the call's result. The harness normally
  answers such a call with "No such tool available" and nothing happens. But
  telling that apart from a tool that ran and then failed means proving a
  negative from the text of an error, and three review passes each found
  another way to get that wrong. So the runner does not try. The cost is real
  and stated: an honest run in which the model merely asks for a removed tool
  is refused too. Nothing is claimed about such a run; ask again. How often it
  happens is measured in the runner's live evidence.
- **Read calls are checked, as a best-effort refusal and not as confinement.**
  The child reads with the caller's own file permissions, exactly as the
  `/copilot:*` child does; nothing here is a credential-read sandbox. What the
  runner does is refuse a run (`read-call-not-accounted-for`) whose Read, Grep
  or Glob call it cannot account for from the stream's text. The rule is
  lexical, total and deliberately blunt, and nothing is resolved (the snapshot
  is gone by the time the stream is read):
  - arguments that are not an object refuse (`stream-malformed`);
  - a key the tool is not known to take refuses. The known keys are Read:
    `file_path`, `offset`, `limit`, `pages`; Grep: `pattern`, `path`, `glob`,
    `output_mode`, `-A`, `-B`, `-C`, `-n`, `-i`, `context`, `type`,
    `head_limit`, `offset`, `multiline`; Glob: `pattern`, `path`;
  - a path-like argument (Read's `file_path`, Grep's `path` and `glob`,
    Glob's `path` and `pattern`) refuses if it is empty, contains `~`, a `..`
    component or a brace, or is absolute and not the snapshot or under it;
  - one exception: Grep's `glob` filter may use braces when it has no slash
    (`*.{ts,tsx}`), because a filter with no slash can only select names;
  - Grep's `pattern` is a regular expression and is not checked as a path;
  - the child must report the snapshot as its working directory.
  The check applies whether or not the call returned an error. It will refuse
  some honest runs; how often is in the runner's live evidence. Whatever such
  a call returned has already gone to the endpoint: the refusal stops the
  answer being relayed and says that nothing is claimed.
- **Nothing is skipped.** A system record of a kind not seen in a qualified
  run, a block in a user record that is neither a tool result nor text, a
  reply whose text is not a string, a usage record that is not an object: each
  refuses (`stream-malformed`). A child that reports Anthropic as its server,
  an API key, or a permission mode other than the default refuses
  (`harness-state-unexpected`).
- A permission denial recorded in the stream or in the result refuses the
  run (`permission-denied`): under this argv there is nothing to ask
  permission for. The refusal says only that a permission was denied. It does
  not say which tool was asked for or whether that tool was offered.
- Every tool call must have exactly one result (`unpaired-tool`). A subagent
  refuses (`subagent`). A run with no reply from the model refuses
  (`no-model-reply`), as does a reply from any other model (`model-mismatch`)
  or a conversation record that does not name the session
  (`session-mismatch`).
- **A run must end with exactly one result record** (`stream-incomplete`).
  Several result records in one run have been seen with background subagents;
  the runner refuses such a run and never picks one of them.
- **The version that ran must be the version that was checked**
  (`version-mismatch`): the stream's own version against `claude --version`.
- **A slow server is its own refusal.** A child that does not finish within
  `--timeout` (default 900 seconds) is `timeout`, distinct from `unreachable`
  and `not-ready`. On a shared server a long context elsewhere can slow every
  other request; raise `--timeout` for large work.

## Code review

The prompt carries the committed diff against `--base`, the shared review
policy, and the `/codex:code_review` output contract, as
`scripts/codex-review-run.sh` asks its own reviewer for it: a `## Findings`
section of `### [SEVERITY] title` blocks, each with `Kind`, `File`, `Issue`
and `Suggestion`, and a `## Red cases` section. A Glimmer review goes where a
Codex one would, so a reader should not have to know which model wrote it.

The answer is checked in two steps:

1. The shared parser in `counter-model-receipt.py`: a `## Findings` section
   that is clean or a list of severity blocks, every one with a `Kind` from
   the canonical vocabulary. Anything else refuses (`review-malformed`).
2. What that parser does not check, checked here: every finding has exactly
   one `Kind`, `File`, `Issue` and `Suggestion` line, and its `File` is
   `<path>:<line>` with a positive line number, optionally a range, bare or
   in a pair of backticks (a path with spaces or colons must be quoted)
   (`review-missing-field`); and there is exactly one `## Red cases` section
   with content (`review-missing-red-cases`). CommonMark fenced code blocks
   (three or more backticks or tildes, closed only by a fence of at least the
   opening length) are not read as report headings or finding fields, while a
   `## Red cases` section whose concrete input is itself a non-empty fenced
   block is accepted.

A malformed answer is never passed through. The runner does not rely on
`response_format` or a forced tool choice.

`/claude:code_review` sends a shorter shape (`Location`, `Kind`, `Detail`,
`Fix`, no red cases). That text comes with the prompt this runner builds from
`lib/claude_run.py`, and is replaced before the prompt is sent. The review
policy is carried here as a byte-identical copy, pinned by
`tests/test_review_circuit_breakers.py`.

The check is of shape. It does not establish that any finding is true. The
review is advisory and writes no counter-model receipt (#2258).

A large diff needs `--timeout` above the default 900 seconds: a live review of
a 2,291-line change took 993.

## The packet

`glimmer-run/1`, a new file at mode 0600 outside the checkout:

- `answer`, `command`, `session_id`, `effort`, `claude_code_version`
- `model`: the requested id, that the endpoint listed it, how many ids the
  endpoint listed, and the id in the stream
- `endpoint`: the withheld label, `loopback`, `non_loopback_override`
- `network`: `local endpoint, unattested`, or the override label above
- `provenance`: the served id is self-reported by an endpoint the operator
  controls, and a loopback address can be the local end of a forward to any
  machine. Nothing is attested.
- `tools` (read tools only) and `model_replies`
- `read_only_proof`: the statement of what was shown and what the fingerprint
  leaves out, the tools offered and removed, the snapshot digest,
  `sandbox: false`
- `source`: HEAD, `dirty`, `omitted`; for a review also the base and the
  patch digest

`validate` is a reader of the read-only packet in its own right. It rejects
`glimmer-exec/1` packets, re-checks the `glimmer-run/1`
shape, that neither it nor any record inside it has a field the runner does
not write, that the nested records agree with each other (the network label with the endpoint record,
every recorded tool being one of the three, `model_replies` consistent with tool use, the digests' format, the model id's plain-identifier shape, a version-4 session id, a
version at or above the qualified floor written the way the runner writes it,
an effort the runner can write, a full commit id, the usage fields, and that
an `ask` packet carries no review evidence), and, for a
review, the answer itself against the contract: the `validated` flag is not
trusted. It prints one line. It cannot re-check that the run happened.

## Status (`glimmer-run-status/1`)

`glimmer-run.py status [--json]` checks readiness without starting an agentic
conversation and without echoing `GLIMMER_BASE_URL` or raw server response
bodies. Exit 0 means `ready: true` (`reasons: []`); exit 3 means
`ready: false` with one or more reasons from the closed set `STATUS_REASONS`:
`claude-absent`, `claude-too-old`, `scratch-inside-checkout`,
`scratch-unavailable`, `model-invalid`, `endpoint-unset`,
`endpoint-invalid`, `endpoint-not-loopback`, `endpoint-unresolved`,
`unreachable` (tunnel down or no complete response within deadline),
`not-ready` (HTTP 503 or non-200 / unusable `/v1/models` list, as while vLLM
is still loading), and `model-not-served`.

Whenever `/v1/models` could not be read (`endpoint-unset`, `endpoint-invalid`,
`endpoint-not-loopback`, `endpoint-unresolved`, `unreachable`, or `not-ready`),
`model.state` is `"unknown"`, never `"missing"`. `"missing"` is reported only
when `/v1/models` returned a valid non-empty list of ids that omitted the
requested model. `network` distinguishes confirmed loopback
(`local endpoint, unattested`), explicit non-loopback override, rejected
non-loopback (`non-loopback endpoint (rejected; --allow-non-loopback not set)`),
and unresolved posture (`unknown (endpoint not resolved)`).

## One-shot execution (`glimmer-exec/1`)

`glimmer-run.py exec --output PACKET [--stream-output JSONL] [--cwd DIR]` runs
Claude Code once in `--cwd` (default `.`), which may be a git checkout
(committed or unborn `HEAD`), a linked worktree, or an empty non-git directory
(`git` is not required on `PATH` when `--cwd` is outside every git repository).

- **Environment and cleanup:** same empty-built environment allowlist, per-run
  random token, `0700` private `HOME`/`CLAUDE_CONFIG_DIR` outside every
  checkout, bounded stdin/stdout/stderr, and whole-process-group `SIGTERM` +
  `SIGKILL` cleanup as the read-only verbs. Default `--timeout` is `1800`
  seconds (`1..3600`), tuned for ~50 tok/s local throughput.
- **Permission mode and tools:** `--permission-mode` accepts `acceptEdits`
  (default), `bypassPermissions`, or `default`. `WebFetch` and `WebSearch` are
  denied by argv and refused in the stream (`tool-not-offered`). Subagents
  (`Task` / `Agent`) and recorded `permission_denials` are permitted and
  accounted for.
- **Network and sandbox posture:** child `Bash` and file tools run as the
  calling user with **no OS sandbox**. `glimmer-exec/1` states this plainly in
  `network` and `execution_posture` (`sandbox: false`,
  `requested_permission_mode`, `observed_permission_mode`).
- **Artifacts and validation:** `--output` writes a `0600` `glimmer-exec/1`
  packet outside `--cwd` and any enclosing git checkout (including
  `endpoint.base_url_sha256` and, inside a git repository, pre/post `HEAD` or
  `null` when unborn, dirty flags, and post-exec `tree_after` computed via a
  disposable `GIT_INDEX_FILE` and disposable `GIT_OBJECT_DIRECTORY` with
  alternates so uncommitted blobs never enter `.git/objects`, while preserving
  the caller's global excludes file). Optional `--stream-output` writes a
  `0600` structurally redacted JSONL trace carrying locally assigned tool-call
  correlation IDs and recognized tool discriminators only (no prompts, prose,
  raw child IDs, tool inputs, or tool outputs). `validate-exec` validates
  `glimmer-exec/1` packets and rejects `glimmer-run/1` packets.

## Refusals

`endpoint-unset`, `endpoint-invalid`, `endpoint-unresolved`,
`endpoint-not-loopback`, `unreachable`, `not-ready`, `model-not-served`,
`model-invalid`, `effort-invalid`, `permission-mode-invalid`,
`timeout-invalid`, `prompt-too-large`, `prompt-invalid`, `empty-prompt`,
`cwd-unavailable`, `output-invalid`, `output-exists`, `output-inside-cwd`,
`scratch-unavailable`, `scratch-inside-checkout`, `source-unreadable`,
`claude-absent`, `claude-too-old`, `version-mismatch`, `dirty-tree`, `timeout`,
`output-too-large`, `child-exited-early`, `credential-echo`, `endpoint-echo`,
`stream-malformed`, `stream-incomplete`, `api-error`, `context-thrashing`,
`run-failed`, `session-mismatch`, `model-mismatch`, `no-model-reply`,
`harness-state-unexpected`, `tools-not-read-only`, `subagent`,
`unpaired-tool`, `tool-not-offered`, `server-tool-unexpected`, `permission-denied`,
`read-call-not-accounted-for`,
`no-answer`, `answer-not-from-model`, `snapshot-changed`, `source-changed`,
`review-malformed`, `review-missing-field`, `review-missing-red-cases`,
`packet-invalid`, `status-invalid`, and `unavailable` for a shape the script did not expect
(never a traceback, and only the error's type is printed).
An unknown command or flag is a usage error, exit 2.

## Negative control

`controls/glimmer-run` drives the real script against a fake Claude Code child
and a loopback stub for `/v1/models` across `ask`, `code-review`, `status`, and
`exec`: 8 cases that must succeed and 49 that must be refused (or report
`not_ready`) by name. Its blind anchor is the same script with every guard
replaced by a no-op; it answers all 49, which is what shows the control can
fail. The control does not exercise a real Claude Code binary or a real
endpoint.

## Accepted limitations

- Loopback is not proof of a local model, and the served id is not attested.
- The fingerprints cannot see a write outside the checkout and the snapshot.
- The child's reads are not confined. The read-call check is a best-effort
  refusal made afterwards from the stream's text.
- The checkout fingerprint does not cover gitignored files, or the
  repository's shared refs (other than this branch and `refs/replace`),
  packed-refs, reflogs or object store.
- A relayed answer or server message may name the endpoint.
- An honest run in which the model asks for a tool outside the three is
  refused; the user has to ask again.
- `not-ready` and `model-not-served` were tested against a stub only.
- Only Claude Code 2.1.358 has been run against Glimmer.
