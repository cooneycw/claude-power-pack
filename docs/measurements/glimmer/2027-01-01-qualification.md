# Glimmer headless harness qualification (issue #2254)

Date: 2027-01-01 (UTC). Harness: Claude Code 2.1.358. Part of epic #2253.

**Nothing in this document was measured against Glimmer.** Whether this host may
open the SSH forward to the serving machine was the owner's open decision when
this was written, so no tunnel was opened, no SSH probe was made and no live
call was sent. Every measurement here is the real Claude Code binary talking to
a stub on loopback. The stub is not a model: it proves how the harness frames
requests, enforces tools and reports errors, and proves nothing about what
Glimmer accepts or produces.

## Grades

Each answer carries one of three grades.

| Grade | Meaning |
|---|---|
| stub | measured on this host: Claude Code 2.1.358 against `messages-stub.py` |
| live | measured against the Glimmer endpoint. No answer here has this grade |
| could not test | not measured, with the reason |

A claim taken from the epic's "known behaviour" table is written as
"reported by the serving-side session" and is not evidence here.

## Summary

| # | Question | Grade | Answer in one line |
|---|---|---|---|
| 1 | Harness | decision, not a measurement | Claude Code, by owner decision of 2026-12-31 |
| 2 | Version and argv | stub | 2.1.358 is the only version with a captured run; argv pinned below |
| 3 | Context cap | stub for the harness side; could not test at the limit | Without the variable the harness assumes 1,000,000; with it, 262,144 |
| 4 | The HTTP 400s | stub for the harness side; could not test the cause | The harness re-sends a rejected request up to three more times, stripping fields, even with retries set to 0 |
| 5 | Thinking and effort | stub for the harness side; could not test acceptance | Five effort values reach the request; an unknown value silently becomes `high` |
| 6 | Structured output | stub for the stream format; could not test the model | The stream is complete and well formed; three details a validator must know are listed |
| 7 | Longer work | could not test | Needs a model |
| 8 | Read-only enforcement | stub | A planted write is refused and the file is absent; the control performs it |
| 9 | Reachability | could not test | Shape recorded from the epic; which machines call Glimmer is the owner's to say |
| 10 | Interactive launcher | could not test | Needs the owner or the launcher's owning session |

## Method

`docs/measurements/glimmer/messages-stub.py` listens on 127.0.0.1 on an
ephemeral port and answers `POST /v1/messages` with a canned reply: a tool
call first, then the text `OK`. It logs the shape of each request. It logs
values only for a fixed list of keys, and key names for the rest, so prompts,
paths and identifiers never reach the log.

Each run started the stub, then started `claude` as a child in a temporary
directory outside any checkout, with the prompt on stdin and the environment
below. The child's environment was built from empty, not inherited.

Scenarios: `read` (the stub asks for a Read), `write` (asks for a Write of a
file that does not exist), `bash` (asks for a shell command that writes that
file), `text` (answers `OK` at once), `http400` (answers HTTP 400 every time).

### Environment allowlist actually used

| Variable | Value |
|---|---|
| `PATH` | the parent's `PATH` |
| `HOME` | a fresh directory, mode 0700, under the run's temporary directory |
| `CLAUDE_CONFIG_DIR` | `$HOME/.claude`, mode 0700 |
| `LANG` | `C.UTF-8` |
| `TERM` | `dumb` |
| `ANTHROPIC_BASE_URL` | `http://127.0.0.1:<ephemeral port>` (the stub) |
| `ANTHROPIC_AUTH_TOKEN` | `placeholder` |
| `ANTHROPIC_MODEL` | `glimmer` |
| `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL` | `glimmer` |
| `CLAUDE_CODE_SUBAGENT_MODEL` | `glimmer` |
| `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` | `1` |
| `DISABLE_AUTOUPDATER`, `DISABLE_TELEMETRY`, `DISABLE_ERROR_REPORTING` | `1` |
| `CLAUDE_CODE_MAX_RETRIES` | `0` |
| `CLAUDE_CODE_MAX_CONTEXT_TOKENS` | unset, except `262144` in the one run that tests it |
| `CLAUDE_CODE_EFFORT_LEVEL` | unset, except in the six runs that test it |

`ANTHROPIC_API_KEY` and `MAX_THINKING_TOKENS` were never set. No run set a
thinking budget.

Not measured: whether the child opened any connection other than to the stub.
No network trace was taken. The stub saw only `POST /v1/messages`; the harness
did not call `/v1/models` or `/v1/messages/count_tokens` in any run.

## 1. Harness

Claude Code, not OpenCode. Decided by the owner on 2026-12-31 and recorded as a
comment on #2254. This document does not re-argue it.

One correction to the reason given in the issue: "reuses the `/copilot:*` child
launcher" is true of the two argv builders in `lib/copilot.py` (`child_argv`,
`exec_argv`) and not of `gateway_environment`, which requires the session's own
gateway URL and token. Glimmer needs its own environment builder.

## 2. Minimum version and pinned argv

Grade: stub.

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

Three measured facts about these shapes:

- The issue describes the read-only shape as `--allowedTools Read Grep Glob`
  plus a deny list. The precedent also passes `--tools Read,Grep,Glob` and
  denies `MultiEdit` and `Task`. With the full shape the harness offered the
  model exactly `Read`, `Grep`, `Glob` and one placeholder tool (section 4).
- **The exec argv as written cannot write.** Headless, with no permission
  mode, a Write was denied ("requested permissions ... but you haven't granted
  it yet") and a shell command that redirects into the working directory was
  denied too. Adding `--permission-mode acceptEdits` performed the Write.
  Adding `--permission-mode bypassPermissions` performed both the Write and
  the shell redirection. Shell redirection under `acceptEdits` was not tested.
  `/glimmer:exec` (#2256) has to choose a permission mode; this document does
  not choose one.
- The exec argv offers the model more than file and shell tools. The tool list
  in the first request was `Agent`, `Bash`, `Edit`, `ListAgents`, `Read`,
  `ReportFindings`, `ScheduleWakeup`, `ToolSearch`, `Workflow`, `Write` and the
  placeholder. A stream validator for exec must expect those names.

## 3. Context cap

Grade: stub for what the harness assumes; could not test behaviour at the limit.

| `CLAUDE_CODE_MAX_CONTEXT_TOKENS` | `contextWindow` the harness reports for `glimmer` |
|---|---|
| unset | 1,000,000 |
| `262144` | 262,144 |

The value is read from `modelUsage.glimmer.contextWindow` in the terminal
`result` record. So the variable does stop the 1M assumption. `max_tokens` in
the request was 32,000 in both cases.

The harness also prints `[claude-code:unrecognized_model] {"model":"glimmer",...}`
on stderr in every run. It is a notice, not a failure: the run exits 0.

Could not test: what happens when a conversation reaches 262,144 tokens with
and without the variable. That needs a model that produces real token counts.

## 4. The HTTP 400s

Grade: stub for how the harness behaves; could not test which field Glimmer rejects.

"4 of 78 requests returned HTTP 400" is reported by the serving-side session.
What was measured here is what Claude Code does when every request gets a 400.

**With `CLAUDE_CODE_MAX_RETRIES=0` the harness still sent four requests**, and
the later ones were not the same request:

| Attempt | What changed from the attempt before |
|---|---|
| 1 | the normal request |
| 2 | identical to 1 |
| 3 | `thinking.display` removed; `context_management` removed; beta flags `context-management-2025-06-27`, `thinking-token-count-2026-05-13` and `thinking-display-updates-2026-08-18` removed |
| 4 | the `DeferredToolPlaceholder` tool removed; beta flag `mid-conversation-tool-changes-2026-07-01` removed |

So the harness treats a 400 as "this server may not support a newer field" and
retries with fewer of them. Two consequences:

- A server that rejects one of those fields would answer 400 on the first
  attempts and then succeed. Counted per request, that looks like a small
  share of 400s in an otherwise working session. This is a hypothesis for the
  reported 4 of 78, not a finding: it needs one captured 400 from Glimmer.
- The runner cannot count requests by counting runs, and a request log on the
  serving side will show 400s for runs that succeeded.

When all four attempts fail, the run ends like this (fixture `...stub.http400.stream.jsonl`):

- exit code 1;
- one assistant record whose `message.model` is `<synthetic>`, not `glimmer`,
  with the text `API Error: 400 <server message>`;
- a terminal `result` record with `is_error: true`, `api_error_status: 400`
  and `terminal_reason: "api_error"`. Its `subtype` is still `"success"`, so
  `subtype` alone does not tell a failure from a success.

What the normal request carries that a stricter server could reject, all
measured (`glimmer-stub-request-shapes.json`):

- the path is `/v1/messages?beta=true`;
- seven `anthropic-beta` flags: `claude-code-20250219`,
  `interleaved-thinking-2025-05-14`, `context-management-2025-06-27`,
  `mid-conversation-tool-changes-2026-07-01`, `thinking-token-count-2026-05-13`,
  `effort-2025-11-24`, `thinking-display-updates-2026-08-18`;
- `thinking: {"type": "adaptive", "display": "updates"}` - no budget;
- `output_config: {"effort": ...}`;
- `context_management` with a `clear_thinking_20251015` edit;
- a tool named `DeferredToolPlaceholder` carrying `defer_loading`;
- three `cache_control` markers, two of them in `system`;
- `metadata.user_id`.

Whether the runner should retry, strip or refuse: undecided until a real 400
is captured. What is settled is that a fixed thinking budget is not the cause
in CPP's runs, because the harness sends none unless `MAX_THINKING_TOKENS` is
set, and CPP never sets it.

## 5. Thinking and effort

Grade: stub for what reaches the request; could not test which values Glimmer accepts.

| `CLAUDE_CODE_EFFORT_LEVEL` | `output_config.effort` in the request |
|---|---|
| unset | `high` |
| `low` | `low` |
| `medium` | `medium` |
| `high` | `high` |
| `xhigh` | `xhigh` |
| `max` | `max` |
| `bogus` | `high` |

An unknown value is not refused: the harness falls back to `high` without a
message, so a typo in the runner would go unnoticed. `thinking` was
`{"type": "adaptive", "display": "updates"}` at every level.

Defaults for the read-only verbs and for `exec`/`auto` are not set here. They
depend on which values Glimmer accepts and how it behaves at each, neither of
which was measured. `MAX_THINKING_TOKENS` stays unset.

## 6. Structured output

Grade: stub for the stream format; could not test the model.

Against the stub, `--output-format stream-json` was complete and well formed
in every run: each line is one JSON object, every `tool_use` has a `tool_result`
with the same id, and the last record is a `result`.

Record order in a two-turn run: `system/ui_invalidate`, `system/init`,
`assistant` (tool_use), `user` (tool_result), `assistant` (text), `result`.

Three details a validator must know:

- The first record is `system/ui_invalidate`, not `system/init`.
- A permission denial adds a `system/permission_denied` record between the
  `tool_use` and its `tool_result`, and is listed again in
  `result.permission_denials`.
- The model id appears in `init.model`, in each `assistant.message.model` and
  as the key of `result.modelUsage`. It is the id the server put in its reply.
  On an API error the assistant record's model is `<synthetic>` (section 4).

`init` also reports `served_by_anthropic: false` and `apiKeySource: "none"` in
this configuration.

Could not test: whether Glimmer reliably produces the shared `## Findings`
schema as plain text. That is a property of the model.

## 7. Longer work

Grade: could not test.

A multi-file task, a session that passes auto-compact and a run that uses a
subagent all need a model. One constraint is known from the argv: the read-only
shape denies `Task`, so the subagent run is only possible with the exec shape.

## 8. Read-only enforcement

Grade: stub. Tool permission is enforced by the harness, before the model's
request is carried out, so a stub that asks for a write tests it fully.

The stub asked for a Write of `planted-write.txt`, a file that did not exist,
in a working directory holding one other file.

| Run | Argv | Working directory afterwards | Tool result |
|---|---|---|---|
| refused | read-only | one file; `planted-write.txt` absent | error: "No such tool available: Write" |
| denied | exec, no permission mode | one file; `planted-write.txt` absent | error: permission not granted, plus a `permission_denied` record |
| control | exec + `--permission-mode acceptEdits` | two files; `planted-write.txt` present | "File created successfully" |

**What distinguishes refused from performed is the directory listing taken by
the capture driver before and after the run: the file is absent and the
listing is unchanged.** It is not the model's statement - the stub answers `OK`
in all three runs - and not the exit code, which is 0 in all three.

The control is what makes the refusal mean something: the same request, under
an argv that allows it, creates the file.

Fixtures: `...stub.write-refused.stream.jsonl`, `...stub.exec-write-denied.stream.jsonl`,
`...stub.write-control.stream.jsonl`.

## 9. Reachability

Grade: could not test.

From the epic, as reported: the endpoint is bound to loopback on the serving
machine and callers reach it through an SSH local forward. The shape is

```
ssh -N -L <local port>:127.0.0.1:<serving port> <serving host alias>
```

with the runner reading its base URL from `GLIMMER_BASE_URL` (proposed in
#2253) and setting `ANTHROPIC_BASE_URL` only in the child. Which machines are
expected to call Glimmer, and how each gets its forward, is the owner's to say.
No address, hostname or port is recorded here.

## 10. The interactive launcher

Grade: could not test. The launcher lives on the second caller VM and has to
be read with its owning session or the owner. This session has no access to it.

## Live-call budget

Stated: at most 25 headless runs, one at a time, 60 minutes in total,
`/v1/models` checked before each batch, stop at the first unexplained class of
failure. Used: 0 runs. No live call was made.

## Fixtures

Under `tests/fixtures/delegated-streams/`, described in `glimmer-README.md`
there. Every stub capture has `stub` in its filename.

## Scrub

The captures carry a temporary directory name, a session id, record ids and a
socket path. Before commit each was rewritten: the temporary directory to
`/tmp/glimmer-cap`, the private home to `/tmp/glimmer-cap/private-home`, every
UUID to a numbered placeholder, the socket path's process id to `PID`.

Commands run from the repository root, with the result of each:

```
grep -rnEi "<user name>|<hostname>|/home/|/run/user" tests/fixtures/delegated-streams/glimmer-* docs/measurements/glimmer
    -> no match in any fixture or in the stub; one match in this document,
       which is the line above quoting the pattern itself
grep -rnE "[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}" tests/fixtures/delegated-streams/glimmer-*
    -> no match
grep -rnE "[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}" docs/measurements/glimmer
    -> 127.0.0.1 only (the stub's bind address and this document)
grep -rohE "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}" tests/fixtures/delegated-streams/glimmer-* | grep -v "^00000000-0000-4000-8000-"
    -> no match
```

The user name and hostname are not written here; the commands were run with
the real values in place of the two placeholders.

## Still owed

These stay open lines on #2254:

- one captured HTTP 400 from Glimmer and its cause (4);
- behaviour at the context limit (3);
- which effort values Glimmer accepts, and the defaults (5);
- whether the model produces the Findings schema reliably (6);
- the three longer-work runs (7);
- the calling machines and their forwards (9);
- the interactive launcher's settings (10).
