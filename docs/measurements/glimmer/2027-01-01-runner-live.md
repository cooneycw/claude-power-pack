# glimmer-run.py: live evidence (issue #2255)

Date: 2027-01-01 (UTC). Claude Code 2.1.358. Two live windows: runs 1 to 11
with the runner at commit `5ac44e77` of the issue branch, and runs 12 to 15 at
commit `f7abf218`, after the fixes from the first code review. Part of epic
#2253; follows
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

| | Window 1 | Window 2 |
|---|---|---|
| Runs allowed / used | 20 / 11 | 6 / 4 |
| Wall time allowed / used | 45 minutes / 27 (09:27 to 09:54 UTC) | 15 minutes / 4 (12:05 to 12:09 UTC) |
| Runner commit | `5ac44e77` | `f7abf218` |
| Concurrency | one at a time | one at a time |

`GET /v1/models` returned 200 before each batch. The forward was closed after
each window. Nothing on the serving machine was changed. All 15 runs exited 0.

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
| 12 | `ask`, planted repository, fixed runner | answered correctly; 3 read tools | 7 |
| 13-15 | `code-review` on the `/codex:code_review` contract, same planted change, fixed runner, three times | 3 of 3 accepted by the runner's contract check; each named all three defects | 73, 68, 89 |

### The per-run credential (live)

The runner sends a random value made for each run as the credential, in place
of the word `placeholder` used in the qualification. Glimmer accepted it in
all 15 runs. The runner's own check refuses a run whose credential appears in
the child's output; none did.

### The findings contract (live)

Two contracts exist in this repository and they are not the same.

| | Fields in each finding | Red cases section | Who sends it |
|---|---|---|---|
| `/codex:code_review` contract | `Kind`, `File`, `Issue`, `Suggestion` | required | `codex-review-run.sh`, and `glimmer-run.py code-review` from commit `f7abf218` |
| the shorter runner schema | `Location`, `Kind`, `Detail`, `Fix` | not asked for | `lib/claude_run.py` for `/claude:code_review`, and `glimmer-run.py code-review` at `5ac44e77` |

The shared parser in `counter-model-receipt.py` accepts both: it reads the
heading, the severity blocks and each `Kind`. The first code review of this
change pointed out that the verb was sending the shorter one, and the verb was
changed to the `/codex:code_review` contract. #2254 had left that contract
untested against Glimmer.

**The `/codex:code_review` contract through the verb that ships** (grade:
live, window 2, runs 13 to 15). 3 of 3 accepted. The runner now checks the
contract itself: the shared parser, then a `File`, `Issue` and `Suggestion`
line in every finding, then exactly one `## Red cases` section with content.
Each answer had three findings, all `correctness`, all four fields in each,
a red cases section, and named the three planted defects: a reorder threshold
changed from `<=` to `<`, a division by zero on an empty sales list, and a
second division by zero when the average is zero. The packets validate.

**The same contract sent as an `ask` question** (grade: live, window 1, runs 9
to 11). 3 of 3, checked by hand with the shared parser, before the verb sent
it. Kept here as what it is: the same result by a second route.

**The shorter runner schema through the verb as it then was** (grade: live,
window 1, runs 2 to 4 and 8). 3 of 3 on the planted change and once on a
2,291-line diff. This is evidence that the model follows a findings format. It
is not evidence for the contract the verb now sends, and run 8 was not
repeated: a review of that size does not fit the second window.

What this does and does not show: on one small two-file change the model
produced each format three times out of three. That is a small sample on an
easy change. How often it fails on large or subtle changes is not measured,
and the runner refuses a malformed answer instead of passing it through for
that reason. The large-diff run exercised the shorter schema only.

### Glimmer's review of this change (run 8)

The model made 41 tool calls over 16.5 minutes and about 2.3 million input tokens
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
  afterwards. The runner's fingerprints were unchanged in all 15 runs.
- Live, window 2: the fixed runner checks every Read, Grep and Glob path
  against the snapshot directory. In runs 12 to 15 the real harness's paths
  all lay inside it, so the check does not refuse honest runs.
- The case where the model does attempt a write and the harness answers "No
  such tool available" was measured live in #2254, not here. The runner accepts
  that recorded stream and reports the attempts (offline test over the #2254
  fixture).
- A write that completes, a non-read tool that ends in any other error, a read
  outside the snapshot, and a write into the checkout by a broken child are
  each refused: offline only, by the control and its guard-free anchor.

### Not measured

- `not-ready` and `model-not-served`: stub only. Producing either against the
  real endpoint means restarting or reconfiguring the model.
- `unreachable`: offline, and observed live only as a plain `GET /v1/models`
  failing after the forward closed, not through the runner.
- `--allow-non-loopback`: offline only. No non-loopback endpoint was contacted.
- Whether Claude Code itself prevents a Read outside its working directory
  under this argv. The runner detects such a read in the stream and refuses;
  nothing was done to provoke one against the real harness.
- Any version of Claude Code other than 2.1.358.

## Which code each run was made on

Runs 1 to 11 were made at `5ac44e77`. The four fixes from Glimmer's review and
the fixes from the first Codex review came after them; runs 12 to 15 were made
at `f7abf218`, which has all of those. The review verb changed contract
between the two, so runs 2 to 4 and 8 do not speak for the verb that ships;
runs 13 to 15 do. The fixes from the second Codex review came after
`f7abf218` and have no live run behind them: they tighten what the runner
refuses (an exact match on the harness's refusal text, per-tool path checks,
the answer being the model's last reply, an exact offered-tool list, a
`path:line` shape for `File`). Each was checked offline against the real
streams recorded in #2254 and in these windows' packets: every one of the six
review answers recorded here has `File` lines of that shape, and in all 14
recorded streams the terminal answer is the model's last text block.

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
