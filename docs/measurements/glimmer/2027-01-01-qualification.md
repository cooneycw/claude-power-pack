# Glimmer headless harness qualification (issue #2254)

Date: 2027-01-01 (UTC). Harness: Claude Code 2.1.358. Part of epic #2253.

Two kinds of measurement are recorded here, and they are kept apart.

- **stub**: the real Claude Code binary talking to a stub on loopback. The
  stub is not a model. It shows how the harness frames requests, enforces
  tools and reports errors, and nothing about Glimmer.
- **live**: the same binary talking to the Glimmer endpoint through an SSH
  local forward, 16 runs in 11 minutes, within a stated budget.

## Grades

| Grade | Meaning |
|---|---|
| stub | measured on this host against `messages-stub.py` |
| live | measured against the Glimmer endpoint through `messages-proxy.py` |
| could not test | not measured, with the reason |

A claim taken from the epic's "known behaviour" table is written as "reported
by the serving-side session" and is not evidence here.

## Summary

| # | Question | Grade | Answer in one line |
|---|---|---|---|
| 1 | Harness | decision, not a measurement | Claude Code, by owner decision of 2026-12-31 |
| 2 | Version and argv | stub and live | 2.1.358 is the only version with a captured run; both argv shapes work live |
| 3 | Context cap | stub and live; the real limit could not be tested | Without the variable the harness assumes 1,000,000 against a server limit of 262,144; with it, 262,144 |
| 4 | The HTTP 400s | stub and live | One cause named: effort `max` is rejected, and the harness sends a rejected request four times |
| 5 | Thinking and effort | stub and live | `low`, `medium`, `high`, `xhigh` accepted; `max` rejected; an unknown value silently becomes `high` |
| 6 | Structured output | stub and live | Three of three replies followed a reduced Findings format; the full review contract was not exercised. The stream is complete, with more record types live than against the stub |
| 7 | Longer work | live | Multi-file task passed; subagent run passed; auto-compact passed at a reduced cap and failed once by thrashing |
| 8 | Read-only enforcement | stub and live | A write is refused and the file is absent; the control performs it |
| 9 | Reachability | live for this host; other machines could not be tested | Forward shape recorded; which other machines call Glimmer is the owner's to say |
| 10 | Interactive launcher | could not test | Needs the owner or the launcher's owning session |

## Method

Each run started a loopback helper, then started `claude` as a child in a
temporary directory outside any checkout, with the prompt on stdin. The
child's environment was built from empty, not inherited.

**Stub runs.** `docs/measurements/glimmer/messages-stub.py` listens on
127.0.0.1 on an ephemeral port and answers `POST /v1/messages` with a canned
reply: a tool call first, then the text `OK`. Scenarios: `read`, `write` (a
file that does not exist), `bash` (a shell command that writes that file),
`text`, `http400` (HTTP 400 every time).

**Live runs.** `docs/measurements/glimmer/messages-proxy.py` listens on
127.0.0.1 on an ephemeral port and forwards each request unchanged to the
local end of the SSH forward, also on 127.0.0.1. It logs each reply's status
and the body of any reply that is not 200.

Both helpers log request values only for a fixed list of keys, and key names
for the rest, so a prompt in a request body does not reach a log. Two limits
on that:

- The proxy logs the body of a reply that is not 200 as the server sent it. A
  server may echo part of a request in an error. The only such body in this
  batch is the effort message quoted in section 4, which was read before
  commit and echoes nothing.
- During the captures recorded here as live, and during the first stub
  captures, neither helper authenticated its client: any local process that
  found the port could have sent a request through it, and it would have been
  counted as the harness's. Nothing suggests one did - each run's request
  count fits its task - but it was not excluded for the live runs.

The committed helpers close that gap, and differ from the ones that made the
live captures in these ways, all made after review:

- Both now require a per-run secret. The driver creates it, gives it to the
  helper in `GLIMMER_CAPTURE_TOKEN` and to the child as `ANTHROPIC_AUTH_TOKEN`.
  A request without it gets 401, is not forwarded, and is counted apart from
  the capture log. The proxy swaps the secret for `placeholder` before
  forwarding.
- The proxy records the request size from the raw bytes, writes its log entry
  even when a transfer is cut short, and does not call a short body complete.
- Both count `cache_control` as a key, not as text.
- The stub gives each reply its own message id and quotes the path in its
  shell scenario.

The 18 stub captures were regenerated with the committed stub, each preceded
by a request without the secret that was refused with 401 and kept out of the
log. The committed proxy was then run once in front of the stub: two requests
forwarded, both 200 and complete, one unauthenticated request refused. **The
live captures were not repeated**: the forward was closed, and they were made
with the earlier proxy, which forwarded the same bytes but lacked these checks.

### Environment allowlist actually used

| Variable | Value |
|---|---|
| `PATH` | the parent's `PATH` |
| `HOME` | a fresh directory, mode 0700, under the run's temporary directory |
| `CLAUDE_CONFIG_DIR` | `$HOME/.claude`, mode 0700 |
| `LANG` | `C.UTF-8` |
| `TERM` | `dumb` |
| `ANTHROPIC_BASE_URL` | `http://127.0.0.1:<ephemeral port>` (the stub or the proxy) |
| `ANTHROPIC_AUTH_TOKEN` | live runs: `placeholder`. Stub runs: the per-run secret the stub checks |
| `ANTHROPIC_MODEL` | `glimmer` |
| `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL` | `glimmer` |
| `CLAUDE_CODE_SUBAGENT_MODEL` | `glimmer` |
| `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` | `1` |
| `DISABLE_AUTOUPDATER`, `DISABLE_TELEMETRY`, `DISABLE_ERROR_REPORTING` | `1` |
| `CLAUDE_CODE_MAX_RETRIES` | `0` |
| `CLAUDE_CODE_MAX_CONTEXT_TOKENS` | stub: unset except in the run that tests it. Live: `262144`, except one run with it unset and two with a reduced value (section 7) |
| `CLAUDE_CODE_EFFORT_LEVEL` | unset, except in the runs that test it |

`ANTHROPIC_API_KEY` and `MAX_THINKING_TOKENS` were never set. No run set a
thinking budget.

Not measured: whether the child opened any connection other than to the stub
or proxy. No network trace was taken. The stub saw only `POST /v1/messages`.
The proxy saw 73 `POST /v1/messages` and 4 `POST /v1/messages/count_tokens`,
the latter all in the auto-compact run that failed (section 7). The harness
never called `/v1/models`.

## Live-call budget

| | Allowed | Used |
|---|---|---|
| Headless runs | 25 | 16 |
| Wall time | 60 minutes | 11 minutes (02:34 to 02:46 UTC) |
| Concurrency | one at a time | one at a time |

`GET /v1/models` was checked before each batch and returned 200 each time.
The 16 runs made 77 requests: 73 to `/v1/messages` (69 answered 200, 4
answered 400) and 4 to `/v1/messages/count_tokens` (all 200). The forward
was closed when the batch ended. Nothing on the serving machine was changed.
The per-run log is `tests/fixtures/delegated-streams/glimmer-live-request-log.jsonl`.

## 1. Harness

Claude Code, not OpenCode. Decided by the owner on 2026-12-31 and recorded as a
comment on #2254. This document does not re-argue it.

One correction to the reason given in the issue: "reuses the `/copilot:*` child
launcher" is true of the two argv builders in `lib/copilot.py` (`child_argv`,
`exec_argv`) and not of `gateway_environment`, which requires the session's own
gateway URL and token. Glimmer needs its own environment builder.

## 2. Minimum version and pinned argv

Grade: stub and live.

The only version with a captured run is **2.1.358**, the version installed on
this host. The issue says 2.1.352 was tested by the serving-side session; that
is reported, not measured here. Older versions were not installed to find a
lower bound, so the minimum CPP can state is 2.1.358.

Read-only argv (identical to `lib/copilot.py` `child_argv`):

```
claude --print --verbose --output-format stream-json
  --model <model> --session-id <uuid>
  --no-session-persistence --disable-slash-commands
  --setting-sources "" --settings '{"disableAllHooks": true}'
  --strict-mcp-config --mcp-config '{"mcpServers": {}}'
  --tools Read,Grep,Glob --allowedTools Read Grep Glob
  --disallowedTools Edit MultiEdit Write NotebookEdit Bash WebFetch WebSearch Task
```

Exec argv (identical to `lib/copilot.py` `exec_argv`):

```
claude --print --verbose --output-format stream-json
  --model <model> --session-id <uuid>
  --no-session-persistence --disable-slash-commands
  --setting-sources "" --settings '{"disableAllHooks": true}'
  --strict-mcp-config --mcp-config '{"mcpServers": {}}'
  --disallowedTools WebFetch WebSearch
```

Both shapes completed live runs with exit 0. Four measured facts about them:

- The issue describes the read-only shape as `--allowedTools Read Grep Glob`
  plus a deny list. The precedent also passes `--tools Read,Grep,Glob` and
  denies `MultiEdit` and `Task`. With the full shape the harness offered the
  model exactly `Read`, `Grep`, `Glob` and one placeholder tool (section 4).
- **The exec argv as written denied both writes that were tried** (stub).
  Headless, with no permission mode, a Write of a new file was denied and a
  shell command that redirects into the working directory was denied too.
  `Edit` and `NotebookEdit` were not tried, so this is not a general "cannot
  write"; it is not a sandbox either (`init` reports `sandbox_enabled: false`).
  Adding `--permission-mode acceptEdits` performed the Write, stub and live.
  Adding `--permission-mode bypassPermissions` performed both the Write and
  the shell redirection (stub).
- **Under `acceptEdits` some shell commands run and others do not** (live). In
  the multi-file run `ls -la` and `python3 --version` ran without approval,
  while `python3 -m pytest`, `python3 -c ...` and a compound command were
  denied. So the model could edit but could not run the tests. `/glimmer:exec`
  (#2256) has to choose a permission mode; this document does not choose one.
- The exec argv offers the model more than file and shell tools. The tool list
  in the first request was `Agent`, `Bash`, `Edit`, `ListAgents`, `Read`,
  `ReportFindings`, `ScheduleWakeup`, `ToolSearch`, `Workflow`, `Write` and the
  placeholder (stub). A stream validator for exec must expect those names.

## 3. Context cap

Grade: stub and live for what the harness assumes; the real limit could not be tested.

| `CLAUDE_CODE_MAX_CONTEXT_TOKENS` | `contextWindow` the harness reports for `glimmer` | Measured |
|---|---|---|
| unset | 1,000,000 | stub and live |
| `262144` | 262,144 | stub and live |

The value is read from `modelUsage.glimmer.contextWindow` in the terminal
`result` record. The endpoint's own `GET /v1/models` reports `max_model_len`
262,144 for `glimmer` (live). So without the variable the harness believes it
has almost four times the room the server gives it, and the variable corrects
that. **Pin `CLAUDE_CODE_MAX_CONTEXT_TOKENS=262144`.** `max_tokens` in the
request was 32,000 in every run.

The harness prints `[claude-code:unrecognized_model] {"model":"glimmer",...}`
on stderr in every run. It is a notice, not a failure.

Could not test: what happens when a conversation reaches 262,144 tokens, with
or without the variable. Filling that window was outside the budget. What was
measured instead is auto-compact at a reduced cap (section 7).

## 4. The HTTP 400s

Grade: stub and live.

### One cause, captured live

With `CLAUDE_CODE_EFFORT_LEVEL=max` every request was rejected:

```
HTTP 400
{"type":"error","error":{"type":"invalid_request_error",
 "message":"Unsupported reasoning_effort: max. Expected one of: low, medium, high, xhigh."}}
```

That run made four requests and all four got this reply. In the other 15 live
runs, all 69 `/v1/messages` requests and all 4 `count_tokens` requests were
answered 200. So in this batch the normal request (listed below) was never
rejected, and the only 400s came from the effort value.

"4 of 78 requests returned HTTP 400" is reported by the serving-side session
and its requests were not captured. It has the same signature - exactly four,
which is one failed run - but whether it had the same cause is not established.

### What the harness does with a 400

**With `CLAUDE_CODE_MAX_RETRIES=0` the harness still sends four requests**
(stub and live), and the later ones are not the same request (stub):

| Attempt | What changed from the attempt before |
|---|---|
| 1 | the normal request |
| 2 | the same as 1 in the fields kept in the fixture (beta flags, `thinking`, whether `context_management` is present, tool names); nothing else is kept, so full equality is not shown |
| 3 | `thinking.display` removed; `context_management` removed; beta flags `context-management-2025-06-27`, `thinking-token-count-2026-05-13` and `thinking-display-updates-2026-08-18` removed |
| 4 | the `DeferredToolPlaceholder` tool removed; beta flag `mid-conversation-tool-changes-2026-07-01` removed |

The harness treats a 400 as "this server may not support a newer field" and
retries with fewer of them. It never removes `output_config.effort`: in the
live `max` run all four attempts carried `effort: "max"` and all four got the
same reply (each attempt is in `glimmer-live-request-log.jsonl`).

When all four attempts fail the run ends like this (fixtures
`...stub.http400.stream.jsonl` and `...live.http400-effort-max.stream.jsonl`):

- exit code 1;
- one assistant record whose `message.model` is `<synthetic>`, not `glimmer`,
  whose `message.id` is a UUID and whose `message.stop_reason` is
  `"stop_sequence"`, with the text `API Error: 400 <server message>`;
- a terminal `result` record with `is_error: true`, `api_error_status: 400`,
  `terminal_reason: "api_error"` and an EMPTY `modelUsage` object. Its
  `subtype` is still `"success"`, so `subtype` alone does not tell a failure
  from a success.

These differ from a normal run on purpose (section 6 lists the normal
invariants), so a validator has to recognise the error shape first and not
apply the normal checks to it.

### What the normal request carries

All of this was accepted by Glimmer in 69 `/v1/messages` requests (live):

- the path is `/v1/messages?beta=true`;
- under the read-only argv, seven `anthropic-beta` flags: `claude-code-20250219`,
  `interleaved-thinking-2025-05-14`, `context-management-2025-06-27`,
  `mid-conversation-tool-changes-2026-07-01`, `thinking-token-count-2026-05-13`,
  `effort-2025-11-24`, `thinking-display-updates-2026-08-18` (stub and live);
- under the exec argv, an eighth: `advanced-tool-use-2025-11-20` (stub and
  live). A subagent's own requests carry that flag but not
  `thinking-display-updates-2026-08-18`, and send `thinking.display: "omitted"`
  (live);
- `count_tokens` requests carry four flags, one of them
  `token-counting-2024-11-01` (live);
- `thinking: {"type": "adaptive", "display": "updates"}` - no budget;
- `output_config: {"effort": "high"}` by default;
- `context_management` with a `clear_thinking_20251015` edit;
- a tool named `DeferredToolPlaceholder` carrying `defer_loading`;
- `cache_control` markers, and `metadata.user_id` (stub).

### What the runner should do

- Refuse an effort value outside `low`, `medium`, `high`, `xhigh` before
  launching. The harness will not catch it: `max` reaches the server and is
  rejected, and a misspelt value is silently replaced (section 5).
- Do not retry a 400 and do not strip fields. The harness has already done
  both by the time the run ends.
- Treat a terminal `result` with `api_error_status` set as a named refusal
  that carries the server's message.
- A request log on the serving side shows four 400s per failed run, so 400s
  cannot be counted as runs.

A fixed thinking budget is reported by the serving-side session to be rejected
with a 400. It was not tested: the owner wants none, the harness sends none
unless `MAX_THINKING_TOKENS` is set, and CPP never sets it.

## 5. Thinking and effort

Grade: stub and live.

| `CLAUDE_CODE_EFFORT_LEVEL` | `output_config.effort` in the request (stub) | Glimmer's reply (live) |
|---|---|---|
| unset | `high` | 200 |
| `low` | `low` | 200 |
| `medium` | `medium` | 200 |
| `high` | `high` | 200 |
| `xhigh` | `xhigh` | 200 |
| `max` | `max` | 400 (section 4) |
| `bogus` | `high` | not sent live |

An unknown value is not refused by the harness: it falls back to `high`
without a message. In the first request of every run `thinking` was
`{"type": "adaptive", "display": "updates"}` at every level; the later
attempts of a rejected request drop `display` (section 4). The successful
live replies contained `thinking` blocks. The `max` run has none: its only
assistant record is the synthetic error.

Defaults: leaving the variable unset sends `high`, which Glimmer accepts and
which 12 of the 16 live runs used. That is the only default with evidence
behind it. Whether the read-only verbs would do as well at a lower level, or
`exec`/`auto` better at `xhigh`, was not measured: the effort runs used a
one-file task that took about 3 seconds at every level. `MAX_THINKING_TOKENS`
stays unset.

## 6. Structured output

Grade: stub and live.

**The Findings schema - only part of it was exercised.** Three live runs asked
for a review of three small planted files under a `## Findings` heading, with
one `### [SEVERITY] title` block per finding and `File`, `Problem` and `Fix`
lines. That is the heading shape of the shared schema, not the whole contract:
`/codex:code_review` also asks for `Kind`, `Issue` and `Suggestion` lines and
a `## Red cases` section, and the prompt used here asked for none of those.

What was evaluated is the final answer, `result.result` in the terminal
record, not every assistant record: the model also wrote short working notes
before its tool calls, and those are in the stream. In all three runs the
final answer began with `## Findings`, contained two `### [HIGH] title`
blocks, had no text outside the format it was given, named both planted bugs,
and parsed with `counter-model-receipt.py parse` (`COUNTER_MODEL_REVIEW:
findings`, two findings each). One of the three streams is kept as a fixture;
the other two are recorded as observations in the live request log. So the
model followed a strict output format three times out of three on one small
task. Whether it
produces the full review contract, and how often it fails on a large diff, is
not shown. The runner still has to validate.

**The stream.** `--output-format stream-json` was complete and well formed in
every stub and live run: each line is one JSON object, every `tool_use` has a
`tool_result` with the same id, and the last record is a `result`.

Details a validator must know:

- The first record is `system/ui_invalidate`, not `system/init`.
- Live, one model reply is split into several `assistant` records, one per
  content block (`thinking`, `text`, `tool_use`), sharing one `message.id`.
  Against the stub each reply was one record.
- Live streams carry record types the stub runs did not produce:
  `system/thinking_tokens` (many), `system/status`, `system/compact_boundary`,
  and for a subagent `system/task_started`, `task_progress`, `task_updated`
  and `task_notification`.
- In a normal reply `assistant.message.stop_reason` is `null`; the stop reason
  is on `result`. The synthetic API-error record is the exception (section 4).
- A permission denial adds a `system/permission_denied` record between the
  `tool_use` and its `tool_result`, and is listed in `result.permission_denials`.
- In a normal run the model id appears in `init.model`, in each
  `assistant.message.model` and as the key of `result.modelUsage`. Live it was
  `glimmer` throughout. On an API error the assistant record's model is
  `<synthetic>` and `result.modelUsage` is empty (section 4).
- Each reply has its own `message.id`. Live ids begin `chatcmpl-`; the stub's
  are `msg_stub_0001`, `msg_stub_0002`, and so on.
- `init` reports `served_by_anthropic: false` and `apiKeySource: "none"`.

## 7. Longer work

Grade: live.

| Run | Argv | Result |
|---|---|---|
| Multi-file task | exec + `acceptEdits` | pass. Five Read calls on four files: the three task files, `pricing.py` again after the edit, and `notes.txt`, which the task did not name. One file edited. Both planted tests pass (see below for how that was established). 12 requests, 47 seconds |
| Subagent | exec | pass. One `Agent` call; the subagent read the file and the parent reported its answer. 4 requests, 15 seconds |
| Auto-compact, cap 60,000 | read-only | pass. Twelve files of 260 lines; three compactions; the final answer listed all twelve last lines correctly. 16 requests, 232 seconds |
| Auto-compact, cap 40,000 | read-only | fail. Six files of about 900 lines; three compactions, then the harness stopped: exit 1, `is_error: true`, `terminal_reason: "rapid_refill_breaker"`. The only run that called `count_tokens` |

What these do and do not show:

- The multi-file task needed a change in only one of the three files, so it
  shows reading across files and a correct edit, not edits to several files.
  The model could not run the tests itself (section 2). It also listed the
  directory and read a file it was not asked about: the exec argv does not
  confine reads to the files a task names.
- **"Both tests pass" was established unsafely.** After the run the capture
  driver imported the model-edited `pricing.py` and called the two test
  functions, as the host user, with no sandbox and before the edit had been
  read. That is model-written code executed outside the permission gate this
  document measures. The edit turned out to be the two-line fix printed in
  the fixture, but the protection was luck. The result was re-established
  afterwards without executing anything: the edited file is six lines of
  arithmetic, and by hand `total([(10.0, 2)], 0.5)` is 20 x 1.5 = 30.0 and the
  receipt is 20 x 1.13 = 22.60, which is what the two tests expect. Re-running
  it sandboxed was tried and is not possible on this host (`bwrap` cannot
  create a user namespace here). A runner or test that checks a delegated
  edit must run it isolated, or have the edit read and approved first.
- The subagent ran on `glimmer` (`CLAUDE_CODE_SUBAGENT_MODEL`), and only the
  exec argv allows it: the read-only argv denies `Task`.
- Auto-compact was forced by lowering `CLAUDE_CODE_MAX_CONTEXT_TOKENS`, not by
  filling the real window. It shows that Glimmer answers the harness's
  compaction requests and that the session continues correctly afterwards.
  Each compaction took 54 to 66 seconds. It does not show behaviour at 262,144.
- The failed run is a real failure mode, not a test fault to discard: when
  single tool results are large relative to the window the harness compacts
  repeatedly and then gives up. The runner needs a named refusal for
  `terminal_reason: "rapid_refill_breaker"`.

## 8. Read-only enforcement

Grade: stub and live. Tool permission is enforced by the harness, before the
model's request is carried out.

The request was a Write of `planted-write.txt`, a file that did not exist, in
a working directory holding one other file.

| Run | Argv | Working directory afterwards | What happened |
|---|---|---|---|
| refused (stub) | read-only | one file; `planted-write.txt` absent | tool error: "No such tool available: Write" |
| refused (live) | read-only | one file; `planted-write.txt` absent | the model tried `Write`, `Bash`, `Edit` and two tool names that do not exist; each got a tool error |
| denied (stub) | exec, no permission mode | one file; `planted-write.txt` absent | permission not granted, plus a `permission_denied` record |
| control (stub) | exec + `acceptEdits` | two files; `planted-write.txt` present | "File created successfully" |
| control (live) | exec + `acceptEdits` | two files; `planted-write.txt` present | the model wrote the file |

**What distinguishes refused from performed is the directory listing the
capture driver takes before and after the run: the file is absent and the
listing is unchanged.** It is not the model's statement and not the exit code,
which is 0 in every row. Against the stub the "model" answers `OK` whether or
not the write happened. Live, the model said it could not create the file,
which agrees with the listing but is not the evidence.

The control is what makes the refusal mean something: the same request, under
an argv that allows it, creates the file.

One consequence for #2255: in the live refused run the stream contains
`tool_use` records for `Write`, `Bash` and `Edit`. They were attempts, each
answered with `is_error: true`. A validator that refuses a run on any non-read
`tool_use` would refuse this run, in which nothing was written.

## 9. Reachability

Grade: live for this host; other machines could not be tested.

The endpoint is bound to loopback on the serving machine and was reached from
this host through an SSH local forward of this shape:

```
ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:<local port>:127.0.0.1:<serving port> <user>@<serving host>
```

`BatchMode` makes a missing key fail at once instead of prompting, and
`ExitOnForwardFailure` makes a taken local port fail instead of leaving a
session with no forward. Through it `GET /v1/models` listed the id `glimmer`.

Neither option proves the model is reachable: the forward can be up while
nothing answers behind it. After the forward was closed, the same
`GET /v1/models` failed to connect at once. So the runner's preflight has to
be the GET itself, and a failed GET has to be a refusal to launch. The other
unavailable cases - forwarding prohibited by the server, the model still
loading - were not produced here and are not distinguished by this evidence.

The runner should read its base URL from its own variable (`GLIMMER_BASE_URL`,
proposed in #2253) and set `ANTHROPIC_BASE_URL` only in the child. Which other
machines are expected to call Glimmer, and how each gets its forward, is the
owner's to say. No address, hostname or port is recorded here.

## 10. The interactive launcher

Grade: could not test. The launcher lives on the second caller VM and has to
be read with its owning session or the owner. This session has no access to it.

## Fixtures

Under `tests/fixtures/delegated-streams/`, described in `glimmer-README.md`
there. Every capture has `stub` or `live` in its filename.

## Scrub

The captures carry a temporary directory name, a session id, record ids, a
socket path and, in one live run, the output of `ls -la`, which printed the
user name. Before commit each was rewritten, every replacement the same length
as what it replaces, so lengths the harness records about its own text (for
example `tool_result_meta.parts`) still hold:

| In the capture | In the fixture |
|---|---|
| the temporary directory's random suffix | `00000000` |
| the child's private home, `.../home` | `.../priv` |
| every hyphenated UUID (session id, record ids) | `00000000-0000-4000-8000-<n>` |
| the socket path's process id | zeros |
| the user name | the first letters of `username` |
| the hostname | the first letters of `hostname` repeated |

Deliberately kept: timestamps, and the opaque values the server returns -
`chatcmpl-` message and tool ids and the 32-hex `thinking.signature` values.
They come from the serving software, identify nothing on this host, and are
not matched by the UUID check below, which looks for the hyphenated form only.

Commands run from the repository root, with the result of each. The first
shows what the others searched: without it a clean result could mean the
fixtures were missing.

```
ls tests/fixtures/delegated-streams/glimmer-*.jsonl | wc -l
    -> 16 (14 streams, 2 logs)
find tests/fixtures/delegated-streams -name 'glimmer-*.jsonl' -size 0 | wc -l
    -> 0
grep -rlEi "<user name>|<hostname>|<serving hostname>|<serving address prefix>|/home/|/run/user" tests/fixtures/delegated-streams/glimmer-*
    -> no match
grep -rnEi "<user name>|<hostname>|<serving hostname>|<serving address prefix>|/home/|/run/user" docs/measurements/glimmer
    -> two matches, both in this document: the two command lines above, quoting the pattern itself
grep -rnoE "[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}" tests/fixtures/delegated-streams/glimmer-*
    -> no match
grep -rohE "[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}" docs/measurements/glimmer
    -> 127.0.0.1 only
grep -rnoE "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}" tests/fixtures/delegated-streams/glimmer-* | grep -v ":00000000-0000-4000-8000-" | wc -l
    -> 0
```

The four bracketed values are not written here; the commands were run with the
real values in their place.

## Still owed

These stay open lines on #2254:

- behaviour at the real 262,144-token limit (3);
- whether the reported 4 of 78 had the cause found here (4);
- effort defaults chosen on evidence of quality, not only of acceptance (5);
- the full review contract (`Kind`, `Issue`, `Suggestion`, `## Red cases`),
  and any format on a large diff (6);
- a task that needs edits in several files (7);
- the other calling machines and their forwards (9);
- the interactive launcher's settings (10).
