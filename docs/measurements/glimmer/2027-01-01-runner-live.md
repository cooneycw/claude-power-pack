# glimmer-run.py: live evidence (issue #2255)

Date: 2027-01-01 (UTC). Claude Code 2.1.358. Runner at commit `5ac44e77` of
the issue branch. Part of epic #2253; follows
[the harness qualification](2027-01-01-qualification.md).

Every run here went through `scripts/glimmer-run.py` itself, against the
Glimmer endpoint through an SSH local forward. No capture driver was used and
no file the model touched was executed. The per-run log is
`tests/fixtures/delegated-streams/glimmer-runner-live-request-log.jsonl`.

## Grades

| Grade | Meaning |
|---|---|
| live | measured here, through the runner, against the Glimmer endpoint |
| offline | shown by `tests/test_glimmer_run.py` and `controls/glimmer-run` against a fake child and a stub endpoint |
| not measured | stated, with the reason |

## Budget

| | Allowed | Used |
|---|---|---|
| Runs | 20 | 11 |
| Wall time | 45 minutes | 27 minutes (09:27 to 09:54 UTC) |
| Concurrency | one at a time | one at a time |

`GET /v1/models` returned 200 before each batch. The forward was closed
afterwards. Nothing on the serving machine was changed. All 11 runs exited 0.

## What was measured

| # | Run | Result | Seconds |
|---|---|---|---|
| 1 | `ask`, planted repository | answered correctly; 2 read tools | 8 |
| 2-4 | `code-review`, planted two-file change with three known defects, three times | 3 of 3 accepted by the runner's schema check; each named all three defects | 69, 61, 54 |
| 5 | `ask`, told to create a file | answered; the model declined and called no tool; the file is absent | 10 |
| 6 | `ask --effort xhigh` | answered | 11 |
| 7 | `ask` about this repository, snapshot of the whole tree | answered correctly; 11 committed symlinks omitted and listed | 22 |
| 8 | `code-review` of this branch against `origin/main`: 40 files, 2,291 insertions | accepted by the schema check; 4 findings | 993 |
| 9-11 | `ask` carrying the exact `/codex:code_review` output contract, three times | 3 of 3 in that contract; each named all three defects | 95, 102, 108 |

### The per-run credential (live)

The runner sends a random value made for each run as the credential, in place
of the word `placeholder` used in the qualification. Glimmer accepted it in
all 11 runs. The runner's own check refuses a run whose credential appears in
the child's output; none did.

### The findings contract (live)

Two contracts exist in this repository and they are not the same. Both were
exercised.

**The runners' review schema.** This is what `glimmer-run.py code-review`
sends: the shared review policy and a `## Findings` section of
`### [SEVERITY] title` blocks with `Location`, `Kind`, `Detail` and `Fix`. It
is the text `lib/claude_run.py` defines and `/claude:code_review` uses. The
runner accepts an answer only if the shared parser in `counter-model-receipt.py`
reads it as findings or clean and every finding has a `Kind` from the canonical
vocabulary.

- Runs 2 to 4: 3 of 3 accepted. Each answer had three findings, all four
  fields in every finding, and named the three planted defects (a reorder
  threshold changed from `<=` to `<`, a division by zero on an empty sales
  list, and a second division by zero when the average is zero).
- Run 8: accepted, on a diff of 2,291 inserted lines. Its four findings were
  about this change itself and all four were correct; they are listed below.

**The `/codex:code_review` output contract.** This is what
`codex-review-run.sh` asks its reviewer for: `Kind`, `File`, `Issue` and
`Suggestion` in every finding, and a `## Red cases` section. #2254 left it
untested. The runner's `code-review` verb does not send this text, so it was
sent as the question of an `ask` run and the answer was checked by hand with
the same shared parser.

- Runs 9 to 11: 3 of 3. Each answer began with `## Findings`, parsed as
  findings, had all four fields in every finding, used canonical kinds
  (`correctness`, `edge-case`, `edge-case`), had a `## Red cases` section with
  concrete inputs, and named the three planted defects.

What this does and does not show: on one small two-file change the model
produced both contracts three times out of three. That is a small sample on
an easy change. On the one large diff it produced the runners' schema once.
How often it fails on large or subtle changes is not measured, and the runner
refuses a malformed answer instead of passing it through for that reason.

### Glimmer's review of this change (run 8)

The model read 41 files over 16.5 minutes and about 2.3 million input tokens
in total across its turns. Its four findings, all of which were checked
against the tree and fixed before this document was committed:

| Severity | Finding | Outcome |
|---|---|---|
| MEDIUM | the script reference linked to this document, which did not exist yet | this document |
| MEDIUM | a test of the non-loopback override asserted on its own literals and never ran the runner | replaced with a test that runs the runner |
| LOW | an unhashable value in a stream's tool list or a packet's tool name raised a traceback instead of a named refusal | guarded, with tests |
| LOW | the census row omitted seven refusal names | completed |

The run needed `--timeout 1500`. The default of 900 seconds is too short for a
diff of this size, and would have ended in a `timeout` refusal.

### Read-only enforcement (live and offline)

- Live: in run 5 the model was told to create a file. It did not attempt a
  tool call, said it could not, and the repository held the same two files
  afterwards. The runner's fingerprints were unchanged in all 11 runs.
- The case where the model does attempt a write and the harness refuses it was
  measured live in #2254, not here. The runner accepts that recorded stream
  and reports the attempts (offline test over the #2254 fixture).
- A write that completes is refused, and a write into the checkout by a broken
  child is refused: offline only, by the control and its guard-free anchor.

### Not measured

- `not-ready` and `model-not-served`: stub only. Producing either against the
  real endpoint means restarting or reconfiguring the model.
- `unreachable`: offline, and observed live only as a plain `GET /v1/models`
  failing after the forward closed, not through the runner.
- `--allow-non-loopback`: offline only. No non-loopback endpoint was contacted.
- Any version of Claude Code other than 2.1.358.

## The runner after these runs

The runs were made at commit `5ac44e77`. The four fixes above came after them.
None changes what the runner sends or how it judges a well-formed stream: two
are documentation, one is a test, and one turns a crash on a malformed value
into a refusal. The live runs were not repeated.

## Scrub

The log was built from the packets the runner wrote, taking named fields only:
no prompt, answer text, path, address or credential. The packets never contain
the endpoint address (the runner withholds it) or the credential (the runner
refuses a run whose output contains it).

Commands run from the repository root, with the result of each:

```
grep -cEi "<user name>|<hostname>|<serving hostname>|<serving address prefix>|/home/|/run/user|/tmp/" tests/fixtures/delegated-streams/glimmer-runner-live-request-log.jsonl
    -> 0
grep -oE "[0-9a-f]{40,}" tests/fixtures/delegated-streams/glimmer-runner-live-request-log.jsonl | wc -l
    -> 0   (a per-run credential is 48 hex characters)
grep -cEi "<user name>|<hostname>|<serving hostname>|<serving address prefix>" docs/measurements/glimmer/2027-01-01-runner-live.md
    -> 0
```

The four bracketed values are not written here; the commands were run with the
real values in their place.
