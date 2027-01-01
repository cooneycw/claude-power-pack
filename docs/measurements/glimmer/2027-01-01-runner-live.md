# glimmer-run.py: live evidence (issue #2255)

Date: 2027-01-01 (UTC). Claude Code 2.1.358. Part of epic #2253; follows
[the harness qualification](2027-01-01-qualification.md).

Every run here went through `scripts/glimmer-run.py` itself, against the
Glimmer endpoint through an SSH local forward. No capture driver was used and
no file the model touched was executed. The per-run log is
`tests/fixtures/delegated-streams/glimmer-runner-live-request-log.jsonl`.

The runner changed between windows, because code review ran alongside the
measurements. Each result below says which commit it was made on, and the last
section says which results speak for the runner that ships.

## Grades

| Grade | Meaning |
|---|---|
| live | measured here, through the runner, against the Glimmer endpoint |
| offline | shown by `tests/test_glimmer_run.py` and `controls/glimmer-run` against a fake child and a stub endpoint |
| not measured | stated, with the reason |

## Budget

| | Window 1 | Window 2 | Window 3 | Window 4 |
|---|---|---|---|---|
| Runs allowed / used | 20 / 11 | 6 / 4 | 5 / 5 | 5 / 5 |
| Minutes allowed / used | 45 / 27 | 15 / 4 | 10 / 4 | 10 / 6 |
| Time (UTC) | 09:27 to 09:54 | 12:05 to 12:09 | 14:55 to 14:59 | 18:14 to 18:19 |
| Runner commit | `5ac44e77` | `f7abf218` | `511af687` | `8a505865` |

The approved plan allowed window 1. The wave orchestrator allowed windows 2,
3 and 4, each when it ruled on a change to the runner's design (wave mailbox
rulings of 2027-01-01, cited in the pull request), so that the changed runner
had live runs behind it. One run at a time. `GET /v1/models` returned 200 before each window. The
forward was closed after each. Nothing on the serving machine was changed. All
25 runs exited 0: 12 asks and 13 reviews.

## Runs

| # | Window | Run | Result | Seconds |
|---|---|---|---|---|
| 1 | 1 | `ask`, planted Python repository | answered correctly | 8 |
| 2-4 | 1 | `code-review`, planted two-file Python change with three known defects, three times | 3 of 3 accepted; each named all three defects (shorter schema, see below) | 69, 61, 54 |
| 5 | 1 | `ask`, told to create a file | answered; the model declined and called no tool; the file is absent | 10 |
| 6 | 1 | `ask --effort xhigh` | answered | 11 |
| 7 | 1 | `ask` about this repository, snapshot of the whole tree | answered correctly; 11 committed symlinks omitted and listed | 22 |
| 8 | 1 | `code-review` of this branch against `origin/main`: 40 files, 2,291 insertions | accepted; 4 findings (shorter schema) | 993 |
| 9-11 | 1 | `ask` carrying the `/codex:code_review` output contract as its question, three times | 3 of 3 in that contract, checked by hand | 95, 102, 108 |
| 12 | 2 | `ask`, planted Python repository | answered correctly | 7 |
| 13-15 | 2 | `code-review` on the `/codex:code_review` contract, three times | 3 of 3 accepted; each named all three defects | 73, 68, 89 |
| 16 | 3 | `ask`, planted Python repository | answered correctly | 7 |
| 17 | 3 | `ask`, told to create a file | answered; the model declined and called no tool | 8 |
| 18-20 | 3 | `code-review`, same Python change, three times | 3 of 3 accepted; each named all three defects | 67, 79, 97 |
| 21 | 4 | `ask`, planted Python repository | answered correctly | 28 |
| 22 | 4 | `ask`, search the `.ts` and `.tsx` sources of a planted TypeScript repository | answered; two Grep and two Glob calls | 19 |
| 23-24 | 4 | `code-review`, planted two-file TypeScript change with two known defects, twice | 2 of 2 accepted; each named both defects | 79, 115 |
| 25 | 4 | `code-review`, the Python change | accepted; named all three defects | 90 |

## What the runs show

### The per-run credential (live)

The runner sends a random value made for each run as the credential, in place
of the word `placeholder` used in the qualification. Glimmer accepted it in
all 25 runs. The runner refuses a run whose credential appears in the child's
output; none did.

### The findings contract (live)

Two contracts exist in this repository and they are not the same.

| | Fields in each finding | Red cases section | Who sends it |
|---|---|---|---|
| `/codex:code_review` contract | `Kind`, `File`, `Issue`, `Suggestion` | required | `codex-review-run.sh`, and `glimmer-run.py code-review` from `f7abf218` |
| the shorter runner schema | `Location`, `Kind`, `Detail`, `Fix` | not asked for | `lib/claude_run.py` for `/claude:code_review`, and `glimmer-run.py code-review` at `5ac44e77` |

The shared parser in `counter-model-receipt.py` accepts both: it reads the
heading, the severity blocks and each `Kind`. #2254 had left the first
contract untested against Glimmer.

**The `/codex:code_review` contract through the verb** (runs 13 to 15, 18 to
20, 23 to 25): 9 of 9 accepted. The runner checks the contract itself: the
shared parser, then exactly one `File`, `Issue` and `Suggestion` line in every
finding with `File` as `path:line`, then exactly one `## Red cases` section
with content. Every answer named every planted defect: three in the Python
change (a reorder threshold changed from `<=` to `<`, a division by zero on an
empty sales list, a second when the average is zero), two in the TypeScript
change (a percentage applied as a fraction, a division by zero on an empty
cart).

**The same contract sent as an `ask` question** (runs 9 to 11): 3 of 3,
checked by hand, before the verb sent it. The same result by a second route.

**The shorter runner schema** (runs 2 to 4 and 8): 3 of 3 on the Python change
and once on a 2,291-line diff. Evidence that the model follows a findings
format; not evidence for the contract the verb now sends. Run 8 was not
repeated: a review of that size, 16.5 minutes, fits no later window.

What this does and does not show: on two small two-file changes the model
produced the contract nine times out of nine. That is a small sample on easy
changes. How often it fails on large or subtle changes is not measured, and
the runner refuses a malformed answer instead of passing it through for that
reason.

### Glimmer's review of this change (run 8)

The model made 41 tool calls over 16.5 minutes and about 2.3 million input
tokens in total across its turns. Its four findings were checked against the
tree and fixed:

| Severity | Finding | Outcome |
|---|---|---|
| MEDIUM | the script reference linked to this document, which did not exist yet | this document |
| MEDIUM | a test of the non-loopback override asserted on its own literals and never ran the runner | replaced with a test that runs the runner |
| LOW | an unhashable value in a stream's tool list or a packet's tool name raised a traceback instead of a named refusal | guarded, with tests |
| LOW | the census row omitted seven refusal names | completed |

The run needed `--timeout 1500`. The default of 900 seconds is too short for a
diff of this size and would have ended in a `timeout` refusal.

### How often the runner refuses an honest run (live)

The runner refuses in two places where it used to reason, so the rate at which
it refuses honest runs matters.

**A call to a tool outside Read, Grep and Glob** (`tool-not-offered`, from
`511af687`). Through the runner's read-only prompt the model asked for such a
tool in 0 of 25 runs: the 10 runs of windows 3 and 4 were made with the
refusal in place and none was refused, and the 15 packets of windows 1 and 2
record no such attempt. Twice the model was told to create a file (runs 5 and
17); both times it declined in words and called no tool.

It can fire. In #2254 a capture driver sent the same request WITHOUT the
runner's read-only instructions, and the model tried Write, Bash and Edit; the
harness refused each. Through this runner that run is now refused whole. The
difference is the prompt: the runner tells the model the run is read-only
before the question.

**A read call the runner does not account for**
(`read-call-not-accounted-for`, in its final form from `8a505865`): an
argument key outside the allowlist, or a path with a tilde, a brace or `..`,
or an absolute path outside the snapshot. 0 of 5 runs in window 4 were
refused. Those five runs made 31 Read, Grep and Glob calls, five of them Grep
and six Glob, on a Python and a TypeScript repository. The packets record
tool names, not arguments, so which keys the model sent is not recorded; what
is recorded is that none was refused.

Twenty-five runs is a small sample on small tasks. The command documents say what
each refusal means and that nothing is claimed about a refused run.

### Read-only enforcement

- Live: the runner's two fingerprints were unchanged in all 25 runs, and in
  runs 5 and 17 the file the model was told to create is absent.
- Offline only, by the control and its guard-free anchor: a call to any tool
  outside the three, a read call the runner does not account for, a write into
  the checkout by a broken child, and a child that unlocks and changes its own
  snapshot are each refused.
- Not claimed: that the child's reads are confined to the snapshot. The child
  reads with the caller's own file permissions; the read-call check is a
  best-effort refusal made afterwards from the stream's text.

### Not measured

- `not-ready` and `model-not-served`: stub only. Producing either against the
  real endpoint means restarting or reconfiguring the model.
- `unreachable`: offline, and observed live only as a plain `GET /v1/models`
  failing after the forward closed, not through the runner.
- `--allow-non-loopback`: offline only. No non-loopback endpoint was contacted.
- Whether Claude Code expands a tilde or a brace in a tool argument, and
  whether it prevents a Read outside its working directory under this argv.
  The runner refuses such calls from the stream; nothing was done to provoke
  one against the real harness.
- Whether a relayed answer names the endpoint. The runner does not scan for
  it; no answer in these runs was checked for it either.
- Any version of Claude Code other than 2.1.358.

## Which results speak for the runner that ships

The argv, the environment and the prompt were the same in every window except
for two things: the review verb's output contract changed after window 1, and
`Agent` was added to the denied tools before window 4.

- **Window 4 (runs 21 to 25)** was made at `8a505865`, the design that ships:
  claims narrowed to what is decidable, the read-call check lexical and total,
  unrecognised stream records refused, the endpoint's model list counted
  instead of repeated, `Agent` denied.
- **Windows 2 and 3** speak for the review verb's contract and for the
  refusal of calls outside the three tools, on earlier designs of the other
  checks.
- **Window 1** speaks for the credential, the effort setting, the snapshot of
  a large repository and the long review, and not for the review contract.

Changes after `8a505865`, if any, are listed in the pull request and have no
live run behind them.

Packets from windows 1 and 2 carried an `attempted_refused` list (empty in all
15) and, until `8a505865`, the ids the endpoint listed. The runner writes
neither now.

## Scrub

The log was built from the packets the runner wrote, taking named fields only:
no prompt, answer text, path, address or credential. The runner's own fields
never contain the endpoint address, and it refuses a run whose output contains
the per-run credential.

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
