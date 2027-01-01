# glimmer-run.py

Read-only second opinions from Glimmer, the model the owner hosts, for
`/glimmer:ask` and `/glimmer:code_review` (#2255, epic #2253). It starts Claude
Code as a child against the Glimmer endpoint and returns a `glimmer-run/1`
packet only when it can show that nothing was written and that the answer came
from the model that was asked for.

```
glimmer-run.py ask         --output PACKET [--root DIR] [--effort LEVEL] < question
glimmer-run.py code-review --output PACKET [--root DIR] [--base REF] [--effort LEVEL] < context
glimmer-run.py validate    --input PACKET
```

Exit 0: answered, packet written outside the checkout at mode 0600. Exit 3:
refused, first line `GLIMMER_RUN: refused (<name>: <detail>)`, nothing written.
Exit 2: usage error. The last line on stderr is `GLIMMER_RUN_EXIT=<n>`.

The measurements behind every choice here are in
[the qualification](../measurements/glimmer/2027-01-01-qualification.md) and
[the runner's live evidence](../measurements/glimmer/2027-01-01-runner-live.md).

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
  trusted by its spelling: `localhost` is resolved (inside the preflight
  deadline), counts only if every address it resolves to is loopback, and is
  then replaced by a numeric address for both the preflight and the child, so
  the two cannot resolve it differently. `127.0.0.1` is taken when the name
  offers it, because an `ssh -L 127.0.0.1:...` forward listens on IPv4 only.
  Port 0 is refused, and so is `https` with a host name (pinning the name to
  its address would break certificate checking): use a numeric address.
- `--allow-non-loopback` overrides the check. It is a flag only - there is no
  environment variable for it. A packet made under it records
  `non_loopback_override: true` and its `network` label reads
  `NON-LOOPBACK endpoint by explicit override, unattested`, never "local".
- The address never appears in a message or a packet. The packet's label is
  `GLIMMER_BASE_URL (value withheld)`. That holds for text the server or the
  model supplies too: the address is removed from a refusal that quotes the
  server, and a model list or an answer that contains it is refused
  (`endpoint-echo`), because an answer is relayed verbatim and cannot be
  edited. The address is recognised in any letter case and in bracketed
  IPv6 form.
- `GLIMMER_MODEL` names the model; the default is `glimmer`.

## Preflight

One `GET /v1/models` under one deadline (`--preflight-timeout`, default 5
seconds). The deadline is absolute: a server that keeps sending a byte at a
time is abandoned when the time is up. An endpoint that answers with a
non-200 status is `not-ready` from the moment its status line arrives, even if
it never finishes its body. Three distinct refusals:

| Refusal | Meaning | How it was tested |
|---|---|---|
| `unreachable` | no connection, or no answer before the deadline | stub, and live: the GET fails at once when the forward is closed |
| `not-ready` | the endpoint answered, but not with a usable model list: HTTP 503 or any other non-200, an unreadable body, or an empty list | stub only |
| `model-not-served` | a list that does not contain the model id | stub only |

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
   a subagent.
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
- **The answer must be the model's last reply.** In every captured run the
  terminal record repeats the model's last text block. An answer that is not
  that text refuses (`answer-not-from-model`).
- **A tool is judged by its result, not by the attempt.** The model may ask for
  a tool the argv removed; the harness answers
  `<tool_use_error>Error: No such tool available: NAME</tool_use_error>`
  (sometimes followed by "NAME is disabled for this session...") and nothing
  happens. Only that answer, matched whole and for that tool's own name, is
  recorded in the packet as `attempted_refused`, and the run is answered. A
  failure that merely quotes the phrase, or names another tool, is not it. A tool outside Read, Grep and
  Glob whose result is not an error refuses the run
  (`non-read-tool-completed`). One whose result is an error of any other kind
  refuses too (`non-read-tool-unproven`): it may have run and then failed.
- **A read outside the snapshot refuses** (`read-outside-snapshot`). Each
  tool's arguments are read by that tool's meaning: Read's file, Grep's search
  root (its pattern is a regular expression, not a path), and Glob's search
  root and pattern, where a `..` anywhere or a fixed prefix outside the
  snapshot counts. This is detection
  after the fact, not prevention. By the time the stream is read, whatever the
  tool returned has been sent to the endpoint; the refusal stops the answer
  being relayed and says what happened. Whether Claude Code itself prevents
  such a read under this argv was not measured.
- Every tool call must have exactly one result (`unpaired-tool`). A subagent
  refuses (`subagent`). A run with no reply from the model refuses
  (`no-model-reply`), as does a reply from any other model (`model-mismatch`)
  or a conversation record that does not name the session
  (`session-mismatch`).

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
   `<path>:<line>` with a positive line number, optionally quoted or a range
   (`review-missing-field`); and there is exactly one `## Red cases` section
   with content (`review-missing-red-cases`).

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
- `model`: the requested id, the ids the endpoint listed, and the id in the
  stream
- `endpoint`: the withheld label, `loopback`, `non_loopback_override`
- `network`: `local endpoint, unattested`, or the override label above
- `provenance`: the served id is self-reported by an endpoint the operator
  controls, and a loopback address can be the local end of a forward to any
  machine. Nothing is attested.
- `tools`, `attempted_refused` and `model_replies`
- `read_only_proof`: the statement above, the tools offered and removed, the
  snapshot digest, `sandbox: false`
- `source`: HEAD, `dirty`, `omitted`; for a review also the base and the
  patch digest

`validate` is a reader of the packet in its own right. It re-checks the
shape, that the nested records agree with each other (the network label with
the endpoint record, the refused attempts with the tool record, the digests'
format, the model id's plain-identifier shape, a well-formed session id, a
version number, an effort the runner can write, a full commit id), and, for a
review, the answer itself against the contract: the `validated` flag is not
trusted. It prints one line. It cannot re-check that the run happened.

## Refusals

`endpoint-unset`, `endpoint-invalid`, `endpoint-not-loopback`, `endpoint-echo`,
`unreachable`, `not-ready`, `model-not-served`, `model-invalid`,
`effort-invalid`, `timeout-invalid`, `claude-absent`, `claude-too-old`,
`dirty-tree`, `timeout`, `output-too-large`, `child-exited-early`,
`credential-echo`, `stream-malformed`, `stream-incomplete`, `api-error`,
`context-thrashing`, `run-failed`, `session-mismatch`, `model-mismatch`,
`no-model-reply`, `tools-not-read-only`, `subagent`, `unpaired-tool`,
`non-read-tool-completed`, `non-read-tool-unproven`, `read-outside-snapshot`,
`no-answer`, `answer-not-from-model`, `snapshot-changed`, `source-changed`, `review-malformed`,
`review-missing-field`, `review-missing-red-cases`, `packet-invalid`, and
`unavailable` for a shape the script did not expect (never a traceback).
An unknown command or flag is a usage error, exit 2.

## Negative control

`controls/glimmer-run` drives the real script against a fake Claude Code child
and a loopback stub for `/v1/models`: 6 cases that must be answered and 26
that must be refused by name. Its blind anchor is the same script with every
guard replaced by a no-op; it answers all 26, which is what shows the control
can fail. The control does not exercise a real Claude Code binary or a real
endpoint.

## Accepted limitations

- Loopback is not proof of a local model, and the served id is not attested.
- The fingerprints cannot see a write outside the checkout and the snapshot.
- A read outside the snapshot is detected after it happened, not prevented.
- `not-ready` and `model-not-served` were tested against a stub only.
- Only Claude Code 2.1.358 has been run against Glimmer.
