# ADR 0007: Counter-model review is part of the default lifecycle

- Status: Accepted
- Date: 2026-09-15
- Amended: 2026-09-16 (#1015 - the skip-reason set narrowed to the inability class)
- Amended: 2026-09-16 (#1017 - the retirement trigger was evaluated and met;
  the `/flow:auto_codex` alias is retired)
- Amended: 2026-10-26 (#1580 - schema 4 records every model in a resumed
  Codex implementation while the reviewer remains scalar and independent)
- Issue: #934
- Supersedes: the separate `/flow:auto_codex` review stage
- Related: [ADR 0008](0008-instrument-negative-control-bound.md) (this stage's
  second product is red cases, which is what 0008's bound asks for, sourced from
  a model that did not author the design), [ADR 0009](0009-oscillation-control.md)
  (advisory-vs-blocking is a two-sided choice, so the triggers below are
  committed here before shipping), #932 (the `instrument` definition), #775 (the
  ELI5 gate's no-bypass property, untouched).

## TL;DR

A second model reads the branch before the PR exists, **by default**, as part of
`/flow:auto`. The rule is a property - *the reviewing model must not be the
implementing model* - not a tool name. It is **advisory**: findings never fail a
run. Every run writes a **receipt**, including a skip.

## The measurement, corrected

Issue #934 was opened on the finding that the stage had run on **0 of 200**
merged PRs. That number was true when written and is no longer. Re-derived on
2026-09-15 over merged PRs #585..#1000, with its positive control:

| | |
|---|---|
| merged PRs examined | 200 |
| bodies containing `Codex pre-PR review` | **21** |
| positive control (a marker known to be present) | 197 |
| empty bodies (which would fake a zero) | 0 |

Broken down by merge date, the shape is the point:

| window | ran / merged |
|---|---|
| 2026-07-18 .. 09-13 | **0 / 170** |
| 2026-09-14 | 4 / 7 |
| 2026-09-15 | 17 / 23 |

**What changed was not appetite.** A wave orchestrator declared
`driver: flow:auto_codex` in wave policy, and every worker in that wave drove on
it. So the thesis is not "nobody wants this stage". It is:

> An opt-in stage sitting next to a faster command exists exactly as long as
> someone with authority keeps re-imposing it per wave - and that mandate dies
> with the wave.

**Observer effect, stated rather than buried.** The number moved because of an
intervention by the party doing the measuring. That does not invalidate it - the
two-month zero is untouched, and the intervention is precisely the mechanism the
corrected thesis describes - but a later reader should not discover it for
themselves inside a footnote.

## The decision

1. **The stage runs in `/flow:auto` Step 6, by default.** Not a separate command,
   not a tenth step.
2. **The rule is a property, not a tool name.** `/codex:code_review` satisfies it
   today; a `qwen:auto` or `gemma:auto` lane inherits the requirement with no
   edit, and the rule survives the lane topology changing.
3. **A skip is a recorded state**, with one of a closed set of reasons. Not an
   omission.

   **Amended 2026-09-16 (issue #1015).** Owner ruling: *"the only condition for
   skipping a codex review is the inability to run codex."* The set is now
   `codex-absent` and `reviewer-unavailable` - two ways the reviewer could not
   be run, kept apart because "not installed on this host" and "invoked, and
   returned nothing usable" say different things about whether the stage is
   healthy. `no-diff` and `explicit-opt-out` were removed. An empty diff now
   gets an ordinary review and an ordinary `ran` receipt, and there is no
   discretionary skip at all - which is the half that matters, since a
   discretionary skip is the mechanism that produced 0 of 170. The reversal
   trigger is committed beside `SKIP_REASONS` in
   `scripts/counter-model-receipt.py`, per ADR 0009.
4. **It is advisory.** No finding fails a run. See the triggers below.
5. **One invocation, two outputs**: findings, and - for every instrument the
   change adds or modifies - the input that should make that instrument report
   the other verdict. That is verbatim what the Negative Control directive
   demands, sourced from a model that did not author the design.

### Why not a numbered step

Making it `Step 5/10` renumbers `/flow:auto`, and seven files cite `Step 3/9` -
including both #775 no-bypass guards, which hardcode the total. That cascade
buys prominence, and **prominence was never the defect**: the stage went unused
for 170 PRs because it lived in a separate command, not because it was
insufficiently visible inside one.

### Why not tier-bound

Issue #934 asks for the stage to be bound to tier: Tier 1 skips, Tier 2/3 gets
it. **There is no tier signal to bind to.** No `tier-1`/`tier-2`/`tier-3` labels
exist (the label list carries a stray `tier-4` and nothing else); 4 of 23 open
issues carry any label at all; and "tier" appears only in `/evaluate:issue` and
`spec/help.md` as prose about the concept. A search for a declared tier in issue
bodies finds only sentences *about* tiers.

So tier binding is deferred to a ticket that first makes tier a signal. What
ships instead is the property that matters more: **absent information reads as
RUN, never as skip.** Skip-by-omission is precisely the mechanism that produced
0 of 170.

## The receipt

`scripts/counter-model-receipt.py` writes one JSON file per run under
`docs/measurements/counter-model/`.

**Why not the PR body.** The stage used to record itself by appending a heading
to the PR body, which made adoption countable. That is a **marker**: written by
the thing being measured, and defeated by whoever writes it. PR #1000 ran two
review passes and fixed eleven findings, and greps as having had no cross-model
review - because its author rewrote the body by hand under a different heading.
The PR block is now a *rendering* of the receipt.

**Why in the repository.** Evidence about an instrument that does not live in
the tree cannot be re-derived by anyone else; a count held outside the repo is a
green nobody can audit. One file per run, so concurrent workers never conflict.

**Why on a skip too.** A skip with a receipt is a state. A skip without one is
indistinguishable from a stage that was never wired in - the exact condition
this issue was opened about, in which nothing anywhere recorded that the stage
had not run.

Query across runs (deduplicating cumulative snapshots that share `(issue, branch, run_id)` to the latest `(recorded_at, passes)`):

```bash
jq -s '
  def dedup_ran:
    ([.[] | select(.status=="ran" and (.run_id | type == "string" and length > 0))]
      | group_by([(.issue | tostring), (.branch // ""), .run_id])
      | map(max_by([.recorded_at, (.passes // 0)])))
    + [.[] | select(.status=="ran" and (.run_id | type != "string" or length == 0))];
  (dedup_ran) as $ran |
  {runs: (($ran | length) + ([.[] | select(.status!="ran")] | length)),
   ran: ($ran | length),
   accepted: ($ran | map(.counts.accepted) | add // 0),
   rejected: ($ran | map(.counts.rejected) | add // 0),
   proposed: ($ran | map(.red_cases.proposed) | add // 0),
   covered:  ($ran | map(.red_cases.already_covered) | add // 0)}' \
  docs/measurements/counter-model/*.json
```

**One run, one receipt per committed head; cumulative retries share `run_id` (#1269, #2138).** A run writes a
single receipt per `(branch, head)` carrying its cumulative totals - a re-review at the same commit is `--passes 2`, not a
second file - and the writer refuses a second `ran` receipt for the same branch
at the same `head`. When a delegated fix loop commits a retry at a new `head` within the same orchestration run, it carries the same `run_id` and cumulative totals; corpus readers (`review-yield-report.py` and the `jq` query above) collapse snapshots sharing `(issue, branch, run_id)` to the latest `(recorded_at, passes)` so cumulative retries are never double-counted. Receipts without `run_id` fall back to `(branch, runtime, session_id/thread_id)` in `review-yield-report.py`, and a new `head` with no shared `run_id` remains an independent run. A `ran` receipt also
records `reviewer_evidence` (`thread_id`, and the `rollout` path relative to the
Codex sessions directory), so the reviewer it names can be re-derived on the
host that ran it. Receipts written before #1269 carry neither and stay valid.

**The property holds in either direction (#1383).** On the delegated lanes the
roles invert: Codex implements and the supervising Claude session reviews the
diff in that lane's Step 5. The writer used to model only "Claude implements,
Codex reviews", so a delegated run could record nothing true - a `ran` receipt
derived as Codex reviewing its own code, or a skip claiming a reviewer was
absent. A delegated receipt now carries `"direction": "delegated"`, derives the
implementer from the delegated exec stream (`implementer_evidence`: `thread_id`,
`rollout`) and the reviewer from the Claude session (`reviewer_evidence`:
`session_id`). The direction is inferred from which evidence was supplied, never
declared. Nothing about the rule changes: a receipt naming one model on both
sides is refused whichever way round it claims to be, and a receipt with no
`direction` means the default one. Qwen and Gemma streams name no thread to read
a model from, so those lanes are refused rather than attributed.

**A resumed Codex implementation can have more than one implementer (#1580).**
Schemas 1-3 retain the scalar `implementer` field. Schema 4 instead carries a
nonempty, duplicate-free `implementers` list and no singular field. The writer
derives the list, in first-observed order, from every `turn_context.payload.model`
in the complete retained implementation rollout; callers cannot supply model
names or select a line, time, turn or history window. One malformed line, one
turn with no usable model, no turn contexts, or a missing/duplicated rollout
still refuses because the complete set is then unknown. A single observed model
continues to use the legacy scalar representation.

The reviewer remains one independently derived scalar identity. Multiple
reviewer turn models are still ambiguous and refuse. A `ran` schema-4 receipt is
valid only when that reviewer intersects none of the implementer identities;
the validator names an overlap and refuses the receipt for either member. This
is the original property applied to the actual population, not an exception to
it. Schema 4 also requires the Codex thread/rollout evidence pointer, including
on a skip, so a hand-built list without its derivation cannot validate.

That is a documented query rather than a summarising script, deliberately: a
number that decides whether this stage becomes blocking should be derived in the
open by whoever is deciding.

## The ratio is a MONITOR. The diversity number is the DISCRIMINATOR.

Item 4 of the issue asks for the accept/reject ratio to be visible, on the worry
that a counter-model whose every finding the author rejects is decorative.

The first reading says the opposite. Across the 14 runs whose PR bodies carry a
parseable counts line: **80 accepted, 2 deferred, 0 rejected.**

**A 0% rejection rate is equally consistent with an excellent reviewer and an
uncritical author**, and today's findings were independently checked and were
real - so it may simply be quality. That ambiguity is the point: **the
acceptance ratio cannot discriminate between those two worlds.** Only the
diversity number can -

> how many of the counter-model's proposed red cases were already covered by the
> implementer's tests.

Both models have read our conventions and share training corpora; correlation is
the expected failure mode, not an exotic one. And the issue's own framing, which
is pre-committed here because a disappointing result named in advance cannot be
quietly re-framed afterwards:

> **Near-total overlap is a real result, not a failure - it would mean the two
> models are not failing independently on this workload, which is the assumption
> the whole design rests on and which nobody has tested.**

Neither tail of the acceptance ratio is actionable without the diversity number.

### Reading 1 (adversarial change): 13 of 16 red cases novel

The first recorded run is this ADR's own change: **16 red cases proposed, 3
already covered** by the implementer's tests. 81% novel.

**Taken on an adversarial workload, and that has to be stated or it gets
discounted later by someone assuming the conditions were easy.** This was the
least favourable possible run for the hypothesis that the two models fail
independently:

- the change was authored by a session that had spent the entire day on this
  exact defect class - blind instruments, denominators, negative controls;
- two ADRs on that subject ([0008](0008-instrument-negative-control-bound.md)
  and [0009](0009-oscillation-control.md)) had merged that same afternoon, by
  the same author;
- the implementer was therefore primed, specifically and recently, on the kinds
  of gap a reviewer would look for.

If the counter-model were agreeing by shared corpus and shared conventions
rather than reviewing, **this is the run where that would have shown.** It did
not. A later reader comparing their own number against this one should know the
baseline was set under those conditions, not on a routine change.

### Reading 2 (ordinary change): 0 red cases, and 7 factual corrections

The second recorded run is the **v8.0.0 release cut** (#938) - a version bump,
about as ordinary a change as this repository produces, and deliberately chosen
because Reading 1's conditions were adversarial.

| | |
|---|---|
| red cases proposed | **0** |
| red cases already covered | 0 |
| findings accepted | 7 |
| findings rejected | 0 |

**The zero is a CONSIDERED zero, and that is the distinction this ADR asked
for.** No instrument changed in a version bump, so no instrument needs a red
case, and the reviewer said so in the prescribed words - *"None - no instrument
changed."* A missing section and a reasoned zero are different facts; the
receipt records the count, the transcript records that it was reached on
purpose.

**The value showed up somewhere else entirely.** All seven accepted findings
were **false claims about the tree in the release notes** - a document meant to
be read for the life of 8.x. Among them: a coverage fraction whose numerator was
not a subset of its denominator; two figures presented as execution counts that
are marker counts, restating this repository's own finding incorrectly; two
wrong ADR merge dates; and a "ceiling" that the tree's own `secret-scan` control
disproves.

**So the two readings measure different things, and both are the stage working.**
Reading 1 says the models fail independently on *implementation*. Reading 2 says
that on a change with no implementation to review, the stage still caught seven
assertions nobody would have re-derived. **A run that proposes zero red cases is
not a run that found nothing**, and a stage judged only by its red-case count
would have been switched off after this one.

The conditions of Reading 2 are worth stating too, in the other direction: it
was the PR where skipping the stage was most defensible - version-only, no code,
already reviewed subject matter. That is exactly why it ran.

Both readings are re-derivable from the committed receipts rather than from this
paragraph:

```bash
jq -s 'map({issue, status, counts, red_cases})' docs/measurements/counter-model/*.json
```

### When the stage earns its keep: the correction, not the original

Both readings above measure HOW MUCH a counter-model finds. A third kind of
evidence turned up across the same day, and it is about WHEN.

On three separate tickets, the second review pass caught a defect **introduced
by the first pass's own fix**:

| ticket | pass 1 found | pass 2 found in the FIX |
|---|---|---|
| #934 | the transcript parser scanned the whole document | scoping it to the Findings section let a fenced `## Example` truncate the section and drop every finding after it |
| #936 | four findings, including `(path, key)` is not an identity | **all four** of pass 2's findings were defects in pass 1's fixes - the annotation regex crossing a parameter separator, the value boundary accepting `60 * 60`, `--first-parent` paired with `--no-merges` dropping merge-delivered changes, and continuity checked between ADJACENT moves silencing a real reversal whenever an unrelated move landed between its halves |
| #987 | the default range reported UNKNOWN on a young repository | falling back to full history made a **shallow** clone report `none` for a history that reversed; refusing on `--is-shallow-repository` then failed the build for repositories shallow somewhere other than HEAD's ancestry |

Each correction created a defect the original did not have, and each was caught
only because someone looked again **after** the fix. On #936 that was not one
finding among several - it was every finding pass 2 produced.

Read the transcripts rather than this table: they are the evidence, and the
counts above were taken from them rather than from recollection.

**Why it is pass 2 every time rather than pass 1.** A correction is written under
more pressure than the original, because **the author already believes they
understand the problem.** The first pass reviews code written by someone still
forming a model of it; the second reviews code written by someone convinced they
have one. That is the worst possible state in which to review your own work, and
it is exactly the state a fix is authored in.

The practical consequence for this ADR's `/flow:auto` stage: **the bounded second
pass is not a re-check of the same thing.** It is the first review of the
correction, and a correction is a change like any other. A stage that reviewed
only original work would have shipped all three defects above - with the
original findings correctly fixed, and the fixes unexamined.

It also explains the cap. Two passes, never three: the second pass is the one
that reviews something nobody has reviewed, and a third would be re-reviewing
work that has already had that treatment.

## Advisory on day one, with both triggers committed

Advisory-vs-blocking is an exit-code policy, which is one of ADR 0009's own
tells, so the observation that would move it is committed here beside the
decision rather than left to judgement later. **Two-sided, because it is:**

**PROMOTE to blocking** when, across **N >= 10** recorded runs, the diversity
number shows the counter-model proposing red cases our own tests did *not*
already cover, at a rate that justifies the cost. That is independent failure,
measured.

**DEMOTE, or rethink the stage,** on either of:

- `rejected` trending toward the total - the issue's original worry: the stage
  is decorative and the author is no-opping it; or
- `rejected` staying at **zero** *while* the diversity number shows near-total
  overlap. That is the case the first reading points at, and it says the two
  models are not failing independently - in which case this stage is measuring
  agreement, not review.

## Acceptance item 4 is a measurement programme, not a deliverable

"Ten runs recorded with the diversity measurement" cannot be satisfied by a pull
request: ten runs happen over days, and gating a release blocker on wall-clock
time helps nobody. **This ADR ships the recorder, not the readings.** The
mechanism plus the first recorded run closes the ticket; the ten-run diversity
result is a follow-up reading against the triggers above. Item 4 is not skipped -
it is accumulating.

## What is not covered

- **The reviewing model's judgement is not exercised in CI.** Neither `codex`
  nor `git` is in the CI image, a live call spends the user's quota, and the
  reviewer is not deterministic across runs. The red case for the stage is built
  on **recorded transcripts**: the same nine-line file reviewed twice, once with
  a seeded defect and once without. What CI checks is the stage's handling of a
  reviewer's output.
- **A transcript that is absent, truncated, or off-format reads as
  `unparseable`, never as clean.** All three contain zero finding headings,
  which is byte-identical - to anything counting headings - to a review that
  found nothing wrong.
- Tier binding, as above.

## Consequences

- Every `/flow:auto` run spends a counter-model call, or records why it did not.
- The accumulated receipts are the first data this project has ever had about
  whether cross-model review finds anything the implementer would not have.
- `/flow:auto_codex` survived as a delegating alias with its own retirement
  trigger: **no live role in any wave declares `driver=flow:auto_codex`.**
  Retiring it while roles are driving on it removes the lifecycle command those
  sessions are executing.

  **The trigger was evaluated on 2026-09-16 (#1017) and found CLEAR, and the
  alias is retired.** Six waves enumerated from the registry's own top-level
  keys; four roles carried the driver, all of them in `cpp-completion` -
  `worker-A` released, `worker-B`/`C`/`D` stale - and zero were `live` or
  `unknown`. The non-zero match count is the load-bearing half: a green from a
  blind query and a green from a working one look identical, and `matched=4`
  is what distinguishes them.

  **Evaluating it changed how the trigger is held.** It was committed as a
  paragraph of shell beside the command, and running it showed that its first
  guard could not fire: `flow-wave-registry.sh list` exits 0 with an empty
  roster when the registry does not exist, so the branch that existed to say
  "the registry could not be enumerated" was unreachable and a host with no
  registry read `RETIREMENT: clear`. The procedure warned against exactly that
  collapse in three paragraphs and then performed it. It now lives in
  `scripts/flow-driver-retirement-check.sh` with four committed cases under
  `controls/flow-driver-retirement-check/` - a live role must block, an
  undetermined one must block, an absent registry must read unknown, and a wave
  of released and stale roles must clear - and it takes a `--driver` argument,
  so the next driver retirement inherits the instrument rather than improvising
  it. Its anchor is not an earlier revision of the gate but the check that was
  actually run while #1017 was filed: one pointed at `~/.claude/daemon/roster.json`,
  the wrong object, which reports clear on every input.

### Fresh flow model scope for a Codex implementer (#1557)

Whole-thread attribution remains the default: complete mixed implementer
contexts use schema 4, while unknown implementer contexts and mixed reviewer
contexts refuse.
An explicit `write --implementer-thread-id THREAD --implementer-flow-run RUN`
can derive the implementer for a genuinely fresh flow run. This is available only
for a `ran` receipt in the default review direction; reviewer and delegated
attribution keep their existing rules. Schema 3 records this additional evidence;
schemas 1 and 2 retain their contracts, and schema 4 is the whole-thread set
representation rather than a substitute for bounded fresh-flow evidence.
Independence, scope, network and credential
checks still apply, and enrollment still refuses a missing receipt.

The writer reads the complete, unfiltered original rollout snapshot. Only original
harness `event_msg` / `item_completed` / `CommandExecution` events from
`unified_exec_startup`, with completed status, integer exit 0, unique execution
identity and matching thread/turn identity, establish anchors. Printed tool response
blocks establish none. A new branch and worktree (`WT_CREATED=1`, fresh/cross-repo
lane, `WT_BASE=origin/main`) must join the issue, branch, base and current Git head.
Unique ordered literal reconcile/mint, begin-run and approval commands and observed
output stamps join the requested run and Git plan. Captured output must contain
exactly one exit marker per plan helper, all zero, and unique output anchors in
source order despite stdout/stderr interleaving. This is an observed metadata
join: aggregate output cannot establish which command emitted a marker.

Schema 3 always records `approval_execution: "unverified"`. It does not certify
that a workflow approval helper executed successfully or authenticate an approval.
An auxiliary Python command can print a stamp after a helper fails to launch;
that input may still establish the model scope, but can never produce a verified
approval claim. Public validation and source audit refuse a forged verified flag.
Fresh creation is stricter: its event contains only creation, or the bounded
stdout-file/cat transport and optional other-issue head-check, with no opaque
Python or other auxiliary command capable of supplying creation evidence.

The supported shell vocabulary is deliberately bounded: literal standalone helpers
separated by unquoted newlines/semicolons, closed quoted Python heredocs treated as
opaque plan data, literal driver/stale checks, registry registration, read-only rg
pipelines, and the captured uv preparation forms. Functions, conditions, loops,
eval, substitutions, dynamic helper arguments and unsupported shapes refuse.
Creation stdout may go to one literal absolute scratch path only when immediately
followed by `cat` of that path, with the original unique new-branch diagnostic,
initial HEAD and successful helper exit still captured. The audit never rereads
that historical scratch file. Append/stderr/dynamic redirection and quoted or escaped operator lookalikes are
unsupported. Status probes accept no inline environment overrides; flow session
identity assignments are the only supported helper prefixes.

Model scope begins with the earliest original context matching creation's
originating turn ID. Repeated contexts for that turn and every subsequent context
through snapshot EOF must agree. There is no caller-selected line, time, end or
model window. Evidence includes the source-relative rollout identity, full snapshot
byte length/hash, context/creation boundaries, exact anchor record digests and
excluded-prefix model population. Initial cleanliness is `measured-clean` only
when an original empty Git status probe supports it; otherwise it is `unmeasured`.
Observed dirty/contradictory state before begin refuses; a later clean probe cannot
erase it. Fresh creation and driver-clear output alone never mean measured clean.

Approval uses the actual `flow-plan-record.section_digest` semantics: SHA256 of the
run section with trailing newlines removed. The original stamp must match a unique
approved run-section prefix in the plan at the reviewed Git head, allowing appended
execution evidence while preserving the approved bytes. This is not a raw whole-file
hash and no baseline is restamped to force a match.

`audit-flow RECEIPT --codex-sessions-dir ROOT` re-derives the recorded captured
prefix and compares all evidence. Later appended transcript records do not change
what the receipt captured; altered or truncated captured bytes refuse. Run it from a checkout containing the recorded Git objects, including after normal
merge and worktree cleanup. Historical worktree paths come only from the hash-bound
creation event and compare as lexically normalized absolute text; the audit never
resolves or probes the former directory. The writer still binds the actual current
worktree and branch. Hashes bind bytes, not
authenticity: these receipts assert visible session/model scope, not complete
authorship, absence of hook/off-thread changes, or resistance to coordinated
forgery of both original log and receipt. Original unsupported history remains
unsupported; do not filter a rollout or fabricate a skip/run to enroll it.

## Runtime evidence adapters (issue #1584)

New reviews write schema 5 using the [runtime evidence contract](../agents/counter-model-evidence.md).
Implementer and reviewer evidence select adapters independently. Identity remains
runtime-derived, and the reviewer must differ from every implementing model.
Schemas 1-4 stay readable without migration. Full reviews retain the reviewer's
successful pre-review HEAD tool probe; diff-only reviews bind exact captured
input bytes against a freshly recomputed merge-base diff. This establishes the
recorded artifact, not the thoroughness of review or coverage of later commits.

## Codex fresh-flow attribution (#1557)

Moved here from `/flow:auto`'s Notes (#1850, owner ruling G3-3).

If an original Codex thread has earlier unrelated model contexts, whole-thread
attribution truthfully records all complete observed implementers in schema 4.
The receipt writer may instead use
`--implementer-thread-id THREAD --implementer-flow-run RUN` only when the
original full rollout proves fresh creation, ordered mint/begin/approval, Git plan
bindings and one model from the originating creation turn through snapshot EOF.
Use the original review exec stream and actual review counts. The writer records
schema 3 model-scope evidence, `approval_execution: "unverified"`, and
measured-clean/unmeasured initial cleanliness; observed dirt
refuses. Unsupported fresh-flow history falls back only to truthful whole-thread
attribution; incomplete identity evidence remains a refusal. Never filter a rollout,
choose a manual model window, invent a skip or bypass enrollment. `audit-flow RECEIPT` can
re-derive the captured original prefix. The exact supported commands and the limit: byte hashes and visible model scope do not prove all authorship.

## Tier 1 documentation-only skip (#1850)

Owner ruling, 2026-11-16: for a change whose APPROVED plan is Tier 1,
documentation-only and says "review skipped", the review may be skipped and
recorded as `skipped` with reason `tier-1-docs-only`. The tier claim is on the
honour system: it is bound to the plan the approver approved, and no check
re-derives it. A skip with no listed reason is still refused by the writer.
