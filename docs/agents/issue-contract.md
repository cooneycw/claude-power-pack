# Issue Contract

An issue is a contract between whoever wants an outcome and whoever delivers it.
The contract fails when everything in it reads as an order. A sentence naming the
goal, a sentence guessing at a design, and a sentence recording an assumption look
identical on the page, so an implementer builds the guess as faithfully as the goal
and has no way to tell which sentences are load-bearing.

This document is the canonical definition of that contract for this repository.
Other surfaces point here; they do not restate it.

## The five distinctions

| Distinction | What it is | How a reader treats it |
|-------------|-----------|------------------------|
| Outcome | The observable state to reach, and why it matters | Binding. Preserve it. |
| Constraint | A boundary the solution must respect, with the rationale behind it | Binding. Challengeable on evidence, never silently dropped. |
| Acceptance | Observable examples showing the outcome was reached | Binding as the evidence standard. |
| Proposed approach | A hypothesis about how to get there | Revisable. Substitute a better one and say so. |
| Assumption | Something believed but unverified | Not binding. An invitation to check. |

**These are distinctions a reader must be able to make, not five mandatory headings
or fields.** A two-sentence issue satisfies this contract when the distinctions are
legible from the sentences themselves. Do not invent an assumption or a proposed
approach to fill a slot: absence is a legitimate answer, and for a routine fix it is
usually the honest one. A form that forces a reporter to prescribe a design
manufactures exactly the blur this contract removes.

## Telling an outcome from a proposal

Substitute a different mechanism. If the sentence still says what the requester
wants, it was an outcome; if it becomes meaningless, it was a proposal.

| Written as | Reads as | Because |
|------------|----------|---------|
| "Remain responsive while processing continues" | Outcome | Survives swapping the queue for threads, streaming, or a smaller payload. |
| "Use a background queue" | Proposed approach | Names a mechanism. Swap it and nothing of the request is left. |
| "Must not add a new runtime dependency" | Constraint | A boundary on any mechanism, not a mechanism. |
| "The cache is probably the bottleneck" | Assumption | Hedged, unverified, and the work does not depend on it being true. |

**The heuristic identifies candidates; it never demotes an explicit requirement.** A
named mechanism can itself be a constraint: "use PostgreSQL, because this has to
integrate with the database we already run and support" names a mechanism and is
binding all the same. Naming a mechanism is what makes a sentence a candidate for
being a proposal, not what makes it one. When a sentence is written as a requirement,
or carries a rationale explaining why that mechanism specifically, it is a constraint
and the substitution test does not apply to it.

An implementer who replaces a proposed approach owes the requester the reason, not
permission - but that holds only while the substitution preserves the agreed outcome
and every constraint, and stays inside the authority and tool permissions the
implementer already has. A better implementation is not authorization to cross a
security, cost, or compatibility boundary: that is a constraint change, and it needs
evidence and agreement before it is made, not an explanation afterwards.

## Constraints and bindingness

A constraint is binding. Its rationale is not what makes it binding; the rationale is
what makes it **challengeable on the merits** rather than by preference.

- **A constraint with no recorded rationale is still a constraint.** Older issues are
  full of them. Preserve it provisionally, treat it as binding, investigate what it
  was protecting, and surface the ambiguity to whoever can answer. Do not downgrade
  it to a proposal because its reason is missing from the page.
- **Reclassifying a constraint requires evidence and agreement.** Evidence that the
  rationale does not hold here, plus whatever agreement the project's authority model
  requires for a consequential change.
- **Record the reclassification where the decision is reviewed** - the plan presented
  at the approval gate, the PR description, or the completion ledger's revisions line.
  Silent reclassification is the failure this section exists to prevent: an agent may
  argue a constraint away, but never quietly treat it as optional.

## Supported scope and proportional prevention

Approve the intended outcome and supported scope before choosing safeguards. Name
material exclusions and how unsupported cases are reported. Supporting additional
inputs or environments is additional scope; discovering them during review does
not automatically make them requirements.

A new mandatory gate, hook, or standing directive needs a justification beyond a
reproducible defect: observed recurrence or a credible severe consequence within
supported use, and an explanation of why permanent prevention is preferable to a
local correction. Include the maintenance and false-blocking costs. A red case
proves discrimination; a severity label expresses a judgment. Neither alone
establishes that permanent prevention is worthwhile.

A valid finding may be **accepted as a limitation**: its consequence is
understood, it remains unimplemented, and no future fix is promised. Record the
reason and decision authority in the existing plan, review disposition, or PR.
Reconsider it when evidence materially changes its frequency, consequence, or
supported scope.

Accepting a limitation cannot silently discharge an existing promise. If it
changes agreed acceptance or constraints, record the authorized revision or
withdrawal. Assess completion against that revised agreement.

**It is a disposition for a finding, not a fourth delivery state.** The three
dispositions under [Accounting for what was delivered](#accounting-for-what-was-delivered)
stay three: when accepting a limitation changes an acceptance item, that item is
Revised and needs the agreement a revision always needs. It grants no new
authority either. Only the existing decision authority accepts a limitation; an
agent still cannot waive a requirement, bypass a failing mandatory check, or call
an unexamined input a pass.

## Review triage and deferral

This section is the single statement of how counter-model review findings are
judged, triaged and deferred (#2136). Review prompts carry its exclusions and
rubric; command documents link here instead of restating it.

### Trust principal

A **trust principal** is everything that acts with the same authority: the
user's own shell, CPP helpers run by that user, and the files they own.
Sessions, containers, other users, network peers and untrusted file contents
are separate, less-trusted principals.

An action within a less-trusted principal's ordinary capabilities is **0
abnormal preconditions**. A trust-boundary crossing is never excluded and
never self-rejected, whatever words a finding or a fix uses to describe it.

### Standing exclusions

Reviewers do not report, and triage rejects, a concern that needs only:

- **(a)** malformed or corrupted bytes (for example embedded NULs) produced
  by CPP's own trusted local helpers, with no untrusted external input on the
  path;
- **(b)** filesystem self-sabotage in paths the same principal owns (a FIFO,
  device node or directory planted at a file path in its own `$HOME` or
  repository);
- **(c)** a race with a non-cooperating writer that is already outside a
  documented advisory-lock boundary.

(b) and (c) apply only when the planting or racing actor and the harmed code
are the same trust principal. A planted symlink in a session-writable
directory that a trusted process writes through is not (b); a CPP writer that
skips the documented lock is not (c).

### Severity rubric

- **CRITICAL / HIGH** - reachable with 0 abnormal preconditions in supported
  use.
- **MEDIUM** - needs realistic host or environment variance.
- **LOW** - needs 2 or more abnormal preconditions, or proposes a scope
  expansion. A scope expansion is still reported, labelled as one.

A reproducible correctness, security or data-loss defect under normal supported
inputs is always reported and never excluded.

**Kind ceiling (#2167).** `plan-bookkeeping`, `simplification` and
`test-adequacy` are at most MEDIUM. Judge the evidence first. If a finding
shows a reproducible production defect with 0 abnormal preconditions in
supported use, grade that defect even if reported as a missing test. The
ceiling never applies to correctness, security or data-loss defects.
From Pass 2 onward, defer capped findings without another fix-and-review
cycle. A demonstrated regression goes through the defect rubric above.

**Reversal (ADR 0009).** If post-merge `Origin:` records or the review yield
report trace at least two production regressions in one month to
`test-adequacy` findings downgraded under this rule, remove only
`test-adequacy` from the ceiling.

### Triage

- **Contested CRITICAL/HIGH from Pass 2 onward.** If a reviewer-rated
  CRITICAL/HIGH appears to involve 2 or more abnormal preconditions, a
  standing exclusion or the kind ceiling, get one read-only second
  counter-model opinion before any edit or fix request. Batch disputed
  findings from that pass in one independent `/claude:ask`, `/codex:ask` or
  `/agy:ask`. Choose a model independent of the implementer and original
  reviewer. Give it the reviewed commit, findings, supported inputs and
  evidence. Ask whether to uphold, downgrade or reject each
  rating under this rubric. If unavailable or inconclusive, ask the approver
  before editing.
  - Record the original rating, opinion, disposition and reason in the PR.
    An upheld CRITICAL/HIGH still blocks. For downgrades, apply the stop
    and deferral rules at the revised severity. Leave the reviewed HEAD
    intact for rejected or deferred findings.
  - The referee decides the dispute only. This consultation is outside
    the review pass count and cannot bind a receipt. After a fix, review
    the new final head at full scope.

- **Rejected (self-service).** A finding is rejected when it falls under a
  standing exclusion or needs 2 or more abnormal preconditions. It gets a
  one-line reason: no fix, no Nit Store entry, no issue and no approver prompt.
  The agent may not self-reject a finding the reviewer rated CRITICAL or HIGH;
  that needs the approver or a second counter-model opinion. Record every
  rejection, with its reason and the exclusion letter or precondition count,
  in the PR body's review dispositions.
- **Accepted limitation** stays approver-ruled. It is reserved for narrowing an
  explicit promise in the issue's own Outcome, Acceptance or Constraints (see
  [Supported scope and proportional prevention](#supported-scope-and-proportional-prevention)).
- **Reviewer limit.** The counter-model reviewer is NOT sole evidence for
  injection, path traversal or cross-principal file writes. It can find such a
  defect and still frame only its functional symptom: #2136 measured 31 of 33
  must-report observations, and both misses were found but framed that way. A
  change in that class also gets a second reviewer: Gemini via agy, or the
  pr-steward.

### Passes

- **Pass 1** is a full-scope review.
- **Pass 2** re-reviews the fix commits. The full tree stays in scope, and a
  regression is any behaviour change the fix commits cause anywhere. Each Pass-1
  CRITICAL/HIGH is given back to the reviewer for a resolved or not-resolved
  verdict.
  - When Pass 2 runs at the intended final head, run it at FULL scope (no
    `--since`). It then doubles as the receipt-binding final pass.
  - Otherwise it may be a delta pass (`codex-review-run.sh --since
    <pass-1 head> --prior-findings <file>`), which covers fix commits only and
    is refused when merged-in default-branch commits fall in the range.
  - A fix that changes a security decision predicate (a guard, allowlist,
    parser or authorization check) gets a full-scope pass, never the delta.
- **Stop rule.** Stop after Pass 2 when zero CRITICAL/HIGH remain. Any further
  fix-and-review cycle needs the approver.
- **Receipt accounting.** The stop rule counts fix-and-review cycles; a
  receipt's `--passes` counts every reviewer invocation. A full Pass 1, a delta
  Pass 2 and the receipt-binding final pass are 3 passes, written with
  `--extra-pass-reason`, as any count past 2 is.
- **Receipt-binding final pass.** Merge evidence is a FULL-scope receipt at the
  FINAL head. A delta (`--since`) receipt is never merge evidence. If the final
  head was not reviewed at full scope, run one full pass there; it is the
  receipt-binding final pass, not "Pass 3".
  - Its CRITICAL/HIGHs block as usual.
  - Its MEDIUM/LOWs go straight to deferral and start no new fix-and-review
    cycle, unless they are regressions from the fix commits.
  - The writer-side refusal of a full-scope claim on a delta base is #2137.

### Deferral

- **LOW** findings mint no GitHub artifact.
- An **out-of-scope MEDIUM** goes to the repository's Nit Store, never to
  `gh issue create` during review. Apply proportional prevention at
  monthly rollover per `docs/agents/nit-store-rollover.md` in the CPP checkout.
- A **HIGH**, or an explicit PR narrowing, that needs a follow-up issue gets
  at most ONE issue per file or subsystem, bundling every item that touches
  it.
  - Check for duplicates before creating it.
  - The reviewer's `Suggestion:` text goes under a revisable `Proposed
    approach`, never into binding `Acceptance` or `Done when`.

## How much document

| Tier | Shape of the work | What the contract lives in |
|------|-------------------|----------------------------|
| Tier 1 (surgical) | 1-3 files, single concern | A short issue body. No spec, plan, or tasks files. |
| Tier 2 (considered) | 4-10 files, new model or endpoint | A short issue body. A spec only if uncertainty or coordination warrants one. |
| Tier 3 (architectural) | New subsystem, security boundary, multi-issue effort | An authoritative spec under `.specify/specs/`; the issue links it. |

Tiers are defined in `.specify/memory/constitution.md`. When work is specified,
**the issue references the spec and the sections that govern it; it does not copy
them.** A copied spec becomes a second, drifting description of the same
requirement - the same failure the
[knowledge lifecycle](knowledge-lifecycle.md) prevents after delivery.

**Declare the tier as a line in the issue, not only as an inferred shape
(Nit Store #864, absorbed into #1499).** With no tier written down, no acceptance
criterion that binds something to tier (a gate, a routing rule, a reviewer's
scope) can be verified rather than eyeballed. An issue created or triaged by an
agent session states its tier as a literal contract line, `Tier: 1` / `Tier: 2` /
`Tier: 3`, near the top of the body. A human-filed issue through
`.github/ISSUE_TEMPLATE/feature-request.yml` declares it through that template's
own Tier field. Neither mechanism is a GitHub label: an issue's tier is a property
of its own body, re-derivable by reading the issue.

**The one exception is a machine-generated cache, and it is narrow.** An issue
created by `scripts/speckit-tasks-to-issues.sh` carries a `speckit-context` block:
a bounded extract of the task's declared context, produced by
`scripts/speckit-context.py`. That is a CACHE, not a second authority, and it earns
the exception only by staying all four of these:

- **Bounded.** Only what the task's own `[USn]` tag and the spec's declared
  requirement-to-story mapping select, capped in size. Never the whole spec.
- **Sourced.** It names the reference file and the sections to read there, and
  records the source version it was taken at. A difference between cache and source
  is a changed VERSION to resolve under the existing authority model - newer bytes do
  not by themselves override a constraint or plan already accepted on the issue.
- **Drift-detectable.** It records digests of the mapped sections and of the source
  file, so a reader can be told the bytes changed rather than discovering it later.
- **Honest about its gaps.** An unresolved mapping or a capped extract is stated as
  incomplete context to resolve, never as an absence of constraints.

A human writing an issue still does not copy the spec: this exception exists because
a generated issue has no author to make the judgement, not because copying became
acceptable.

**Existing issues remain usable.** Read an older issue by inferring these
distinctions from what it says, and surface material ambiguity instead of guessing.
There is no migration: do not reformat issues into this shape, and do not reject work
because its issue predates this document.

## Who may revise what, once work is under way

The five distinctions decide this. An implementer discovering something new mid-way
does not need the same permission for every kind of change:

| Distinction | Revising it during implementation |
|-------------|-----------------------------------|
| Proposed approach | Yours. Substitute a better one that reaches the same outcome while respecting the stated constraints and the permissions you already have, and say what you did. Not a deviation, and not a checkpoint. |
| Assumption | Yours to test. Investigate it within the permissions you already have; report what you found if it changes anything. |
| Acceptance | Needs agreement. Narrowing what counts as done is redefining success. |
| Constraint | Needs agreement, on evidence. Binding even with no rationale recorded - a missing reason is something to surface, never grounds to drop it. |
| Outcome | Needs agreement. Changing it is changing the job. |

"Needs agreement" means the existing decision authority, not a new one. Prior
approval or a standing delegation that actually covers the change IS agreement;
knowing an approver exists is not. `/flow:auto` Step 4 is where this is executed,
including the bounded investigation and the record a consequential change earns.

## Accounting for what was delivered

A green suite answers "did the checks pass", never "did we build what was promised".
When work is reported, every MATERIAL acceptance item ends in one of three honest
states:

| Disposition | What it claims | What it needs |
|-------------|----------------|---------------|
| Demonstrated | This behaviour exists now | The specific behavioural test, experiment or reviewed observation - not the suite as a whole |
| Revised | The promise changed | The reason, and the agreement that change required. A revision record is NOT delivery evidence: revised-but-unproven is still unresolved |
| Deferred | Deliberately not done | Stays visibly incomplete and is not counted as delivered |

**Assess evidence against the CURRENT agreed behaviour.** After a revision (see the
revision-authority table above), re-read the existing evidence against what is now
agreed rather than assuming either way: sometimes it still suffices, often it covers
only the superseded promise. The judgement - and which way it went - belongs in the
report. A revision record by itself is never delivery evidence.

**Material, not exhaustive.** This is about promises a reader would care about, not
every line of a plan. A small fix can discharge the whole accounting in a couple of
sentences of ordinary prose - there is no required per-item line, no separate
artifact, no schema and no checkbox gate. What is not allowed is silence: an item
nobody mentions is unresolved, never delivered by default.

**Say where it was demonstrated.** When the project has a lane file
(`.claude/lanes.md`), a Demonstrated item names the lanes it was demonstrated
in. A listed lane nobody names is not tested - never covered by default. The
plan answers every listed lane before the work starts and the closing report
shows the same rows with results; the four answers and the format are in
[the lanes reference](lanes.md). A project with no lane file is asked nothing.

**Say who reads what you changed.** When the change alters an output another
part reads - a response shape, a file format, a status line, an exit code - the
plan names each reader and says whether a test feeds it the writer's REAL
output. A hand-written copy of the other side is not evidence that the pair
works. The answers, and where the rows go, are in
[the readers reference](changed-output-readers.md).

**Say which claims are machine-checked.** "lint and tests pass" is evidence about
checks. Whether the intended behaviour arrived is a judgement, by an agent or a
person, and the report should not let the first stand in for the second.

### A defect says where it came from

A defect report, and the report that closes its fix, each carry an `Origin:`
line: the issue or pull request that delivered the behaviour that broke,
`never worked`, or `not traced` with what was tried. The fix adds a
`Missed because:` line saying why the original work's test did not catch it.
Both answers come from one closed list, written once in
[the closing-report contract](closing-report-contract.md#a-report-that-closes-a-defect-says-where-it-came-from).
This is how a later reader finds the completions that fell short of their test
without re-reading every fix. Blank is not an answer; `not traced` is.

### Closing has to agree with the accounting

An issue closes when its promises were kept. If any material item is revised without
evidence, deferred, or unmet, the issue stays OPEN and the work carries a
non-closing reference instead - and that has to hold everywhere the lifecycle can
close something: the commit messages, the PR title and body, the squash text derived
from them, and any explicit post-merge `gh issue close`. Changing the final PR body
alone can leave closing text behind in an earlier commit on the branch.

Partial delivery is still reviewable and mergeable under existing authority. The
point is not to block it; the point is that merging it must not silently close a
promise the report says was not kept.

**Transfer or withdrawal can resolve the original issue** - but only with recorded
authority that actually covers the change, plus a durable destination for the
remaining work or an explicit agreed withdrawal. Naming an approver, suggesting a
follow-up, or writing the word "deferred" is none of those.

## Worked examples

### A routine bug, Tier 1

> Login redirects in a loop after a session expires; the user cannot get back in
> without clearing cookies. Expired sessions should land on `/login` with the
> original destination preserved. `handle_login()` looks like the place, though the
> redirect may be set further up.

Outcome and acceptance are in the first two sentences. `handle_login()` is a proposed
approach and the hedge marks it; an implementer who finds the bug in the router fixes
it there and says so. Nothing is missing from this issue: it has no constraints and no
assumptions worth recording, and inventing some would add nothing.

### A feature with a prescriptive proposed solution, Tier 2

> Exports of more than a few thousand rows block the UI until they finish. Use a
> background queue so the page stays responsive, and show progress. Must not add a
> new infrastructure service - we run one container and intend to keep it that way.

"Stays responsive while the export runs, with visible progress" is the outcome. "Use a
background queue" is a proposal, and the constraint rules out the queue services that
would otherwise be the obvious answer. An implementer who delivers responsiveness with
an in-process worker and a polled progress endpoint has met the contract; the report
says the queue was not used and why. An implementer who adds a broker has violated a
constraint whose rationale is on the page, and needs evidence and agreement first.

### Architectural work, Tier 3

> Implements the tenant-isolation boundary. Authoritative spec:
> `.specify/specs/tenant-isolation/spec.md`, sections "Trust boundary" and
> "Migration order". This issue covers the query-layer half only; the storage half
> is #124. Acceptance is the spec's US2 criteria.

The issue is a pointer with a scope. The spec stays the source of truth, so amending
it does not leave a stale copy in the tracker.

### A legacy constraint with no recorded rationale

> (filed eighteen months ago) Add pagination to the admin list. Do not use the ORM's
> `.count()` here.

The prohibition has no stated reason and the author is long gone. It is still binding.
Preserve it, implement pagination without `.count()`, and surface the ambiguity: "this
issue forbids `.count()` and does not say why - a windowed count is slower here, so
the reason matters. Was this about the lock it takes on the audit table?" If
investigation shows the rationale cannot apply - the table it protected no longer
exists - that is evidence, and the reclassification is recorded in the plan and the
PR. What is never correct is dropping the line because it looks arbitrary.

## Surfaces that route here

`.specify/memory/constitution.md` (P3, P4, and the workflow phases),
`.claude/commands/spec/help.md`, `.claude/commands/github/issue-create.md`,
`.claude/commands/evaluate/issue.md`, `.claude/skills/spec-driven-dev/SKILL.md`,
`docs/skills/spec-driven-dev.md`, and the issue forms under `.github/ISSUE_TEMPLATE/`.

`tests/test_issue_contract_routing.py` checks that those named routes still resolve
and that no retired command reappears as a live instruction on them. It is a fixed
list that fails loudly when one of those surfaces drifts; it does not discover new
surfaces, and it cannot judge whether a constraint was handled correctly. That
judgment is what the worked examples above are for.
