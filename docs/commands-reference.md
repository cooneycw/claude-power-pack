# Commands Reference - detail beyond the skill listing

Relocated from `CLAUDE.md` by issue #711. Every command's own description is
already resident in each session's skill listing, so the root memory file keeps
only the operative rules and pointers; the incident history and the elaborated
per-command detail live here. Entries are verbatim moves - nothing was reworded
or dropped, so a rule summarised in `CLAUDE.md` also appears here in full.

See also `docs/scripts.md` (the `scripts/` half of the same move).

## Persistent-context detail relocated by issue #724

The root `CLAUDE.md` retains the operative rules and routes here for their
history and boundary detail. Test fixtures must not inherit uncontrolled
absolute paths in values consumed by broad classifiers: checkout names and
pytest temporary roots can contain a matched word, turning the fixture's host
location into an accidental input. Use a fixture-owned relative executable and
assert the intended negative classification before running the exercise.

Read-only commands should name their target through `git -C`, full refs, or an
absolute tool argument. A `cd X && ...` prefix defeats narrow permission rules,
and a cwd-relative branch measurement can return an empty, plausible-looking
answer after the shell cwd drifts. In shared checkouts, ref-scoped evidence is
the contract; agreement among reads sharing the same unverified cwd is not
corroboration.

CPP has no deployable container runtime. Its external second-opinion and browser
servers are client registrations, while remaining AWS Secrets Manager clients
fetch directly. Reproducible builds pin remaining image references by version
tag plus digest; Renovate owns digest rotation. The full retired-runtime and
host-artifact inventory lives in `docs/HOST_MANAGED_ARTIFACTS.md`.

Makefile targets remain the canonical build interface. The deterministic runner
and command adapters own fallback, baseline, deploy, and recovery states; the
root memory file only names the local verification targets.

The CI/CD configuration keeps its detailed machine contracts in `lib/cicd/`.
`ProcessCheck` is an exactly-one probe union: an entry names one of `port`,
`systemd_user_unit`, `systemd_unit`, or `pattern`, so portless workers are
described honestly and multiple probes never depend on silent precedence.
Invalid endpoint, process, and smoke-test entries fail soft with a warning so
one malformed probe cannot disable every other probe or the deployment gate;
structural errors outside those lists still fail closed. `validate_file`
reports unknown nested probe keys even though runtime loading remains
permissive. CPP dogfoods deploy verification through its service-less import
smoke probe, and `tests/test_step9_verify_executes.py` executes the documented
baseline/verify pair so invocation drift is a test failure rather than prose.

## Command documents hold steps; rationale lives in a reference (#1669)

A command document is read in full by every run that invokes it, so its size is
a per-run cost. It holds the steps to execute. The reason a rule exists, and the
incident behind it, goes in a linked reference under `docs/reference/`.

- Every document under `.claude/commands/` has a word budget, one per line in
  `.claude/command-word-budgets.tsv`. `make command-docs-budget-check` (part of
  `make verify`) fails a document over its budget and a document with no
  declared budget. Lower a number when you trim; raising one needs a reason.
- A trimmed document's executable steps are recorded before the trim in a
  fixture named in `scripts/check-claude-md-behavior.py`
  (`COMMAND_STEP_FIXTURES`), and `make claude-md-behavior-check` fails if one
  leaves the document. The reference does not count: a run does not read it.
- `/flow:auto` is the first document trimmed this way. Its history is in
  [flow-auto-rationale.md](reference/flow-auto-rationale.md).

### Rationale moved out of `/flow:eli5` and `/codex:code_review` (#1695)

Both documents were at their word budgets when #1695 added the lane pointer and
the lane question (see [the lanes reference](agents/lanes.md)). The passages
below were moved here verbatim to pay for them. They explain why a step exists;
no step was removed.

From `/flow:eli5`, the closing-report section (issue #965):

> Note the asymmetry this closes, because it is the whole of #965: the bar below
> applies when an agent wants a **yes**, and until #965 nothing applied when it
> hands the work **back** - the moment the context is largest and the reader's
> attention thinnest.

From `/flow:eli5`, the first Notes bullet, moved by #1696 to pay for the lane
file age advisory (the document's opening already says what the command is for):

> This command is the communication and approval checkpoint: intent in the reviewer's language, an honest necessity verdict, and the plan that is about to be executed.

From `/project:init`, moved by #1696 to pay for its lane file sub-step. The
closing summary of Step 4c:

> The net effect: `/init` owns the config-scaffold generation (its native job), and
> CPP owns the governance overlay - no duplicated CLAUDE.md template to maintain.

and the rest of the Step 4b comment on `hooks.json` (issue #1206):

> Claude Code never loads
> .claude/hooks.json, so shipping it only created the impression of a
> protection that was not running.

From `/github:issue-create`, moved by #1697 to pay for the defect-origin
question. It is the worked example that closed the document; Steps 1 to 4 carry
every instruction it illustrates:

> ## Example Interaction
>
> ```
> User: /github:issue-create
>
> Claude: What type of issue would you like to create?
> 1. Best Practice Suggestion
> 2. Documentation Correction
> 3. Feature Request
> 4. Bug Report
>
> User: 1
>
> Claude: Great! Let's create a best practice suggestion.
>
> What's the title of this practice?
>
> User: Use session resets after git commits
>
> Claude: Which category does this practice belong to?
> - Skills & Activation
> - MCP Optimization
> - Session Management
> - Context Efficiency
> - CLAUDE.md Configuration
> - Hooks & Automation
> - Workflow Patterns
> - Plan Mode
> - Code Quality
> - Other
>
> User: Session Management
>
> Claude: Please describe the practice and why it's useful.
>
> User: After completing a feature and committing, reset your Claude Code session...
>
> [Claude creates the issue and returns the URL]
> ```

From `/project:init` Step 4c, moved by #1697 to pay for the bug-form install.
The sentence read:

> Delegate this half to Claude Code's
> native `/init`, which interviews the project and generates a codebase-aware
> CLAUDE.md (and scaffolds skills/hooks) far better than a fixed template. CPP then
> layers its CI/CD governance directives on top so nothing is lost.

Also from `/project:init`, the line that opened Step 4a, moved by #1697 for the
same reason (the heading already says "from lib/cicd"):

> The `lib/cicd` library can detect the framework and generate a Makefile:

Moved by #1697 Part 2, to pay for the reader question and the test-quality
question in `/codex:code_review` and one sentence in `/flow:eli5`.

From `/codex:code_review` Step 3, the network-fence paragraph (issue #1450).
After "posted to an issue as the owner." it read:

> The cause was not confirmed. Three candidates were left: the
> read-only sandbox did not fence the network there, a host configuration let a
> sandbox-denied command be approved to run outside it, or the caller supplied
> `danger-full-access`. So the fix does not rely on any one of them:

From `/codex:code_review` Notes, the middle of the `## Red cases` bullet
(issue #1030):

> it was previously
> supplied only by `/flow:auto`'s call site, which meant a document reading
> this contract alone and following "Return ONLY a findings report" would
> silently get no red cases.

From `/flow:eli5`, the opening of the closing-report section (issue #965). The
first sentence ended ", like its sibling below.", and was followed by:

> It adds no rule to the gate and changes nothing inside the
> markers.

From `/codex:code_review` Step 2, above the `trap` that removes the diff file:

> Four refusal paths below (no common ancestor, no diff vs BASE, an unreadable
> or disallowed sandbox mode, a HOME that cannot be created) used to `exit 3`
> without removing $DIFF_FILE - only the two LATER refusals in the next block
> did (issue #1494). A trap covers every exit from THIS point in this shell,
> including ones added later, rather than four hand-matched `rm -f` calls that
> the next refusal added here would silently miss again.

From `/codex:code_review` Step 2, in the merge-base comment (issue #927):

> Measured: a reviewer handed such a diff returned three confident findings
> against a file the author had never touched, all of them accurate
> descriptions of reverting someone else's merged work.

From `/codex:code_review` Step 2, above the untracked-file enumeration:

> BOTH commands run from the WORKTREE ROOT explicitly, not the caller's cwd
> (codex review, Codex-flagged): `git add -N .` and `git ls-files` are
> relative to cwd, so invoked from a subdirectory they would only mark
> untracked files beneath it - a new file elsewhere in the worktree would
> stay invisible to the diff exactly as before this fix, while the count
> would silently omit it too.

From `/codex:code_review` Step 2, the empty-diff rule (issue #1015):

> This used to
> stop here - exit 0, "nothing to review vs $BASE" - and that early exit produced
> no findings report at all. A caller parsing the transcript therefore read
> `unparseable` and recorded the run as `skipped / reviewer-unavailable`: a skip
> whose reason names an inability that did not happen. The reviewer was available
> and was never asked.

### Text moved out of `/flow:auto` and `/flow:finish` (#1706)

Moved by #1706, to pay for one sentence in each document: when a project's
own gate needs the pushed head, push the branch first, then run the gate.

From `/flow:auto` Step 5 item 2. The helper "owns the runner invocation and
its Makefile fallback", and the fallback targets were listed in full:

> (`make lint`, `make test`, `make typecheck`, `make verify`)

They are now listed in a compact form, `make lint`/`test`/`typecheck`/`verify`.
A first trim removed the list altogether, and
`tests/test_flow_worktree_native.py::test_moat_preserved_in_auto` went red: it
reads the document for the gate targets.

The bare-invocation instruction carried its origin, "Invoke it BARE (#581
discipline):"; the discipline is stated once near the top of the document.
The helper's name carried "(issue #613)". Two guard headings in the same item
carried their history: "**Ignored-additions guard** (issue #430; blocking in a
worktree since #1258)" and "**Worktree-leak guard** (issue #486; blocking since
#576)"; each keeps its issue number and loses the "since" clause.
The fuller original of the whole item is in
[the flow:auto rationale](reference/flow-auto-rationale.md), Step 5.

From `/flow:finish`, the paragraph before the verdict table. After "Each
verdict now has its OWN exit code (issue #1027)" it read:

> - `ok`, `warn` and `skipped` used to share exit 0, so a caller reading only
> `$?` could not tell "passed cleanly" from "passed but proved nothing" from
> "did not run at all".

### Text moved out of `/flow:deploy` (#1759)

Moved by #1759, to pay for the condition that keeps the deterministic runner
for the default target only.

Step 4b opened with a sentence restating its heading:

> **Primary path:** Use the deterministic CI/CD runner for reproducible deploy with security gate:

and its block began with the comment `# Locate CPP source for lib/cicd` above
the loop that does exactly that.
### Text moved out of `/cpp:init` (#1716)

Moved by #1716, to pay for what the wizard now says about deny rules, the
capability question asked as two questions, and step 8b skipped after 5d.

From the Tier 2 installer block, the comment after the host-write seam prints
its status (`echo "Host-write seam: $SEAM_STATUS"`). It recorded why that
status line claims only what its own call measured:

> THE STATUS SAYS WHAT IT MEASURED (counter-model review). An earlier draft
> announced that a deferred bootstrap meant "every host write below will
> report deferred", which this call does not establish: --defer
> ~/.claude/scripts defers the SEAM'S OWN INSTALL and says nothing about
> ~/.claude/settings.json or ~/.bashrc, each of which consults its own
> defer-set entry and reports its own verdict below. Overclaiming from one
> surface to all of them is this issue's defect wearing the fix's clothes.
### Text moved out of `/codex:code_review` (#1714)

Moved by #1714, to pay for measuring the patch before the review run and
blocking one that is over Codex's input limit. (A first version of #1714 also
built a route for reading such a patch from the repository; it was withdrawn
to #1769, and these paragraphs were not put back.)

From Step 2, the comment above the `git add -N` block (issue #1030). Four of
its paragraphs explained why the block is written as it is:

> `git add -N` (--intent-to-add) marks each untracked, non-ignored path in
> the index without staging its CONTENT, which is enough for `git diff <ref>`
> to treat it as a real addition. It is deliberately not undone afterward: the
> markers are inert until something actually stages content over them, and
> this command's own caller (`/flow:auto` Step 5) already runs `git add -A`
> before its commit, which supersedes them harmlessly - a blind `git reset`
> here would risk discarding unrelated work staged earlier in that same run.

> The count doubles as a membership floor, not just transparency: `git add -N .`
> marks EVERY untracked non-ignored path from the worktree root, so a count
> larger than what this change actually added means the review is about to
> see files nobody intended to include - worth surfacing before the review
> runs, not after.

> A FAILED intent-to-add MUST NOT become a review that reports itself
> complete (codex review, Codex-flagged): swallowing the exit status left a
> locked or unwritable index looking identical to success, so new files
> stayed invisible while the count message still claimed they were included.

> ENUMERATED PATHS ONLY, never a bare `git add -N .` (codex review,
> Codex-flagged, re-review): `-N .` walks the whole pathspec, which includes
> tracked files DELETED from the working tree but not yet `git rm`'d - and
> `add -N` stages that deletion into the index, not merely a placeholder for
> it. A deletion nobody asked this review to stage would then ride along into
> whatever the caller commits next. Untracked additions are the only thing
> this step needs to fix (a tracked deletion is already visible in a plain
> `git diff <ref>` with no staging at all), so mark exactly those paths -
> NUL-delimited, to survive a filename containing a space or newline.

From the prose before Step 3:

> For very large diffs (thousands of lines), note it and proceed - Codex can also
> open files itself in the read-only sandbox - but name the most important files in
> the prompt so the review focuses where the risk is.

## Workflow commands - detail beyond the skill listing

  - Optional second arg `PROJECT` targets a repo other than the session cwd (resolved as a path, else `~/Projects/<name>`); such cross-repo runs ride the deterministic git-worktree lane end-to-end instead of `EnterWorktree`, which cannot leave the session repo (#578)
- `/flow:register <role>` - Declare this session's wave role in the host-level registry so an orchestrator addresses it by transport-verified socket, never by `ListAgents` display names (`--list` roster with liveness + lane-overlap warnings, `--release` to leave; #638)
  - Registration also ARMS the delivery lane (#676): the worker backgrounds `flow-wave-mailbox.sh watch --role <R>` on its own outbox before standing by, and the documented delivery preference order is direct `SendMessage` -> mailbox+watch -> user relay as a named LAST resort (it was the first resort on 2026-08-11). A registered worker with no watch is the failure itself - it stands by correctly, forever, while a written assignment sits undelivered
  - Registration also RE-BRIEFS (#699): the orchestrator declares the wave's policy once (`policy set --wave W --authority implement --gate ... --ledger ...`) and every `register` reprints it, so a `/clear`ed or compacted worker recovers the protocol by re-registering instead of waiting to be retyped at. Workers declare their own facts (`--model`, `--permission-mode`, `--files`, `--capacity`); an undeclared policy reads `absent` rather than passing silently, and declared file lanes are checked for overlap like branches
  - Registration also documents what the worker EMITS (#709, the worker half of #701's lexicon): `PUSHBACK <argument>` (a refutation of an assignment's premise; the argument is mandatory, so it cannot be skimmed past as agreement) and the `LEDGER` block (`delivered:`/`in-scope:`/`residual:`, all three required - the shape `policy set --ledger` declares and `FLOW_WAVE_POLICY_LEDGER` re-briefs), plus `flow-wave-lexicon.sh validate --body-file <f>` as the read-only pre-send check. Both tokens were already REFUSED at `send` by the #701 validator (exit 6, box untouched) while the worker-facing file named neither - a guard firing at a reader who was never told the rule; `tests/test_flow_register_worker_tokens.py` runs the documented examples through the real validator and mutation-asserts the refusal, so a page teaching a shape the tool rejects is a red test rather than plausible prose
- `/flow:merge` - Merge PR, clean up worktree
- `/flow:wave <name>` - Orchestrate a dependency-ordered issue wave across N worker sessions (#637): the orchestrator never implements - it assigns disjoint lanes from `flow-wave-plan.py`'s startable set, judges each worker's `/flow:auto` Step-3 gate with tree-verified evidence, re-runs the planner after every scope-touching verdict (approve-with-conditions included), verifies PRs against gate conditions, and enforces the delivered/in-scope/residual completeness ledger; roster/addressing consumed wholesale from `/flow:register` (#638), delivery consumed wholesale from the #676 mailbox lane (the orchestrator arms one `watch --role orchestrator` covering every worker inbox, routes ack/assignment/verdict/re-plan over the lane when `SendMessage` cannot reach a worker, and treats an issue as in-flight on the worker's ACK rather than on its own send - an assignment whose box still shows `UNREAD` is the 2026-08-11 failure reproducing)
  - The completeness ledger carries a SEVERITY gate on filing (#714): every residual is still declared at the gate, but only one naming a consequence someone would notice (user-visible behavior, correctness/security risk, cost or data-loss exposure, work another issue is blocked on) becomes a tracker entry - the rest are recorded in the ledger's `residual:` line and the PR body, and "measure X" / "annotate the files we excluded" / "tighten a coupling we just introduced" are named as not issue-worthy alone. The rule changed the DESTINATION of a low-severity residual, never whether it is declared. The evidence was depth rather than volume: the 2026-08-11 aws-learn wave's error rate rose per generation because a residual reasons about the previous agent's work product, and its worst gen-3 case (aws-learn#838) proposed a `service_healthy` compose dependency that would have deadlocked every cold start - it even requested a deadlock check and shipped anyway, because the policy required a residual to be filed, not validated. Hence the companion rule: a residual proposing a change to a system the filer has not run carries its verification or is worded as a question, and carries its generation. `tests/test_flow_wave_residual_severity.py` pins that BOTH surfaces (`wave.md` orchestrator-side, `register.md` worker-side) carry the gate and that neither has drifted back to the unconditional form - the failure it exists to catch is one surface being updated while the other silently teaches the old rule
  - Per wave close the reporting metric is now residuals RECORDED and the subset FILED (#714) - one number cannot show whether the severity gate is being applied, and equal counts mean it is not

## Visible worktrees on the git lane (#627)

**Visible worktrees on the git lane (issue #627; native `EnterWorktree` #440
superseded for the default):** `/flow:start` and `/flow:auto` create worktrees
OUTSIDE the repo by default - a visible sibling of the repo in its parent dir
(`../<repo>-<branch>`), or under `FLOW_WORKTREE_BASE` when set (#584) - via
`git worktree add` (in `scripts/flow-start-resolve.sh`), entered with `cd`.
Because an out-of-repo worktree cannot ride Claude Code's native `EnterWorktree`
(its base dir is not configurable, and out-of-repo `EnterWorktree(path=...)`
triggers an unsuppressable approval prompt, ADR 0003 constraint 2), the run rides
the git lane end-to-end (`GIT_LANE=1` always) and cleanup uses `git worktree
remove` / `scripts/worktree-remove.sh`; the native `EnterWorktree`/`ExitWorktree`
fresh lane is retired. CPP layers its issue-anchored gate policy on top: the
`issue-<N>-<slug>` branch name (enforced by the helper's `--verify`), the
`/flow:eli5` necessity gate, the quality gates, and merge/cleanup discipline are
unchanged; the guard/merge/remove/friction scripts resolve via git plumbing and
work at any location. `.claude/worktrees/` stays gitignored (legacy/defensive -
nothing is created there anymore). The `/flow:*` commands live under the
permanent source of truth at `.claude/commands/flow/*`. CPP's marketplace copies
were retired in #662 / ADR 0005; the tiered symlink command surface returns in
#663. The legacy global-skill mirror (`~/.claude/skills/flow-*`) and its
`flow-skill-sync.py` generator remain retired (#480). `/flow:repair`
(`scripts/flow-helpers-install.sh`) installs the helper family to
`~/.claude/scripts/`, the stable path the #581 allowlist rules match.
`/flow:doctor` reports missing/stale helpers read-only.

## Worktree path-resolution rule (#486)

**Worktree path-resolution rule (issue #486):** the flow worktree is a visible
sibling *outside* the main repo (`../<repo>-<branch>/`, issue #627). Resolve every
`Write`/`Edit` path from the active worktree root - `git rev-parse
--show-toplevel` - or use a plain relative path from the session cwd; **never
hand-build an absolute worktree path**, which has been observed to land the edit
in the MAIN repo working tree instead of the worktree (flow:auto #442 x2, #471). `/flow:auto`
Steps 4/5 run `scripts/flow-worktree-guard.sh --strict` - **blocking since
#576**: it exits 3 when a path this run edited is ALSO freshly modified in the
main tree, the signature of a leaked edit, so the trap stops the run instead of
being narrated past. Two downgrades keep it from crying wolf: pre-existing main
dirt that does not overlap this run's edits is a quiet info note (#536), and
overlapping dirt whose main-side mtime predates the run's freshness window
(`FLOW_LEAK_FRESH_MIN`, default 30m) warns but does not block (#576) - that case
is someone else's uncommitted work on a shared file, not a leak from this run.
A total leak (idle worktree + fresh main edits) is caught by the same freshness
rule (#573).

## Concurrent flow sessions (#597)

**Concurrent flow sessions (issue #597):** CPP encourages parallel `/flow`
sessions, and nothing used to stop two of them from operating on one repo - or
one worktree. Four failures were captured in a single friction buffer, the worst
of them silent: a sibling session's Step-6 cleanup removed a live session's
worktree by name, destroying uncommitted work. A run now stakes a **claim** on
its checkout (`scripts/flow-worktree-claim.sh`, a real `git worktree lock`)
during the Step-1 verify gate, and three guards read it: Step 1 refuses to start
on an issue another LIVE session holds (`CLAIM=held` -> `CONFIRM_REQUIRED=1`),
`worktree-remove.sh` refuses (exit 4) to delete a worktree claimed by a live
sibling, and Step 4 re-runs the #503 live-driver guard immediately before the
first edit, since the Step-1 check goes stale across the analysis and approval
pause. A claim only covers a checkout where one was staked, so `worktree-remove.sh`
additionally refuses (exit 5, issue #888) to delete a worktree that a live process
is sitting in AND that holds uncommitted work - `--force` does not suppress that
one, because Step 6 always passes `--force`. Both refusals are what
`/flow:cleanup` Step 2 and `/flow:wave` Phase 3 delegate to: the #887 sweep
(`scripts/flow-worktree-sweep.sh`) selects targets and hands each to
`worktree-remove.sh` with neither `--force` nor `--steal`, so a refusal ends that
worktree's turn rather than being retried - overriding either in a loop over every
worktree on a host would be #889's data-loss path reopened at scale. Separately, Step 7b skips `make deploy` when `.claude/deploy.log` already
records a SUCCESSFUL deploy of the current HEAD sha, so a commit a concurrent
session just shipped is not deployed twice. Ownership is pid + session with
host-scoped `kill -0` liveness; an owner that is gone reads as `stale` and is
taken over automatically, so a claim can never permanently wedge a repo, and
`--steal` is the documented break-glass. Repeated stale-base churn (the fourth
captured failure - `origin/main` moving several times mid-run) is NOT addressed
here: it needs serialized merges, not an ownership claim, and the #473
stale-check plus the #462 Step-6 guard remain its only mitigations.

## Standalone skill extractions (#443)

**Standalone skill extractions (issue #443):** skills with standalone value are
extracted to their own public plugin repos so users never have to clone CPP -
they install via `/plugin marketplace add cooneycw/<repo>` or `npx skills add
cooneycw/<repo>`, and improvement issues for an extracted skill are filed in
THAT repo, not here (the learnings->issue bridge, #463, routes there too). CPP
stays a consumer: it vendors the extracted skill's canonical core between
marker comments and layers its /flow wiring outside them; an advisory drift
script warns when the vendored copy falls behind. First extraction: the
`/flow:eli5` necessity gate -> https://github.com/cooneycw/eli5-gate
(core markers `eli5-core:begin`/`end` in `.claude/commands/flow/eli5.md`).
That link is guarded on both sides (issue #591 - before it, the drift script
was invoked by nothing at all): `.claude/eli5-vendor.json` pins the vendored
core's sha256 plus the upstream commit, enforced offline by
`scripts/eli5-vendor.py` (`make eli5-check`, the `eli5-vendor-check` CI step
and `tests/test_eli5_vendor.py`), while `scripts/eli5-core-drift.sh` ->
`eli5-vendor.py --upstream` live-fetches the canonical copy as a fail-open
advisory (`make eli5-drift`, the `eli5-upstream-drift` CI step). Neither
subsumes the other: the manifest cannot see upstream move, the fetch cannot run
offline. Reconcile drift by editing the canonical repo first, then
`make eli5-revendor` (which re-pins the manifest in the same step).

The same vendor-with-markers shape is used INTRA-repo for the three delegated
drivers (issue #1011). `/codex:auto`, `/qwen:auto` and `/gemma:auto` describe one
eight-step lifecycle, and used to describe it three times - which is how #774's
"the Step 2 plan report reads exactly like a checkpoint and was not one" came to
be present in all three at once, and how codex's Steps 6-8 drifted ~60 lines
ahead of the other two without anyone being told. The lifecycle now lives in
`templates/delegated-driver-core.md` and is rendered into each driver between
`delegated-core:begin`/`end` markers, with the genuinely per-model text supplied
by `templates/delegated-driver-values/<driver>.md`; Step 4 (the model
invocation), Environment, the capability contract and Notes stay per-driver and
are never generated. Unlike the eli5 link there is no upstream to fall behind, so
there is one check rather than two: `scripts/delegated-core-vendor.py`
(`make delegated-core-check`, the `delegated-core-check` CI step, and
`tests/test_delegated_core_vendor.py`), with `make delegated-core-write` as the
repair path. Reconcile drift by editing the template or the values file - never
the rendered region, which is the drift the gate exists to catch.

## `/cicd:woodpecker`, `/codex:code_review`, `/documentation:c4`, `/browser:session`

- `/cicd:woodpecker` - Generate a hardened self-hosted Woodpecker pipeline (opt-in secret-scan + image-security + runtime-smoke stages) and scaffold the server/agent from `templates/woodpecker/`; see `docs/skills/woodpecker-ci.md`

- `/codex:code_review [BASE] [CONTEXT]` - Codex reviews the current branch's diff vs base (read-only) and returns structured findings (severity, file:line, suggestion); consumed by `/flow:auto` Step 5 as the pre-PR review stage (#934), usable standalone from any branch (#611); the whole procedure runs as one call to `scripts/codex-review-run.sh`, which prints the markers and a `CODEX_REVIEW: ran|blocked|unavailable` verdict line (#1847)

- `/documentation:c4` - Generate C4 architecture diagrams as GitHub-renderable Mermaid via `scripts/c4-mermaid.py` (all 4 levels, per-container L3, per-component L4; flowchart L1-L3 + classDiagram L4; edge-validity QA gate, density-split hints, `index.md` + manifest)

- `/browser:session <verb> [name]` - Named **concurrent** browser sessions over upstream `@playwright/mcp` via a static "lease-desk" pool (create/resume/save/close/list/cleanup/pool). Recovers the one feature upstream lacks (microsoft/playwright-mcp#1530) with no fork. Opt-in pool registered via `/cpp:init` (Full tier -> browser pool); ledger in `scripts/playwright-desk.py`. See `docs/skills/browser-session-wrapper.md`.

## Deterministic runner: plan definitions and test-count honesty

  - **Plan definitions live in THREE places and `.claude/cicd_tasks.yml` wins** (#617). The runner loads the manifest when one exists and only falls back to `BUILTIN_PLANS` in `lib/cicd/steps.py` when it does not, while `generate_manifest()` in `lib/cicd/manifest.py` decides what a NEW project's manifest contains. Changing a plan means changing all three - a fix applied only to `BUILTIN_PLANS` is a no-op for CPP itself and for every manifest-carrying project. A step defined under the manifest's `steps:` but referenced by no plan is dead config, which is exactly how typecheck sat unused for months. Dogfood a plan change before trusting it: `FLOW_GATE_CPP_DIR=<worktree> ~/.claude/scripts/flow-finish-gate.sh` runs the gate with the WORKTREE's runner + manifest instead of the installed checkout's, and the step count in its output is the proof
  - **A test step's exit code is not evidence that tests ran** (#621). pytest exits 0 with every test skipped, so the `finish` gate reported an unqualified SUCCESS for a suite that executed none of the tests gating the change (agentic-poker flow:auto #65: `312 passed, 66 skipped`, where the 66 were the acceptance tests). The runner now parses the summary line (`lib/cicd/outcomes.py`, pytest/jest/vitest/unittest) and carries the counts: the step logs `test: SUCCESS (312 passed, 66 skipped)`, `RunResult.tests` + the persisted `StepRecord.tests` hold them, and a step that exited 0 having executed NOTHING logs `SUCCESS - NO TESTS RAN`, records a `warnings` entry, and turns the closing line into `completed WITH WARNINGS`. `scripts/flow-finish-gate.sh` reports `FLOW_FINISH_GATE: warn` (still exit 0) for such a run rather than flattening it back to `ok`. Exit codes are unchanged everywhere - this surfaces the false green, it does not fail on it; a suite that skips nothing behaves exactly as before. The parse is gated on the step id/command naming a test runner, so `make lint` is never mistaken for a suite

## Installation: the canonical tiered install

The tiered `/cpp:init` install is CANONICAL (#663, on the marketplace retirement #662 / ADR 0005): Tier 1 symlinks the command surface (user scope via `scripts/cpp-commands-link.sh`, per-family `~/.claude/commands/<family>` links; optionally project scope `.claude/commands`), so the executed command text follows `git pull` atomically - `/cpp:update` is the ONE update verb, with no package cache to reconcile (the retired `/plugin` lane's cache refreshed only on a version-stamp change CPP's release style never produced; `/plugin update` no-opped on it and `/plugin install` refused when installed - the 2026-08-11 incident). Hosts still carrying the retired cached families should uninstall each with `/plugin uninstall <family>@cpp`; Claude Code's native `/plugin` remains available for third-party content. `/cpp:init` / `/cpp:update` also install and refresh the non-command infra (external MCP server pointer, `@playwright/mcp` registration, secrets/AWS-SM access, spec-kit CLI, the PermissionRequest census hook, and the `/flow:*` allowlist merge). See `README.md` and `docs/HOST_MANAGED_ARTIFACTS.md`.

- `/cpp:init` - The canonical installer (Tiers: Minimal, Standard, Full, CI/CD, Codex): Tier 1 installs the symlink command surface (#663 - user scope via `scripts/cpp-commands-link.sh`, optionally project scope). It registers the external second-opinion server at user scope (#1256), `@playwright/mcp`, `tavily-mcp`, the census hook + flow allowlist, optionally spec-kit, and - at the Codex tier - the generated Codex skills plus common-memory harness. Init only ever INSTALLS; retired-surface teardown belongs to `/cpp:update`
- `/cpp:status` - Check installation state
- `/cpp:update` - Pull latest, sync deps, migrate legacy systemd units if present, tear down orphaned Docker MCP infra via the curated `.claude/deprecated-mcps.yaml` (Step 6c/7, user-confirmed; CPP ships no container runtime since #469), then offer to merge new flow allowlist rules from `templates/claude-settings-permissions.json` into `~/.claude/settings.json` (Step 7.5, user-confirmed) and to register the observe-only PermissionRequest census hook there (Step 7.6, user-confirmed); also refreshes the optional spec-kit CLI (`specify`) if installed (Step 4.6); and offers an out-of-repo commands-mirror drift check/refresh via `scripts/commands-mirror-sync.sh` when a mirror exists (Step 7.8, #582); then refreshes the generated host surfaces (Step 7.9, #575) - installs the Codex skills, wires the common-memory harness, and detects retired surfaces still present via `scripts/retired-surface-prune.py`, offering a per-surface, user-confirmed, reversible teardown

## Self-improvement commands

- `/self-improvement:retro` - Post-run friction retro (the grill-me cycle): always-on capture (`scripts/friction-log.sh` -> `.claude/friction.jsonl`, woven into `/flow:auto` + `/flow:merge`) then classify -> dedup -> propose -> confirm -> codify durable fixes; local ledger `.claude/learnings.md`, portable knowledge delegates to `/self-improvement:memory` (#433)

- `/self-improvement:memory` - Populate the shared common-memory ledger with portable friction-knowledge (bucket-2-plus); consult-not-push, fail-open

## Bare command entries removed from `CLAUDE.md` (#711)

Each line below duplicated the command's own description, which every session
already receives in its skill listing - that duplication is why they left the
root memory file. They are recorded here verbatim so the few slivers that were
NOT in the frontmatter (argument signatures such as `/secrets:rotate KEY`, and
qualifiers such as `/qa:test` being single-session) are not lost.

### Workflow

- `/flow:start` - Create worktree for an issue
- `/flow:eli5 <issue>` - Plain-language intent + necessity/staleness verdict + plan approval gate (runs after analyze, before implement)
- `/flow:check` - Run lint + test + typecheck + security scan (no commit); lint/test/typecheck leave a durable execution record (#1366, `docs/agents/execution-evidence.md`)
- `/flow:finish` - Quality gates, commit, push, create PR
- `/flow:deploy [target]` - Run make deploy + health/smoke checks
- `/flow:auto` - Full issue lifecycle in one shot (ELI5 plan/necessity approval gate between analyze and implement; the pause has no bypass - see issue #775)
- `/flow:sync` - Push WIP to remote for cross-machine pickup
- `/flow:cleanup` - Prune stale worktrees and branches
- `/flow:status` - Show active worktrees
- `/flow:doctor` - Diagnose workflow environment
### Project

- `/project:init <name>` - Full project scaffolding (zero to GitHub repo)
- `/project:next` - Prioritized next-step report (compact default ~2-4K tokens; `--full` deep analysis, `--brief` single pick)
- `/lane:create` - Draft `.claude/lanes.md` from a survey checklist; the owner reads the draft, with each row's evidence, before anything is written (#1696)
- `/lane:update` - Re-check the lane file against the repository and recent fixes, write only what the owner accepts, and record the review date (#1696)
- `/project:lite` - Quick project reference (~500-800 tokens)
- `/monthly:create` - Scan the repository and write this month's monitoring list as a `Monthly review: YYYY-MM` issue (#1703). `/project:next` reports when a month has none; that report is the only trigger, and `/project:init` creates a new project's first one
- `/monthly:review` - Work the open monthly review item by item, recording what was done or why an item is carried
### Spec-Driven Development

- `/spec:help` - Overview of the spec-kit authoring path
### GitHub Issues

- `/github:issue-list` - List and search issues
- `/github:issue-create` - Create new issue
- `/github:issue-view` - View issue details
- `/github:issue-update` - Update existing issue
- `/github:issue-close` - Close issue with optional comment
### CI/CD

- `/cicd:init` - Detect framework, generate Makefile and cicd.yml
- `/cicd:check` - Validate Makefile against CPP standards
- `/cicd:health` - Run health checks (endpoints + processes)
- `/cicd:smoke` - Run smoke tests from cicd.yml
- `/cicd:verify` - Verify a deployment against a pre-deploy baseline (proceed/review/rollback)
- `/cicd:pipeline` - Generate CI/CD workflows: GitHub Actions, or self-hosted Woodpecker via `pipeline.provider` (consults cicd_tasks.yml manifest if present)
- `/cicd:container` - Generate Dockerfile and docker-compose.yml
- `/cicd:infra-init` - Scaffold IaC directory (foundation/platform/app tiers)
- `/cicd:infra-discover` - Generate cloud resource discovery script for IaC import
- `/cicd:infra-pipeline` - Generate per-tier CI/CD pipelines with approval gates
### Codex Orchestration

- `/codex:auto <ISSUE>` - Full issue lifecycle delegated to Codex CLI (8 steps: worktree, approve, implement, review, quality gates, PR)
- `/codex:exec <PROMPT>` - One-shot Codex execution in current directory with JSONL monitoring
- `/codex:ask <QUESTION>` - Delegate a read-only question to Codex and relay its answer (read-only by default; network opt-in on explicit request)
- `/codex:status` - Check Codex CLI installation, config, and readiness
- `/codex:help` - Codex commands overview
- Pre-implementation gate (issue #774): all three delegated drivers - `/codex:auto`, `/qwen:auto`, `/gemma:auto` - STOP at `Step 3/8: Approve` after reporting the plan and wait for approval before invoking the model CLI. Before #774 each printed a plan that read exactly like a checkpoint and then delegated in the same turn; because their Review step inspects a diff, that boundary is the only point at which anything can be caught before code exists. Found on a six-worker kyle orchestration wave where three workers described the boundary as a halt it did not have. `--yes` (alias `--auto-approve`) was the only bypass, and it was deliberately flag-only: no `eli5: auto-approve`-style trailer was honored, since a marker in an issue body or commit message is written by the filer rather than the invoker (the #775 hazard, never propagated here). Issue #784 then removed the flag too - see below. `tests/test_delegated_driver_gates.py` pins the gate, the ordering, the absence of any bypass, and the absence of a trailer bypass in all three drivers.
- Driver capability contract (issue #783): the gates above answer *should this work be done, and is this the right plan?*; nothing answered *can this driver do this work at all?*. Each of the four drivers now declares its capability on two axes - `scope` (general | implementation-only) and `web` (yes | no) - in `scripts/flow-driver-capability.sh`, stated as a "Capability contract" section in its own skill file, and checked as a Step 2/8 pre-flight before any prompt is built. The three delegated drivers are `implementation-only` (their execution fence makes the deliverable a source diff, so a RESEARCH ticket comes back diff-shaped because that is all the model can produce) and web-less (`codex --sandbox workspace-write` blocks network; `gemma-implementer` DENIES `webfetch`/`websearch` by name; the Qwen lane configures no retrieval tool), so a live-source ticket comes back confidently answered from training data. Both were observed on the `kyle-completion` wave (2026-09-05) on two different drivers in one evening, and both were caught only because the worker read its own fence and refused - discipline, not mechanism, the same gap #774 closed for halting. `/flow:wave` routes on it: `flow-wave-registry.sh register --driver <d>` records what a role is running and `list` renders `driver=gemma:auto[impl-only,no-web]`, so the orchestrator sees the mismatch when it ASSIGNS rather than when the worker refuses. Needs are DECLARED, never inferred from issue prose (#683's cry-wolf rule), and an unknown driver reports `unknown` and exits 0 rather than blocking a wave. Distinct from the #758 PRECONDITION split (`auto` needs a filed issue and a checkout, `exec` does not) - that is about whether the driver can start, this about what it can produce. `tests/test_driver_capability.py` derives the expected matrix from the driver documents, so a fence that disappears or a sandbox flag that changes turns the suite red rather than leaving the data quietly lying.
- No-bypass ELI5 gate (issue #775): `/flow:auto` Step 3 cannot be skipped at all. The `eli5: auto-approve` trailer channel is removed - it was read from the issue body or the HEAD commit message, neither of which the invoker writes, so a single merged commit carrying it disarmed the gate for every run branched from that tip. `--yes` / `--auto-approve` went with it: a flag typed at invocation approves a plan that does not exist yet. Both are still recognized, and refused out loud. `auto-granted` is gone from the Step 3 report vocabulary, since a producible field means a reachable bypass. The fix landed in the vendored `eli5-core` (canonical: cooneycw/eli5-gate) so it propagates rather than staying a CPP-local override, and `tests/test_eli5_gate_not_bypassable.py` pins it across every flow surface. Issue #784 then applied the same standard to the delegated drivers' Step 3/8 gate, so all four gates in the repo now hold to it.
- Failure detection across all six delegated surfaces (issue #798): every lane decided whether a run had failed by testing `$?` against zero, and in all six command documents that test could not observe the CLI's exit status - so a dead endpoint, a timeout, or an API error read as a completed task and `/*:auto` marched into review, quality gates, `/flow:finish` and `/flow:merge` on an empty diff. Three independent causes. `... | tee "$OUT"` makes `$?` the status of **tee** (`pipefail` set nowhere - grepped, zero hits across all three lanes), so the documented `exit 124 = timeout` branch was literally unreachable. In the three `auto` files the invocation and the check sat in SEPARATE fenced blocks with prose between them - separate shells, so `$?` reflected whatever ran last in the new shell rather than the run. And the Qwen CLI reports success on a failed run outright: verified 2026-09-07 against an unreachable endpoint (`@qwen-code/qwen-code` 0.15.10), `EXIT=0`, `subtype: "success"`, `is_error: false`, `num_turns: 1`, the only evidence of failure being `[API Error: ...]` inside the terminal `result` string - which is why no exit-code fix alone was sufficient and `scripts/delegated-run-check.sh` judges the PAYLOAD as well. All six documents now redirect rather than pipe and capture the status in the same block; the three `auto` lanes pass `--expect-tools` (a delegated implementation that used no tools wrote no code) and fail closed on an empty diff at Step 4 and again at Step 7, counted with `git status --porcelain` so a model that only ADDED files is not killed as having changed nothing. `/codex:auto`'s quality-gate fix loop carried the same `| tee` shape and is fixed too - a silently failed retry used to burn both attempts and then report the original gate failure as the diagnosis. Found while diagnosing why `/qwen:*` had been pointed at an offline MacBook; the endpoint was wrong long enough to matter and nothing surfaced it. `tests/test_delegated_lane_failure_detection.py` pins the six documents against every shape that broke - these are prompt documents, so the test is the mechanism rather than the discipline it replaces

### Claude Code second opinions (read-only, for non-Claude harnesses)

- `/claude:ask <QUESTION>` - ask the Claude Code CLI a read-only question from Codex, Antigravity (AGY), pi, or Qwen Code; the answer is relayed verbatim with verified model and CLI provenance (network off unless `--network` is requested).
- `/claude:code_review` - Claude reviews the branch's committed diff read-only and returns `## Findings` in the `/codex:code_review` schema, persisting a UUID review session consumable by `counter-model-receipt.py write --reviewer-session-id`.

Both run through `scripts/claude-run.py` (#2061): an allowlisted child environment,
pre-flight `claude auth status --json` login check (no account or raw stderr echo),
a read-only committed snapshot outside the checkout and git metadata, restricted
tool policy, and strict stream verification. See the [runner reference](scripts/claude-run.md).

### Antigravity Orchestration (`/agy:*`)

- `/agy:ask <QUESTION>` - ask an Antigravity CLI (`agy`) version in the measured version set in `lib/agy_run.py` (see `agy-run.py status`) a read-only question; the answer is attributed to "Antigravity (model unattested)".
- `/agy:code_review [BASE]` - agy reviews the branch's committed diff read-only and returns `## Findings`; advisory only.
- `/agy:exec <PROMPT>` - one-shot Antigravity execution in the current directory (greenfield non-git supported) via `agy-run.py exec` with bounded stdin transport, process-group cleanup, and optional redacted JSONL stream monitoring.
- `/agy:auto <ISSUE>` - full issue lifecycle driven by Antigravity (worktree, plan record, non-skippable Step 3 approval gate, `flow-driver-capability.sh show agy`, `#1886` native-transcript receipt, quality gates, and PR).
- `/agy:status` - check `agy` install, measured version set in `lib/agy_run.py` (reported by `agy-run.py status`), login state (refused by name without raw stderr/account echo), and `#1886` `AgyAdapter` availability via `agy-run.py status --json`.
- `/agy:help` - Antigravity command family overview and capability contract.

`ask`, `code_review`, `exec`, and `status` run through `scripts/agy-run.py`
(#2023, #2064), installed by `scripts/flow-helpers-install.sh` with paired
`lib/agy_run.py`: an allowlisted child environment (`AGY_CLI_DISABLE_AUTO_UPDATE=true`),
strict measured-version gate (`AGY_MEASURED_VERSIONS` in `lib/agy_run.py`; see
`agy-run.py status`), fast not-signed-in refusal (#2060), and 5-layer
read-only isolation on `ask`/`code_review`. Headless `agy -p` streams carry no
served-model identity (`provenance: unattested`), while native AGY brain
transcripts are supported by `#1886`'s `AgyAdapter` in `counter-model-receipt.py`.
Disclosures (agy's own conversation store, `search_web` egress, no OS read
sandbox) and live measurements are in the [runner reference](scripts/agy-run.md).

### Copilot gateway children

- `/copilot:ask` asks a read-only Claude child through the session's own gateway.
- `/copilot:code_review` reviews a committed read-only snapshot and writes a counter-model receipt using authenticated, sealed gateway-log upstream identity.
- `/copilot:exec <PROMPT>` runs a one-shot Claude child in the current directory through the env-scrubbed gateway with stdin prompt transport, JSONL stream monitoring, and web tools denied.
- `/copilot:auto <ISSUE>` runs the full delegated issue lifecycle (worktree, `#783`/`#877` capability preflight, non-bypassable Step 3 gate, `#735` execution fence, `copilot-run.py exec`, review, quality gates, PR) with `copilot:auto` declared in `scripts/flow-driver-capability.sh`.
- `/copilot:status` checks gateway reachability, strict `/v1/status` schema, remaining request quota, managed-policy hooks, and Claude CLI readiness without echoing credentials or raw response bodies.
- `/copilot:help` prints the Copilot command family overview, precondition split, and capability contract.

All execution verbs use the env-scrubbed `copilot-run.py`, stdin prompts, and
gateway-enforced session request caps. Missing proof refuses a receipt or run.
See the [runner contract](scripts/copilot-run.md) and command documents for
invocation, scope limits, and producer qualification status.

### Local Qwen Orchestration (Tier 6, optional)

- `/qwen:auto <ISSUE>` - Full issue lifecycle (8 steps, gated at Step 3/8) delegated to a locally hosted Qwen model (Ollama-served, driven through the Qwen Code CLI harness in headless stream-json mode; no cloud API key or per-token cost)
- `/qwen:exec <PROMPT>` - One-shot local Qwen execution in current directory via `scripts/qwen-run.py exec` (allowlisted env scrubbing, dynamic `/api/tags` check, bounded stdin prompt transport, process-group timeout cleanup, bounded `0600` artifacts, and JSONL monitoring)
- `/qwen:ask <QUESTION>` - Read-only, offline (`no-web`) second opinion via `scripts/qwen-run.py ask` with optional `--file` context
- `/qwen:code_review` - Read-only branch diff review via `scripts/qwen-run.py code-review` producing `/codex:code_review`'s exact `## Findings` schema
- `/qwen:status` - Check Ollama server, dynamic `/api/tags` model availability, network exposure, serveability, and Qwen Code CLI readiness (with `scripts/qwen-run.py status [--json]`)
- `/qwen:help` - Qwen commands overview, serving-stack recipe, thinking-token guidance, and remote-access setup
- Design notes: same supervisor/implementer split and issue #735 safety machinery as `/codex:auto` (execution fence, sandbox, overrun verification); local-model calibration demands tighter prompts and stricter Claude review, with escalation to `/codex:auto` when the fix loop exhausts. One machine serves the model (Ollama bound to `0.0.0.0:11434`); consumer machines reach it by setting `QWEN_OLLAMA_URL`, which every `/qwen:*` command uses for both status checks and execution (`--openai-base-url $QWEN_OLLAMA_URL/v1`). The original Codex CLI harness (`codex exec --oss`, `QWEN_CODEX_PROFILE`) was retired in issue #745: Codex deleted the chat-completions wire API at v0.95 (a leftover `wire_api = "chat"` provider block hard-errors every Codex run), its `/v1/responses` path hangs on Qwen 3 thinking output (ollama/ollama#18187), and upstream closed remote-Ollama support as not-planned.

### Local Gemma Orchestration (Tier 7, optional)

- `/gemma:auto <ISSUE>` - Full issue lifecycle (8 steps, gated at Step 3/8) delegated to a locally hosted Gemma 4 model (Ollama-served on a GPU box, driven through the OpenCode harness in headless `--format json` mode; no cloud API key or per-token cost)
- `/gemma:exec <PROMPT>` - One-shot local Gemma execution in the current directory with JSONL monitoring (explicit `--dir`, `--auto` approval, wall-time budget)
- `/gemma:status` - Check the Ollama server, model presence and GPU residency, OpenCode harness, provider resolution, the `gemma-implementer` agent profile, and a real tool-calling smoke test
- `/gemma:help` - Gemma commands overview, serving-stack recipe, the native-API rationale, the mechanical-fence design, and remote-access setup
- Design notes (issue #752): the second local lane, added because a second local model is both a faster implementer and a genuinely different second opinion. On the reference hardware (RTX 3090 Ti serving `gemma4:31b-it-qat`) decode runs 25-39 tok/s against the Qwen lane's 10-12, and prefill ~1,390 tok/s against ~86.
- **Native `/api/chat` only.** The provider pins the `ai-sdk-ollama` package, never `@ai-sdk/openai-compatible`. Ollama's `/v1` shim drops streaming `tool_calls` deltas and silently discards tool calls once the system prompt passes ~1,600 tokens (ollama/ollama#14958); OpenCode's agentic system prompt measures ~6,900 tokens, so every `/v1` run would fail as plausible prose with no edits rather than as an error. A short curl probe passes on both paths and proves nothing, so `/gemma:status` Step 4 guards the choice with a real `opencode run` that inherits the full system prompt.
- **Mechanical fence by permission profile, not sandbox.** OpenCode ships no `--sandbox` flag; the `gemma-implementer` agent's `permission` block denies ref-modifying git, all `gh`, deploy/docker/kubectl/terraform, webfetch/websearch, and `external_directory` writes. This is structurally better than the Qwen lane's container: issue #749 forced `/qwen:auto` to disable its Docker sandbox for remote endpoints (a container network namespace cannot reach Tailscale), which is the normal serving case, whereas a config-level rule has no network dependency. The textual execution fence and post-execution overrun verification still run - a rule can block a command, but only prose can tell a model not to follow instructions it reads inside a repo file.
- Configuration ships as `templates/opencode-gemma.json` (provider + agent) and installs to `~/.config/opencode/opencode.json` via `/cpp:init` Tier 7. `baseURL` is the literal `{env:GEMMA_OLLAMA_URL}`, resolved by OpenCode at invocation time, so one config file serves both the serving machine and every consumer machine.
- Operational note: the reference server (proxVMgemma23) shares its GPU claim with other VMs on the host and only one may hold the card, so NOT READY can be a scheduling fact rather than a broken install. Every probe carries `--max-time` so an unavailable box fails fast instead of hanging.
### Security

- `/security:scan` - Full scan: native + external tools
- `/security:quick` - Fast scan: native only (zero deps)
- `/security:deep` - Deep scan: includes git history
- `/security:explain <ID>` - Explain a finding type
### Secrets

- `/secrets:get`, `/secrets:set`, `/secrets:delete`, `/secrets:list` - CRUD operations
- `/secrets:run -- CMD` - Run command with secrets injected as env vars
- `/secrets:validate` - Test credential configuration
- `/secrets:rotate KEY` - Rotate a secret
### Documentation

- `/documentation:pptx [topic]` - Guided PowerPoint creation with diagrams (QA gating; screenshots via the upstream `@playwright/mcp` server)
### Evaluation

- `/evaluate:issue` - 4-phase multi-model evaluation (divergence, reasoning, validation, spec output)
### Second Opinion

- `/second-opinion:start [file] [model] [depth]` - Quick code review via external LLMs
- `/second-opinion:models` - Interactive model/depth selection
### QA

- `/qa:test` - Automated web testing via the upstream `@playwright/mcp` server (single session)
### Browser Sessions

- `/browser:help` - Browser session commands overview
### CLAUDE.md Management

- `/claude-md:lint` - Lint CLAUDE.md for missing CI/CD, Docker, and troubleshooting directives
### Other

- `/cpp:dockers` - Docker container status, health, project linkages
- `/self-improvement:deployment` - Retrospective analysis after failed deploys
- `/cpp:happy-check` - Check happy-cli version (optional)


## Prose preservation (#1999)

These source-indexed excerpts preserve rationale removed from the live files
at `ca8f2d78697518f84675987c375f4e16e7ebac8a`. They describe the decisions and
measurements at the time of each original comment, not current acceptance
results. Read the live source and control manifests for current contracts.
Repeated paragraphs already present in this reference are indexed rather
than copied again. Source line ranges refer to that pre-trim revision.

<a id="prose-1999-148"></a>

### .woodpecker.yml:1042-1050

Historical excerpt (not a current procedure):

````text
The gate derives its own file list and prints the denominator it
examined. This image has no git, so it falls back to a pruned find and
says `source=find` - which is also the blind spot worth naming: a CI
clone has no untracked files, so untracked scripts are visible ONLY to
`make shellcheck` locally. Neither surface sees the whole universe.

NOTHING DEPENDS ON THIS STEP since #1086 - the staging moved to
`shellcheck-stage` above - so its 30s is off the critical path. It is
still a HARD gate: a finding here reddens the pipeline on its own line.
````

<a id="prose-1999-149"></a>

### .woodpecker.yml:1000-1029

Historical excerpt (not a current procedure):

````text
STAGING ONLY, SPLIT OUT OF THE GATE (issue #1086). `validate` depends on the
shellcheck side of the pipeline for exactly one thing - the PINNED binary in
`.ci-bin` - and the copy takes about a second. The gate that produced it in
the same step takes THIRTY, measured directly rather than inferred from the
step time:

$ time sh scripts/shellcheck-gate.sh
shellcheck-gate: ok - 103 file(s) scanned at severity=error, 0 findings.
real  0m30.381s

So `pytest` - 84% of this pipeline's wall clock - sat behind a lint whose
OUTPUT it never reads. `jq-stage` above already had the right shape; this is
the same split applied to the tool that predates it. The gate itself keeps
running, unchanged, in the fan-out below where nothing waits on it.

PINNING IS THE WHOLE POINT OF STAGING, not a detail of it: apt in that image
supplies shellcheck 0.9.0 while this pins 0.10.0, and running the gate under
two different linters would make `controls/shellcheck-gate`'s verdict depend
on which container reached it.

WHAT HAPPENS IF THIS STEP SILENTLY STOPS STAGING: the consumers do NOT go
quietly green. `scripts/shellcheck-gate.sh` reports UNKNOWN and exits 2 when
the binary is absent - never 0 - and `check-negative-controls.py` refuses to
SKIP a control it cannot run, so `negative-controls` reddens rather than
reporting a shorter battery. Unchanged by #1117: that issue renamed the
verdict here from UNSIGNALLED to UNAVAILABLE, which is a different DIAGNOSIS
and not a softer one - the step above passes bare `--strict`, which fails on
it exactly as before. `tests/test_shellcheck_stage.py` holds that
refusal as a committed case, because "the tool was there on every run so far"
is not evidence about what happens when it is not.
````

<a id="prose-1999-150"></a>

### .woodpecker.yml:973-993

Historical excerpt (not a current procedure):

````text
THE SECOND HALF OF THE SAME QUESTION (issue #970). `negative-controls` above
asks "does this control discriminate". It cannot ask "does this BATTERY cover
the gate", and no reading can: an instrument is a stack of protections, one
end-to-end case travels only its own path, and every other protection can be
deleted with the battery still green. On 2026-09-15 a second model disabled
four protections of a freshly-merged tool one at a time and all nine of its
committed controls kept passing, exit 0 every time.

So this step breaks each DECLARED protection in turn and requires a control to
fail. Its own step for the same reason the one above has one, and AFTER it in
the dependency order deliberately: every mutation is scored against a battery
that must be green first, so a register already red would make every mutation
read CAUGHT for free. Running the two in parallel would let that happen
without anything saying so.

It needs the same PINNED tools - it drives the same batteries - and uv here is
not decoration: `{python}` in a manifest's declared battery resolves to the
interpreter running the probe, and the sandbox it builds holds TRACKED FILES
ONLY, so a battery that resolves its runner by walking parents for a .venv
finds none. Under a bare interpreter such a battery reports every case UNKNOWN
and the step would redden on an environment fact.
````

<a id="prose-1999-151"></a>

### .woodpecker.yml:898-937

Historical excerpt (not a current procedure):

````text
`.ci-bin` carries the PINNED shellcheck staged by shellcheck-stage
and the PINNED jq staged by jq-stage.
The harness refuses to SKIP a control it cannot run - so a registered
control's tool must be present HERE, not merely somewhere in the
pipeline. Since #1117 it reports that refusal as UNAVAILABLE rather than
UNSIGNALLED or BLIND, which is a better DIAGNOSIS and deliberately not a
softer verdict: BARE `--strict` still fails on it.

DO NOT ADD `--allow-unavailable` HERE. That flag exists for `make verify`
on a developer box, which may legitimately lack gitleaks, shellcheck or
jq. This step stages all three on purpose, so an absent one means a
staging step stopped delivering - and the note under `shellcheck-stage`
below, plus tests/test_shellcheck_stage.py, both rest on this step
REDDENING in exactly that case rather than reporting a shorter battery.

ARE THE ANCHORS WHAT THEIR MANIFESTS SAY THEY ARE? (issue #1732)
On a PULL REQUEST the battery also runs `--verify-provenance`, which
byte-compares every HISTORICAL anchor with the commit it claims to come
from. Until #1732 nothing passed that flag anywhere.

PULL REQUESTS ONLY: a push to main is a tree a pull-request pipeline
already verified, so main pushes do not run it and do not pay for the
history it needs.

IT NEEDS HISTORY. The clone is `--depth=1`, where a historical anchor's
commit does not exist. `counter-model-enrolment` deepens the same shared
workspace on pull requests and may be doing so at this moment, so the
loop re-reads the clone's state on every attempt: whichever step gets
there first deepens it, and the other finds it already done.

IT CANNOT PASS BLIND, in either of two ways. In a shallow clone the
harness answers UNCOMPARED for a historical anchor, not `unverified`,
and `--strict` fails on it - so a run that lost its history reds, where
before #1732 it would have printed `unverified` for every control and
stayed green. And an event this step cannot name is a failure, not a
quiet run without the flag.

IN THE SAME STEP, NOT A SECOND ONE: scripts/control-ci-deps-check.py
derives the environment the controls must satisfy from the ONE step that
runs this harness, and a second would also run the whole battery twice.
````

<a id="prose-1999-152"></a>

### .woodpecker.yml:816-872

Historical excerpt (not a current procedure):

````text
Negative controls (issue #924). Every registered gate must still DISCRIMINATE -
report BAD on a known-bad input and GOOD on a known-good one - and each control
must be demonstrated against an anchor that MISSES the known-bad input, which is
what proves the control would notice the gate regressing. A control carrying no
anchor is UNPROVEN and fails here: forgetting to prove a control can fail
produces a red rather than a silence, which is the whole point.

A non-zero exit is NOT by itself a detection (issue #946). A gate that crashes
exits non-zero too, so this step reads the gate's OUTPUT as well: the manifest's
`detect_signal` must appear, or the verdict is UNSIGNALLED and the step reddens.
Before that, this step was green for a gate that fell over and reported nothing.

Its own step, not folded into `validate`, so a gate that stops discriminating
fails on its own line - the same reason #556 and #591 each got one. Stdlib-only
and GIT-FREE: the anchor is vendored precisely because git is absent from this
image (the #451/#489/#577 trap), so provenance reports `unverified` here and is
byte-verified against git history on a dev box and in the pre-push hook.
DO NOT ADD `depends_on: [validate]` HERE (issue #1163). It looks like the
cheap way to give this step a virtualenv, and it would make the battery
SILENT exactly when it matters: Woodpecker SKIPS a step whose dependency
failed, so a red `validate` would suppress every control's verdict rather
than reporting it. The battery exists to catch blind instruments; making it
downstream of the step most likely to fail means nobody hears from it on a
red tree. It would also make one step's verdict depend on another step's
side effect, which is the ambient-state coupling this repository keeps
recording against itself.

Syncing here instead (`uv sync --extra dev --frozen`, measured 0.887s cold)
was the other candidate, and it adds a NETWORK dependency to a step that has
none - where a registry outage and a blind instrument look alike in the log.

Neither was needed: #1163 removed the need instead, by deferring the
re-exports in `lib/cicd/__init__.py` and the module-scope imports in
`lib/cicd/cli.py` that reached pydantic. A control can now exercise a gate
whose path runs `python3 -m lib.cicd` with no venv, no network and no
pydantic - verified as a whole control under this exact image digest with
--network none and a read-only workspace.
COUNTER-MODEL ENROLMENT AT THE MERGE BOUNDARY (issue #1452). The finish gate
asks "is a counter-model review recorded for this branch?" only when someone
runs it, and 7 of the 40 merged PRs before #1452 never did - they merged with
no receipt and nothing noticed. This step asks on every pull request, through
the SAME evaluation (`flow-finish-gate.sh --enrolment-only`), not a copy.

PR EVENTS ONLY. On a main push the PR's branch commits are gone (CPP squash-
merges), so ancestry answers no for every receipt; the gate documents why a
main-side copy of this check would red every merged PR.

THE HISTORY FETCH IS LOAD-BEARING. The clone is `--depth=1`, where "no receipt
reachable from HEAD" may be truncation rather than absence; the gate answers
`undecidable` there, and in this mode undecidable exits 5, never 0. So the step
deepens the clone first (the repository is public; no credential is needed).
A fetch that fails reds the step with its own message: retry it, it is not a
finding about the change.

`--branch` IS LOAD-BEARING TOO. The checkout is a detached SHA, so without it
ancestry alone decides and a receipt recorded for ANOTHER branch would satisfy
this PR - the anchor of controls/counter-model-enrolment-ci is exactly that.
````

<a id="prose-1999-153"></a>

### .woodpecker.yml:797-809

Historical excerpt (not a current procedure):

````text
Shared permission-risk taxonomy gate (issue #576). CPP classifies command
risk in TWO places that must agree on what is dangerous: the canonical
scripts/classify-tool-risk.py (used by /security:permissions) and the
inline copy vendored into scripts/hook-permission-census.sh (kept
self-contained so the census hook stays fail-open). If DESTRUCTIVE_TOKENS
or CODE_EXEC drift apart, a command one classifier calls dangerous can be
proposed as an allow rule by the other - the taxonomy is safety-critical,
so this is a HARD gate (--strict, exit 1), not an advisory.

The guard shipped with #495 documenting --strict "(for CI)" and was then
wired into nothing at all - no step, no target, no test - the same
dormant-capability shape #591 fixed for the eli5 vendor link. Stdlib-only
and git-free, so it runs directly under the slim image (the #451/#489 trap).
````

<a id="prose-1999-154"></a>

### .woodpecker.yml:767-783

Historical excerpt (not a current procedure):

````text
Vendored eli5-gate core gates (issue #591). The canonical home of the
/flow:eli5 necessity gate is cooneycw/eli5-gate; CPP vendors its core
between the eli5-core markers. The drift script for that link existed and
worked but was invoked by NOTHING - no step, no target, no test - so a stale
core was invisible. Two steps, because they catch different failures:

eli5-vendor-check   HARD gate, offline. Verifies the checked-in core still
matches the hash pinned in .claude/eli5-vendor.json,
i.e. nobody edited the vendored copy instead of the
canonical repo. Stdlib-only and network-free, so it
runs directly under the slim image (no curl, no git -
the #451/#489 trap).
eli5-upstream-drift ADVISORY, network. The manifest pins what WAS vendored
and therefore cannot notice that upstream MOVED; only
a live fetch can. `failure: ignore` plus the script's
own fail-open behavior means neither drift nor an
offline runner can redden the pipeline - it reports.
````

<a id="prose-1999-155"></a>

### .woodpecker.yml:741-759

Historical excerpt (not a current procedure):

````text
Undeclared-import gate (issue #1041). `dependency-audit` above asks OSV about
what uv.lock PINS; a package imported directly and declared nowhere is never
queried, so it cannot appear in any advisory row however vulnerable it is.
That blind spot was stated in docs/security/dependency-advisory-dispositions.md
and had three live instances, unseen since the initial commit.

NO `uv sync`, unlike its neighbour: this gate is stdlib-only (`ast` +
`tomllib`) and reads COMMITTED METADATA ONLY - pyproject.toml and the tree. It
deliberately never consults importlib.metadata, because that reads what is
INSTALLED and the verdict would then depend on which container reached it,
which is the ambient-scan failure #1044 closed one gate over.

The selftest runs FIRST and is not decoration: a scan that cannot see prints
the same clean line as a clean tree, so the real code path is pointed at a
committed tree holding a planted `import requests` it must report before any
clean verdict is issued here.

HARD, with no `failure: ignore`: a finding or a stale ledger line exits 1, and
UNKNOWN exits 2. Unknown is not a pass.
````

<a id="prose-1999-156"></a>

### .woodpecker.yml:701-732

Historical excerpt (not a current procedure):

````text
Python static security analysis (issue #962). CPP ran no SAST at all, over
113 tracked files under lib/ and scripts/ - while lib/security/ is this
repository's own secret scanner and lib/creds/ handles credential
retrieval. A repository shipping security tooling that runs no static
analysis over that tooling is the gap this step closes.

ITS OWN STEP, not folded into `validate`, for the reason #556, #591 and
#961 each got one: a security finding lands on its own line rather than
inside a lint failure.

`uv sync --frozen` because bandit is PINNED IN THE DEV EXTRA rather than
fetched with `uvx`. A linter's ruleset moves between releases, and the
shellcheck steps below already record what that costs - "running the gate
under two different linters would make the control's verdict depend on
which container reached it". The lock buys the same parity for a Python
tool, which cannot be pinned by image digest the way a static binary can.

`--selftest` RUNS FIRST, AND THAT ORDER IS THE POINT. A broken scan's zeros
look exactly like real ones, so before any clean verdict is issued the same
live path is pointed at a committed fixture holding a B307 `eval` it must
report and a clean fixture it must not. Its ability to ADJUDICATE on
replayed input is proven separately by controls/bandit-audit, which the
`validate` pytest run and the negative-controls step both drive - and which
replays captures precisely because THIS binary is absent from the bare
`python3` those steps run.

HARD, with no `failure: ignore`: an unaccounted MEDIUM+ finding exits 1, a
stale allowlist line exits 1, an inline `# nosec` or any `--skip` reaching
the tool exits 1, and UNKNOWN - bandit unavailable, a file it could not
parse, a zero-file population, an unreadable ledger - exits 2. Unknown is
not a pass (the shellcheck gate's rule for a missing binary), and "no
finding" and "could not look" never print the same sentence.
````

<a id="prose-1999-157"></a>

### .woodpecker.yml:666-693

Historical excerpt (not a current procedure):

````text
Dependency vulnerability audit (issue #961). CPP ran none: both sets of
advisories it carried were found by a person looking - #922 on the root lock,
#943 on mcp-evaluate - and the only variable was whether anyone was looking
that week. Both are now resolved (#922 by upgrading, #943 by retiring the
subproject), which is why this step's ledger is empty; the step remains
because "nothing to report today" and "nobody is looking" are the two states
it exists to keep apart.

Its own step, not folded into `validate`, for the reason #556 and #591 each
got one: an advisory lands on its own line rather than inside a lint
failure. Unlike the three steps above it this one is NOT stdlib-only and NOT
offline - it needs `uv` (present in this image) and the OSV advisory feed -
which is exactly why `make verify` does not carry it and why its negative
control replays committed captures instead of auditing live.

`--selftest` RUNS FIRST, AND THAT ORDER IS THE POINT. A broken scan's zeros
look exactly like real ones, so before any clean verdict is issued the same
live path is pointed at a 2019 PyYAML pin it must report and a clean pin it
must not. Its ability to DISCRIMINATE on replayed input is proven separately
by controls/dependency-audit, which the `validate` pytest run and the
negative-controls step both drive.

HARD, with no `failure: ignore`: a finding exits 1, a suppression that
suppresses nothing exits 1, and UNKNOWN - pip-audit unreachable, `uv`
missing, the feed down, or a zero-file population - exits 2. Unknown is not
a pass (the shellcheck gate's rule for a missing binary), and "no advisories
found" and "could not reach the feed" never print the same sentence, which
is what issue #961 asks to be decided explicitly.
````

<a id="prose-1999-158"></a>

### .woodpecker.yml:642-659

Historical excerpt (not a current procedure):

````text
Would a registered control RUN in the image `negative-controls` uses? (#1036)

ITS OWN STEP, AND DELIBERATELY NOT FOLDED INTO `negative-controls`. This gate
exists because one control's unmet dependency takes the whole battery down -
the harness refuses to skip a control it cannot run, so the register becomes
the thing that cannot report. A tripwire for that failure has to be able to
answer WHILE the battery is red, which it cannot do from inside it.

It also runs in `make verify`, which is where it earns its keep: the battery
itself is excluded from `verify` for an environment reason, so this is the
only local instrument that asks the question at all. Here it is the half
nobody can skip.

It reads `.woodpecker.yml` and the manifests and RUNS NOTHING, so it needs no
staged binary and cannot itself become the dependency failure it reports -
which would be this issue's own defect, one level further in. Stdlib-only,
offline and git-free. Its ability to FAIL is proven separately by
controls/control-ci-deps, which the `negative-controls` step drives.
````

<a id="prose-1999-159"></a>

### .woodpecker.yml:630-635

Historical excerpt (not a current procedure):

````text
Does the project-next engine still match its ownership pins? (#1146)

In `make verify` since before this change and in CI since #1146, which
found it among ten gates a merge relied on without ever running. Shown RED
under this digest with one engine file tampered with, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-160"></a>

### .woodpecker.yml:613-617

Historical excerpt (not a current procedure):

````text
Does every relative markdown link in the GENERATED codex/skills/ mirrors
resolve from the mirror's own location? (#1494.) The check above excludes
codex/skills/ by design - its links are checked here instead, against the
mirror tree rather than the source tree, since a link relative-correct at
its source location can still be dead once copied to a different depth.
````

<a id="prose-1999-161"></a>

### .woodpecker.yml:602-605

Historical excerpt (not a current procedure):

````text
Does any tracked file name a host account in a home path? (#1689.) The
repository is public and its tools record where they ran. The check
matches the path's shape, not the running account, so this step sees what
the producing host sees. Needs git for its population: `git-stage`.
````

<a id="prose-1999-162"></a>

### .woodpecker.yml:582-594

Historical excerpt (not a current procedure):

````text
Does every repository-local pointer in CLAUDE.md resolve? (#1146)

In `make verify` since before this change and in CI since #1146, which
found it among ten gates a merge relied on without ever running. Shown RED
under this digest with a link to a file that does not exist, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
Does every relative markdown link in tracked docs resolve? (#1413, in CI
since #1460.) `make verify` ran it from #1413 on, but CI excluded it as
needs-git, so a PR adding a dead link merged green. `git-stage` puts a
pinned git in `.ci-bin`. Running on a CLEAN checkout also means a link to a
gitignored file - present on a developer's disk, absent on GitHub - is
caught here, which no local run can see. Shown RED on its own PR's branch
with a deliberately dead link, not merely shown to run (#1460).
````

<a id="prose-1999-163"></a>

### .woodpecker.yml:570-575

Historical excerpt (not a current procedure):

````text
Is CLAUDE.md still inside its 2,000-word ceiling? (#1146)

In `make verify` since before this change and in CI since #1146, which
found it among ten gates a merge relied on without ever running. Shown RED
under this digest with 3,000 words of padding appended, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-164"></a>

### .woodpecker.yml:549-563

Historical excerpt (not a current procedure):

````text
Do the host-surface declarations match what the helpers actually write? (#1150)

`host-surface-check` catches a script with NO declaration; it cannot catch one that
UNDERSTATES, and prints that bound in its own verdict. This runs each in-$HOME helper
twice against a sandboxed $HOME and diffs what APPEARED against what was DECLARED.

DEMONSTRATED TO FAIL under this digest with `--root controls/host-surface-observe/cases/
bad-understated` - a fixture that writes a directory it did not declare - exiting 1 and
printing UNDERSTATED, not merely shown to run: a step that cannot fail in the image is
green by absence (#1036). The clean run was measured under the same digest with
`--network none` and a read-only workspace.

It needs no git, no network and no third-party package - it executes only the repo's own
in-$HOME helpers, with the six that reach outside $HOME (sudo, systemctl, docker, apt,
npm -g) never run and permanently certified=authored.
````

<a id="prose-1999-165"></a>

### .woodpecker.yml:537-542

Historical excerpt (not a current procedure):

````text
Does every fixture that constructs an ABSENCE assert that precondition? (#1146)

In `make verify` since before this change and in CI since #1146, which
found it among ten gates a merge relied on without ever running. Shown RED
under this digest with a fixture emptying PATH without asserting the binary is gone, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-166"></a>

### .woodpecker.yml:525-530

Historical excerpt (not a current procedure):

````text
Does every test that shells out to a real binary carry its skip guard? (#1146)

In `make verify` since before this change and in CI since #1146, which
found it among ten gates a merge relied on without ever running. Shown RED
under this digest with a test file shelling out with no `shutil.which` guard, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-167"></a>

### .woodpecker.yml:505-518

Historical excerpt (not a current procedure):

````text
Does the pipeline run what `make verify` runs? (#1146)

THE GATE THAT AUDITS THIS QUESTION IS A MEMBER OF ITS OWN POPULATION, so its
absence here would be the class it audits. It reads the `verify:` rule, the
step names in this file, and the `ci:` clause each gate declares beside
itself, and reds when a prerequisite is undispositioned, when a declaration
does not parse, or when `ci: runs <step>` names a step this file has not
got - a claim is checked against both sides, not counted.

Stdlib-only, offline and git-free - argparse, importlib.util, re, sys,
pathlib, opening two repo-relative files - so it gives the same verdict here
as on a dev box. Shown RED under this digest against a tree with a
prerequisite whose `ci:` clause was stripped, not merely shown to run: a
step that cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-168"></a>

### .woodpecker.yml:485-498

Historical excerpt (not a current procedure):

````text
Does every install-path helper still declare its host surfaces? (#1139)

THIS STEP IS A GAP I MADE. #1139 registered host-surface-check in four
places - the `verify:` chain, ADR 0008's census, docs/scripts.md, a
committed control - and not here. #1132 then added its sibling WITH a CI
step and a commit message citing #1146's lesson, and did not come back for
this one. Applied forward, not backward, which is the weaker half.

Until now its verdict was consumed by `make verify` on a developer's box
and by nothing that decides a merge - which is the whole of #1146.

Stdlib-only, offline and git-free, and shown RED under this digest against
a tree with an undeclared helper, not merely shown to run: a step that
cannot fail in the image is green by absence (#1036).
````

<a id="prose-1999-169"></a>

### .woodpecker.yml:468-478

Historical excerpt (not a current procedure):

````text
Is every host write in /cpp:init and /cpp:update still through the seam? (#1132)

IN CI ON ARRIVAL, not filed for later: #1146 recorded ten `make verify`
gates with no CI invocation, and #1144 merged green over one of them. A
gate a developer runs and the pipeline does not is a gate that fails after
the merge rather than at PR time.

Stdlib-only, offline and git-free - argparse, re, sys, pathlib - reading
two files in the checkout, so it gives the same verdict here as on a dev
box. Shown red under this digest on the pre-fix tree, not merely shown to
run: a step that cannot FAIL in the image is green by absence (#1036).
````

<a id="prose-1999-170"></a>

### .woodpecker.yml:461-461

Historical excerpt (not a current procedure):

````text
#1596: use the real argparse factory without dispatching commands.
````

<a id="prose-1999-171"></a>

### .woodpecker.yml:452-454

Historical excerpt (not a current procedure):

````text
#1587: resolve checkout-supplied installation promises; stdlib-only,
offline and git-free. Committed controls exercise missing, unknown and
empty populations against a deliberately blind substitute.
````

<a id="prose-1999-172"></a>

### .woodpecker.yml:442-445

Historical excerpt (not a current procedure):

````text
Every command document stays inside its declared word budget (#1669). Reads
.claude/commands and the budget table only - no git, no network. Shown RED
locally on the untrimmed flow/auto.md (20924 words against 10183) before the
trim landed, and its committed red case is controls/command-docs-budget.
````

<a id="prose-1999-173"></a>

### .woodpecker.yml:434-435

Historical excerpt (not a current procedure):

````text
The Codex agent-context file stays inside its word budget (#1071). Reads
AGENTS.md only - no git, no network - so it runs in this image unchanged.
````

<a id="prose-1999-174"></a>

### .woodpecker.yml:417-425

Historical excerpt (not a current procedure):

````text
The QA regression export, demonstrated end to end (issue #1291). This is the
load-bearing run: `validate` has no node and no browsers, so there the Python
tests can check what the export WRITES but never whether the written test
fails on the bug. The image is Playwright's own, pinned by digest to the SAME
version as the fixture's lockfile (1.63.0 / Chromium 1243) - a mismatch would
make every arm fail for an environmental reason, which the demo reports as
`error`, never as a pass. `npm ci` and apt need the network, like
dependency-audit. The second command is the negative control: with the bug
removed the demo must report the buggy arm red, or this step fails BLIND.
````

<a id="prose-1999-175"></a>

### .woodpecker.yml:412-412

Historical excerpt (not a current procedure):

````text
Reads the BUILT codex/skills/ tree (#1670); see skill-coverage-map-check.
````

<a id="prose-1999-176"></a>

### .woodpecker.yml:404-409

Historical excerpt (not a current procedure):

````text
Reads the flow-check evaluation-enrollment decision record (#1371, ADR 0011).
ADVISORY by ADR 0011's own decision - every state it prints says advisory or
names why the record cannot be read, and none is behavioural assurance.
--advisory maps only a PRINTED verdict to 0, so a crash still fails. Reads
JSON and the codex/skills tree only - no git, no network - so it runs in
this image.
````

<a id="prose-1999-177"></a>

### .woodpecker.yml:398-399

Historical excerpt (not a current procedure):

````text
Reads the BUILT codex/skills/ tree (#1670): without the generate step it
would hash an empty tree and print a different, equally green, advisory.
````

<a id="prose-1999-178"></a>

### .woodpecker.yml:385-395

Historical excerpt (not a current procedure):

````text
Maps changed CPP skills to their vendored evaluation coverage (#1370).
Reads the current checkout plus a committed snapshot under
docs/measurements/skill-coverage/ only - no git, no network, and no skillc
invocation (that happens only in the separate, never-CI, operator-run
skill-coverage-snapshot.py), so it runs in this image.

ADVISORY for the same reason as behavioral-eval-check above: the real first
snapshot already reports genuine staleness against current main (#1380's
description change), and this gate exists to SURFACE that finding, not to
block unrelated work on it. `--advisory` maps a printed verdict to 0; a
crash still fails.
````

<a id="prose-1999-179"></a>

### .woodpecker.yml:352-378

Historical excerpt (not a current procedure):

````text
Does this repository render a behavioural-eval verdict correctly? (#1084 half A)

IT RUNS HERE BECAUSE THE ACCEPTANCE IS ABOUT A PATH, not about a checker
existing. #1084 asks that "a change to CLAUDE.md or to a skill causes it to
run", and CI does NOT run `make verify` - it runs the named steps in this
file. A gate added only to the verify list would run on a developer's box and
nowhere else, which is the defect the verify-coverage-check comment below
records: a checker that "ran ONLY inside `make verify` and appeared nowhere"
here, so main was red while CI was green.

The pipeline runs on every pull request and on every push to main (#1308), and
carries no path filters at all, so this fires on every change including one to
CLAUDE.md or a skill. That is the whole of link four and it needed no arranging.

ADVISORY here as in `make verify`: nothing produces its input yet, so it
reports `absent` and must not fail the pipeline for that. The condition that
makes it blocking is pre-committed in the Makefile beside its directive.
The behavioural-eval CONSUMER reports on a verified-result artifact (#1084
half A). ADVISORY on purpose - `--advisory` - because nothing produces its input
yet, so a blocking step would red every build for the honest reason that the
producer is half B, in skillc, waiting on skillc #8/#9/#10. `--advisory` maps
only a PRINTED verdict to 0; `|| true` also passed a crashed gate, and a Python
traceback exits 1 - the gate's own `failure` code - so no shell-side filter on
the exit status could tell the two apart. The condition that ends the advisory
posture is pre-committed at the Makefile target and pinned by
tests/test_behavioral_eval.py, not left to a later judgement (ADR 0009).
Reads a directory of JSON only - no git, no network - so it runs in this image.
````

<a id="prose-1999-180"></a>

### .woodpecker.yml:327-345

Historical excerpt (not a current procedure):

````text
Do CLAUDE.md's recorded obligations still appear in CLAUDE.md? (#1145)

THIS STEP EXISTS BECAUSE ITS ABSENCE LET A RED GATE MERGE. #1144 removed the
sentence an obligation required and left the obligation in place, so
`make verify` failed on main from the moment it landed - and CI was green,
because this checker ran ONLY inside `make verify` and appeared nowhere
here. A gate a developer runs and the pipeline does not is a gate that
fails after the merge, in front of whoever pulls next, rather than at PR
time in front of its author.

A needle will go stale again; that is not the defect being fixed. What
changes is WHEN it goes stale visibly.

Stdlib-only, offline and git-free - argparse, importlib.util, json, re,
sys, dataclasses, pathlib, and it opens only repo-relative paths - so it
runs directly under the slim image and gives the same verdict as a dev box.
Demonstrated rather than assumed, under this exact digest: exit 0 on the
fixed tree, exit 1 on the pre-fix fixture. A step that could not fail in
the image would be green by absence, which is #1036.
````

<a id="prose-1999-181"></a>

### .woodpecker.yml:302-320

Historical excerpt (not a current procedure):

````text
Every checker accounted for, and `make verify` saying what it skipped
(issue #1028). Its own line because the diagnosis is unlike any gate above
it: not "a check failed" but "a check exists that no gate consumes, and
nothing says so". Four were in that state at once when this landed, and a
reader who found any of them in the tree reasonably inferred the surface it
covers was being watched.

IT RUNS HERE AS WELL AS IN `make verify` ON PURPOSE, and the two answer
different questions. Locally it also prints the closing "what this run did
NOT examine" report, which is the half a developer reads. Here it is the
half nobody can skip: the accounting is a property of the committed tree,
so a branch that adds a checker and wires it nowhere reddens whether or not
its author ran `make verify`.

Stdlib-only, offline and git-free, so it runs directly under the slim image
and gives the same verdict as a dev box. Same command `make
verify-coverage-check` wraps. Its ability to FAIL is proven separately by
controls/verify-coverage, which the `negative-controls` step and the
`validate` pytest run both drive.
````

<a id="prose-1999-182"></a>

### .woodpecker.yml:281-295

Historical excerpt (not a current procedure):

````text
The Codex-consolidation ledger's completeness (issue #1068). Its own line
because the diagnosis is unlike any gate above it: not "a check failed" but
"an obligation of the retiring repository is accounted for nowhere". The
children that read the ledger do not re-derive it, so an omission here is
not caught later - it is caught never, and the capability is simply gone at
archive time.

Compares against a COMMITTED snapshot rather than querying GitHub, so it is
stdlib-only, offline and git-free and runs directly under the slim image.
That also means it is deliberately blind to issues opened after the
baseline; `--refresh` on a networked host is what moves the baseline, and a
refresh that adds a number is expected to turn this red. Same command
`make consolidation-ledger-check` wraps. Its ability to FAIL is proven
separately by controls/ledger-completeness, which the `negative-controls`
step and the `validate` pytest run both drive.
````

<a id="prose-1999-183"></a>

### .woodpecker.yml:265-274

Historical excerpt (not a current procedure):

````text
The instrument census's MEMBERSHIP (controls/census.md), derived from scripts/ (issue #1060). Its own
line for the reason every gate above got one: "an instrument was added and
nobody enumerated it" is a different diagnosis from a lint failure, and this
one is upstream of every coverage number the repository quotes - the
denominator `negative-controls` prints is this table's row count.

Stdlib-only, offline and git-free, so it runs directly under the slim image.
Same command `make instrument-census-check` wraps. Its ability to FAIL is
proven separately by controls/instrument-census, which the `negative-controls`
step and the `validate` pytest run both drive.
````

<a id="prose-1999-184"></a>

### .woodpecker.yml:249-258

Historical excerpt (not a current procedure):

````text
docs/scripts.md population gate (issue #1013). The inventory of `scripts/`
was hand-maintained and derived from nothing, so a script could be added and
its entry never written - 17 of 68 were in that state - while six test
modules quoted sentences out of the file as if it were complete. This step
fails loudly on its own line when the population stops matching the tree,
in either direction: a script with no entry, or an entry for a script that
no longer exists. Stdlib-only and git-free, like the two steps above, so it
runs directly under the slim image. Same command `make scripts-inventory-check`
wraps. Its ability to FAIL is proven separately by controls/scripts-inventory,
which the `validate` pytest run drives.
````

<a id="prose-1999-185"></a>

### .woodpecker.yml:242-242

Historical excerpt (not a current procedure):

````text
Static cross-driver parity; generated flow-auto is the only packaged mirror.
````

<a id="prose-1999-186"></a>

### .woodpecker.yml:234-235

Historical excerpt (not a current procedure):

````text
Flags a command document passes a helper must exist in it (#1835).
Stdlib-only and git-free. Same command `make doc-helper-flags-check` wraps.
````

<a id="prose-1999-187"></a>

### .woodpecker.yml:221-227

Historical excerpt (not a current procedure):

````text
Vendored delegated-driver core (issue #1011). `/codex:auto`, `/qwen:auto` and
`/gemma:auto` render one shared lifecycle from
templates/delegated-driver-core.md; this step fails loudly on its own line
when a rendered region stops matching, rather than leaving the drift to be
noticed the next time someone fixes the same bug three times (#774).
Stdlib-only and git-free, like codex-skills-check above, so it runs directly
under the slim image. Same command `make delegated-core-check` wraps.
````

<a id="prose-1999-188"></a>

### .woodpecker.yml:208-214

Historical excerpt (not a current procedure):

````text
Does the BUILT tree match what the generator produces (issue #556)? Since
#1670 nothing is committed to drift, so on the tree the step above just
built this proves the generator is complete (no UNPACKAGED source) and
deterministic - NOT that any mirror a host has installed is current. The
refusal of a mirror that differs from its source is at `--install`
(controls/codex-skill-install-fidelity); installed copies are
install-drift.sh's question. Same command `make codex-skills-check` wraps.
````

<a id="prose-1999-189"></a>

### .woodpecker.yml:191-201

Historical excerpt (not a current procedure):

````text
BUILD THE CODEX SKILL MIRRORS (issue #1670, ADR 0013). `codex/skills/` is
ignored build output, so a fresh checkout holds only its README. Every step
that READS the tree depends on this one, and it is one step rather than a
`--write` in each reader because steps run concurrently in one workspace:
several writers would be rewriting files the others are reading.

NOT named `*-stage`: that suffix is the convention `flow-ci-status.sh` reads
as "a stager that fetches a tool", where exit 75 means a fetch failure
(#1411). This step fetches nothing; a failure here is the generator's.

The generator is stdlib-only and git-free, so it runs under the slim image.
````

<a id="prose-1999-190"></a>

### .woodpecker.yml:187-188

Historical excerpt (not a current procedure):

````text
The required runner-replay sibling now proves every committed node PASS
in its own private serial checkout; counts alone never establish this.
````

<a id="prose-1999-191"></a>

### .woodpecker.yml:172-185

Historical excerpt (not a current procedure):

````text
`.ci-bin` carries the pinned shellcheck staged by shellcheck-stage
and the pinned jq staged by jq-stage.
test_the_real_control_discriminates_and_its_anchor_is_blind drives the
WHOLE control register, so this image needs every registered control's
tool - not just the ones whose own step happens to run here (#960).
`--durations=25` (issue #1411): a CI timeout used to answer "slow or
hung?" by reproducing quietly, hours later, on a different host - #1311
found genuinely slow ~33s tests sitting next to ones that ran 0.2-2s
quiet and 10-120s in CI (a 50-60x stall under load). With this flag the
slowest 25 tests' actual times are in the very log that failed, so the
call can be made from it alone. pytest prints this summary at the END,
so it relies on the run finishing: pyproject's per-test `timeout = 120`
(pytest-timeout) fails a hung test with its stack and lets the run
complete. A run killed by the STEP timeout first prints no durations.
````

<a id="prose-1999-192"></a>

### .woodpecker.yml:158-166

Historical excerpt (not a current procedure):

````text
THE CAP IS DECLARED, NEVER `auto` (issues #640, #1086). `-n auto` means one
worker per core, and `nproc` is 24 on the agent host while flow sessions run
full suites beside the pipeline; multiplied by the invocations actually in
flight, the first symptom is intermittent reds that read as regressions.
8 is where the 5.34x was measured, and `WOODPECKER_MAX_WORKFLOWS=2` bounds
the agent to two pipelines, so this step can claim at most 16 of 24 cores.
`scripts/pytest-workers.sh` resolves it through the SAME precedence
`lib/cicd/steps.py` implements and prints the number it chose, so the cap is
in this step's log rather than inferred from the yaml by a reader.
````

<a id="prose-1999-193"></a>

### .woodpecker.yml:154-156

Historical excerpt (not a current procedure):

````text
codex-skills-generate: some forty test files read codex/skills/. The
suite's conftest builds the tree itself, but it must not be the FIRST
writer while sibling steps read the same workspace (#1670).
````

<a id="prose-1999-194"></a>

### .woodpecker.yml:145-145

Historical excerpt (not a current procedure):

````text
#1973: exact named serial replay, with private mutable state, alongside validate.
````

<a id="prose-1999-195"></a>

### .woodpecker.yml:136-138

Historical excerpt (not a current procedure):

````text
#1958: required physical shape qualification. Measured ~476s, one core;
private environments/clones let this overlap validate without shared uv sync.
Actual PR timing must confirm it finishes before validate without >120s drift.
````

<a id="prose-1999-196"></a>

### .woodpecker.yml:107-129

Historical excerpt (not a current procedure):

````text
`git`, CONTENT-PINNED, staged into `.ci-bin` for the steps below (issue #1171).
WHY GIT IS HERE. `flow-finish-gate.sh` derives counter-model enrolment - whether a
review is recorded for this branch at a commit reachable from HEAD - and that needs
`rev-parse` and `merge-base --is-ancestor`. This image has no git, measured.
`check-control-ci-deps.py` reports SEVEN registered controls as needing it:
`counter-model-enrolment` and the six `flow-finish-gate*` registrations, which all
invoke that one script. The harness REFUSES to skip a control it cannot run, so
without this the battery is a red, not a silence - the same sentence the secret-scan
step makes about gitleaks.

ONLY ONE OF THE SEVEN NEEDS IT AT RUNTIME, and that is recorded so nobody deletes
this after measuring the other six. With jq and make staged and no git:
counter-model-enrolment UNSIGNALLED; flow-finish-gate, -resume and -derivation all
PASS - their cases carry no receipts directory, so the gate takes the not-enrolled
path where its one git call is already `|| true`. The six are staged for anyway
because `check-control-ci-deps` derives REQUIRED from what a script can REACH, not
from what a control's cases execute; a static reader cannot know which path is taken.

NO ENVIRONMENT IS EXPORTED INTO ANY STEP. An extracted git needs LD_LIBRARY_PATH and
GIT_EXEC_PATH; setting those here would apply them to every process in the step, so
all 42 controls would run under an altered loader environment to satisfy one.
`.ci-bin/git` is a WRAPPER that sets both on its own exec line, so `.ci-bin` on PATH
remains the entire interface, exactly as it is for jq and make.
````

<a id="prose-1999-197"></a>

### .woodpecker.yml:84-100

Historical excerpt (not a current procedure):

````text
`jq`, CONTENT-PINNED, staged into `.ci-bin` for the steps below (issue #1017).
`controls/flow-driver-retirement-check` is the first registered control whose
gate needs jq, and this image has none - so the gate reported `unknown` on
every case, the register reported BLIND, and CI went red. It did exactly what
it should: the harness REFUSES to skip a control it cannot run.

The pytest module was the worse half. Its `skipif(which("jq") is None)` made
all 26 of its tests SKIP here while `validate` stayed green - load-bearing on
a dev box, inert in the one environment a reviewer can re-derive.

Pinned by SHA256 rather than by tag, for the reason the shellcheck step
states about itself: running a gate under two different tool versions makes
the control's verdict depend on which container reached it. Not hypothetical
here - `scripts/flow-wave-registry.sh` carries a "#699 jq-1.6 update trap"
comment about an expression that DELETES the key it was told to update on one
version and not the other. Python does the fetch because this image is
guaranteed to have python3 and is not guaranteed to have curl or wget.
````

<a id="prose-1999-198"></a>

### .woodpecker.yml:70-78

Historical excerpt (not a current procedure):

````text
`make`, CONTENT-PINNED, staged into `.ci-bin` for the steps below (#1165).
Subsumption asks MAKE which prerequisites an aggregate actually runs, because
a textual reader cannot evaluate `ifeq` and so names prerequisites make will
never run - which let a broken lint pass as a `subsumed` gate. This image has
no make, measured, so without this step the derivation answers "cannot ask",
`controls/flow-finish-gate-derivation` measures make's ABSENCE instead of its
subject, and TestSubsumedGates SKIPS in validate - the issue's own red case
untested where a reviewer can re-derive it. Same shape and same reason as
jq-stage below (#1017).
````

<a id="prose-1999-199"></a>

### .woodpecker.yml:59-67

Historical excerpt (not a current procedure):

````text
Stage the PINNED binary for the negative-controls step, exactly as the
shellcheck step does (#935). `scripts/secret-scan-check.sh` is a
registered control, and the harness REFUSES to skip a control it cannot
run - it reports UNSIGNALLED and fails - so gitleaks must be present in
`validate`, not merely somewhere in the pipeline.

Note this step scans WITHOUT `--no-git` (git history) while
`make secret-scan` and the control pass it (working tree). Two
populations; the control covers the second and says so.
````

<a id="prose-1999-200"></a>

### .woodpecker.yml:55-57

Historical excerpt (not a current procedure):

````text
Findings print as rule/file/line only (#1288): `--verbose` prints each
matched value, and `--redact` cannot mask a secret inside ANOTHER rule's
match. .gitleaks-findings.tmpl says why.
````

<a id="prose-1999-201"></a>

### .woodpecker.yml:34-41

Historical excerpt (not a current procedure):

````text
TRIGGER (issue #1308). Pull requests always; pushes ONLY to main. The entries
are OR'ed. It was `event: [push, pull_request]` with no branch filter, so every
push to a PR branch ran the whole pipeline TWICE on one commit - measured as
pairs 2800+2801 .. 2806+2807, 25 CPP pipelines in 3h on a Woodpecker shared by
two groups. Only `ci/woodpecker/pr/woodpecker` is a required status context, so
the branch-push twin gated nothing. The main push stays: it is the post-merge
verification. tests/test_ci_trigger.py fails if either half drifts.
CPP runs only on the dedicated kyleci hosts (issue #1977).
````

<a id="prose-1999-202"></a>

### .woodpecker.yml:1-32

Historical excerpt (not a current procedure):

````text
Claude Power Pack - Woodpecker CI Pipeline
Runs quality gates.

Pipeline:
PR/push -> secret-scan -> codex-skills-generate -> validate (lint+test+typecheck) + codex-skills-check
+ delegated-core-check + dependency-audit + bandit-audit
+ undeclared-import-audit
+ eli5-vendor-check
+ eli5-upstream-drift (advisory)
+ tool-risk-drift
+ counter-model-enrolment (pull requests only, #1452)

The Docker MCP runtime (second-opinion + aws-secrets-agent images, compose
policy checks, image CVE/SBOM scans, and the runtime smoke stage) was retired
in issue #469 when mcp-second-opinion moved to its own external repo. CPP no
longer builds or ships container images.

THE `dockerfile-lint` STEP WAS RETIRED WITH IT (issue #943), one repository
state later. #469 stopped BUILDING images but left one Dockerfile in the tree -
`mcp-evaluate/deploy/Dockerfile` - so the hadolint step still had a population
of one. #943 retired `mcp-evaluate/` entirely, and that was the last Dockerfile
CPP carried.

The step was DELETED rather than left in place, and the reason is the reason
this pipeline has negative controls at all. Its command was
`find . -name Dockerfile -print0 | xargs -0 -r hadolint`, and `xargs -r` does
not run the command on empty input: over a tree with no Dockerfile it exits 0,
having linted nothing, printing the same green as a tree whose Dockerfiles all
passed. That is a blind instrument in ADR 0008's exact sense - a zero-file
population is UNKNOWN, never clean - and an absent step is strictly more honest
than a green one that cannot fail. Anyone adding a Dockerfile to CPP must
restore this step with it; nothing here will notice its absence for them.
````
