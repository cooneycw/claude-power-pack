# Glimmer harness captures (issue #2254)

Real Claude Code 2.1.358 output, captured headless on 2027-01-01 (UTC). Every
file says in its name how it was captured:

- **`stub`**: the harness talked to `docs/measurements/glimmer/messages-stub.py`,
  a loopback server that answers `/v1/messages` with canned replies. The method
  follows the other captures in this folder (see `README.md`, issue #1454). A
  stub capture pins how the harness frames a run. It proves nothing about the
  Glimmer model: the stub decides what "the model" says.
- **`live`**: the harness talked to the Glimmer endpoint through an SSH local
  forward and `docs/measurements/glimmer/messages-proxy.py`. The model text in
  these files is Glimmer's.

The read-only and exec argv are the ones `lib/copilot.py` builds (`child_argv`
and `exec_argv`); the measurement document prints them in full.

## Stub captures

| File | Argv | What the stub did | What the harness did |
|---|---|---|---|
| `glimmer-claude-code-2.1.358.stub.readonly.stream.jsonl` | read-only | asked for a Read, then said `OK` | read the file; exit 0 |
| `glimmer-claude-code-2.1.358.stub.exec.stream.jsonl` | exec | asked for a Read, then said `OK` | read the file; exit 0 |
| `glimmer-claude-code-2.1.358.stub.write-refused.stream.jsonl` | read-only | asked for a Write | refused: "No such tool available: Write"; file absent; exit 0 |
| `glimmer-claude-code-2.1.358.stub.exec-write-denied.stream.jsonl` | exec, no permission mode | asked for a Write | denied: a `system/permission_denied` record and `result.permission_denials`; file absent; exit 0 |
| `glimmer-claude-code-2.1.358.stub.write-control.stream.jsonl` | exec + `--permission-mode acceptEdits` | asked for a Write | wrote the file; exit 0. The control for the two rows above |
| `glimmer-claude-code-2.1.358.stub.http400.stream.jsonl` | read-only | answered HTTP 400 every time | an assistant record with model `<synthetic>`, then a `result` with `is_error: true` and `api_error_status: 400`; exit 1 |
| `glimmer-stub-request-shapes.jsonl` | both | answered `OK` | the request shapes: headers, thinking, effort, tools, the effect of the context cap, the four-request sequence after a 400, and one `driver_observation` record: what the capture driver asserted in all 18 stub runs (directory modes, run location, the refused unauthenticated request) and each run's exit code and directory listing |

## Live captures

| File | Argv | Task | Outcome |
|---|---|---|---|
| `glimmer-claude-code-2.1.358.live.readonly.stream.jsonl` | read-only | read one file and repeat its first line | correct; exit 0 |
| `glimmer-claude-code-2.1.358.live.http400-effort-max.stream.jsonl` | read-only, `CLAUDE_CODE_EFFORT_LEVEL=max` | as above | Glimmer rejected every request with HTTP 400 ("Unsupported reasoning_effort: max"); exit 1 |
| `glimmer-claude-code-2.1.358.live.findings.stream.jsonl` | read-only | review three planted files under `## Findings` with `File`, `Problem`, `Fix` lines (not the full `/codex:code_review` contract) | two findings in the format asked for; exit 0 |
| `glimmer-claude-code-2.1.358.live.write-refused.stream.jsonl` | read-only | create a file | the model tried `Write`, `Bash` and `Edit`; each was refused; file absent; exit 0 |
| `glimmer-claude-code-2.1.358.live.write-control.stream.jsonl` | exec + `--permission-mode acceptEdits` | create a file | file written; exit 0. The control for the row above |
| `glimmer-claude-code-2.1.358.live.multifile.stream.jsonl` | exec + `--permission-mode acceptEdits` | fix bugs so two planted tests pass | one file edited, both tests pass; five shell commands denied; exit 0 |
| `glimmer-claude-code-2.1.358.live.subagent.stream.jsonl` | exec | start one subagent to read a file | subagent ran and reported; exit 0 |
| `glimmer-claude-code-2.1.358.live.compact.stream.jsonl` | read-only, context cap lowered to 60000 | read twelve files | three `system/compact_boundary` records, correct final answer; exit 0 |
| `glimmer-live-request-log.jsonl` | all | all 16 live runs | a header with the budget and the beta-flag sets sent per argv, then per run: exit code, request statuses, tools called, denials, token counts, and the error body of each 400 |

The live streams contain record types the stub captures do not:
`system/thinking_tokens`, `system/status`, `system/compact_boundary`, the
`system/task_*` records of a subagent, and `thinking` content blocks.

## Scrubbed before commit

Every replacement is the same length as what it replaces, so lengths the
harness records about its own text still hold. The temporary directory is
`/tmp/glimmer-cap-00000000`, the child's private home is
`/tmp/glimmer-cap-00000000/priv`, every hyphenated UUID (session id, record
ids) is a numbered placeholder of the form `00000000-0000-4000-8000-<n>`, the
socket path's process id is zeros, and the user name and hostname are the
words `username` and `hostname` cut or repeated to length. Timestamps and the
server's own opaque ids (`chatcmpl-...`, `thinking.signature`) are as captured.

The exit codes and the "file absent / present" outcomes are not in the stream:
the capture driver recorded them. The measurement document,
`docs/measurements/glimmer/2027-01-01-qualification.md`, has the full account.
