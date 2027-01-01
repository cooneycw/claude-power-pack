# Glimmer harness captures (issue #2254)

These files are **real Claude Code output captured against a stub**, not
against Glimmer. Claude Code 2.1.358 was run headless with its base URL
pointed at `docs/measurements/glimmer/messages-stub.py`, a loopback server that
answers `/v1/messages` with canned replies. The method follows the other
captures in this folder (see `README.md`, issue #1454).

**What they pin:** how the harness frames a run - the stream-json records, how
a refused or denied tool call appears, how an HTTP 400 is reported, and what
the harness puts in its requests.

**What they do not prove:** anything about the Glimmer model or its endpoint.
The stub decides what "the model" says. No live capture exists yet. If one is
added it carries `live` where these carry `stub`.

Every file with `stub` in its name was captured this way on 2027-01-01 (UTC).

| File | Argv | What the stub did | What the harness did |
|---|---|---|---|
| `glimmer-claude-code-2.1.358.stub.readonly.stream.jsonl` | read-only | asked for a Read, then said `OK` | read the file; exit 0 |
| `glimmer-claude-code-2.1.358.stub.exec.stream.jsonl` | exec | asked for a Read, then said `OK` | read the file; exit 0 |
| `glimmer-claude-code-2.1.358.stub.write-refused.stream.jsonl` | read-only | asked for a Write | refused: "No such tool available: Write"; file absent; exit 0 |
| `glimmer-claude-code-2.1.358.stub.exec-write-denied.stream.jsonl` | exec, no permission mode | asked for a Write | denied: a `system/permission_denied` record and `result.permission_denials`; file absent; exit 0 |
| `glimmer-claude-code-2.1.358.stub.write-control.stream.jsonl` | exec + `--permission-mode acceptEdits` | asked for a Write | wrote the file; exit 0. The control for the two rows above |
| `glimmer-claude-code-2.1.358.stub.http400.stream.jsonl` | read-only | answered HTTP 400 every time | an assistant record with model `<synthetic>`, then a `result` with `is_error: true` and `api_error_status: 400`; exit 1 |
| `glimmer-stub-request-shapes.json` | both | answered `OK` | the request shapes: headers, thinking, effort, tools, the effect of the context cap, and the four-request sequence after a 400 |

The read-only and exec argv are the ones `lib/copilot.py` builds (`child_argv`
and `exec_argv`); the measurement document prints them in full.

**Scrubbed before commit.** The temporary directory is `/tmp/glimmer-cap`, the
child's private home is `/tmp/glimmer-cap/private-home`, every UUID (session
id, record ids) is a numbered placeholder of the form
`00000000-0000-4000-8000-<n>`, and the socket path's process id is `PID`.
Timestamps are as captured.

The exit codes and the "file absent / present" column are not in the stream:
the capture driver recorded them. The measurement document,
`docs/measurements/glimmer/2027-01-01-qualification.md`, has the full account.
