# Counter-model runtime evidence

New `ran` receipts use schema 5. Each role independently selects a runtime
evidence adapter: Codex thread or rollout, an exec stream resolving Codex,
Qwen Code or OpenCode evidence, a Claude session transcript, or an AGY
native conversation transcript (`lib/counter_model/agy.py`, #1886). The adapter
derives identities from the runtime records. A typed model name, assistant
prose, startup instruction provenance or a neighbouring session cannot supply
an identity. Runtime prefixes do not make the same model independent.

The reviewer must differ from every retained implementing model. Codex and
Claude implementing sessions retain their complete model set; an unreadable
turn is unknown, not an invitation to drop that turn. A reviewer must resolve
one unambiguous model. Model strings describe the runtime's recorded requested
model; this does not attest which model an external endpoint actually served,
or resolve aliases between different recorded names.

One thing is not an alias: a trailing context-window tag. `claude-opus-5-5[1m]`
is `claude-opus-5-5` with a larger window, so the tag (exactly `[`, digits, `k`
or `m`, `]` at the end of the name) is removed before a name is recorded or
compared. Without that, one model could review its own work under two
spellings (issue #1710).

Independence is also refused when the comparison keys differ only by one
leading `claude-`, after harness/provider and context-tag stripping (#1747).
For example, `claude/opus-5` versus `claude/claude-opus-5` may be the same
model; their equivalence is not established, so independence cannot be claimed.
The same rule applies to the Sonnet spellings and to every write-time and
validation comparison. It does not assert an alias or rewrite the recorded
names. No other prefix or fuzzy matching is applied; Opus versus Sonnet and a
different Codex model remain independent under this comparison.

The 28 short-name receipts dated 2026-09-15 through 2026-09-19 (27
`claude/opus-5`, one `claude/sonnet-5`) are caller-typed labels predating
implementer measurement. The [original writer and worked example at
ffc315ad](https://github.com/cooneycw/claude-power-pack/commit/ffc315ad)
accepted free-text `--implementer` and supplied literal `claude/opus-5`.
[727725eb](https://github.com/cooneycw/claude-power-pack/commit/727725eb)
removed that argument and derived the transcript model; [09a9d656](https://github.com/cooneycw/claude-power-pack/commit/09a9d656)
restricted the source to assistant `message.model` and recorded the first
derived long-name receipt. Those historical short labels have no retained
implementer evidence pointer and do not establish which model actually ran.
String comparison cannot turn them into measured identities.

A Codex review launched with `codex exec --ephemeral` writes no rollout, so
it cannot back a receipt: the reviewer's model is read from the rollout. When
the writer finds no rollout for a thread it says to check this first (issue
#1710).

## Authenticated derived-facts implementer variant (Kyle #2863)

`write --implementer-facts <file> --head <reviewed-sha>` selects the
Codex `rollout_facts` implementer variant instead of a retained rollout. It
checks the closed Kyle envelope and typed observation, consumer-pinned
CLI/schema/reader identity, complete ordered model/effort attribution, source
boundary/digest, numeric session/generation bindings and the exact reviewed
SHA with a positive literal occurrence count. The MCP SessionRecord ID,
executor ManagedSession ID and native Codex UUID are different identities.
The source remains session-writable; the digest does not attest authorship.

At receipt WRITE time, the writer fetches the immutable evidence record with
`GET /api/rollout-facts-evidence/<uuid>/` from `KYLE_SUBSTRATE`, using the
reviewer's existing `KYLE_SESSION_ID` and `KYLE_MCP_TOKEN` as
`X-Kyle-Session-Id` and `Authorization: Bearer` headers. It compares the entire
returned envelope, evidence ID and canonical digest with the retained packet.
The reviewer identity need not equal the original observation's caller ID;
the server authorizes access. Missing reviewer authentication is UNKNOWN.
Failed fetches, forged UUIDs and locally resealed mismatches are refused and
emit no receipt. An agent-supplied verified flag is outside the closed schema.

The client connects directly to that configured HTTP(S) origin, verifies TLS
certificates for HTTPS, refuses redirects and uses no proxy or credential
discovery. Replies are bounded to 256 KiB with a 15-second network budget.
It discloses neither credentials nor server response bodies in diagnostics.

CI, enrolment, rendering and validation run offline: they check retained
shape, bindings and digests, and explicitly qualify that result. They do not
re-authenticate a stored receipt or prove that an arbitrary hand-written
receipt passed the writer. The authoritative provenance check is the writer's
authenticated fetch (owner option A); portable signed evidence is deferred
to Kyle #2870. Server storage does not establish operator authorship or make
session-writable source records tamper-proof. The file selector is optional,
implementer-only, requires an explicit reviewed SHA, and cannot justify a skip.

The structural corpus is byte-identical output from actual Kyle core calls and
PostgreSQL evidence inserts over a synthetic reader corpus. Pin/capture hashes
live in `tests/fixtures/counter_model/facts/`. This exercises the receiver with
the real producer's output. Separate actual-writer HTTP tests localize that
synthetic packet to an owned Git SHA and use an explicitly constructed service
and reviewer credential. A fetch-only mutant accepts forged evidence and emits
a real receipt; the refusal assertions fail on that mutant. These local tests
do not qualify production reachability or an executor deployment.

## Bind the reviewed artifact

Commit an implementation checkpoint before requesting a receipt-bound review.
New receipts also require actual before/after observations from around the
review. The Codex runner retains their JSON capsule as CODEX_REVIEW_TREE_STATE;
pass it with --review-tree-json. A native reviewer captures them in its own
review container, outside the checkout, before inspecting and after finishing:

```bash
python3 scripts/counter-model-receipt.py review-tree --output /tmp/review-before.json
# Perform the review of the fixed checkpoint, retaining its normal runtime HEAD probe.
python3 scripts/counter-model-receipt.py review-tree --before /tmp/review-before.json --output /tmp/review-after.json --scope full
```

Use fixture/session-owned temporary names in concurrent runs. Supply the final
file to write as --review-tree /tmp/review-after.json. The writer refuses changed
HEAD/tree/content or a dirty committed-artifact binding, and recomputes the
current working content too; assume-unchanged does not hide changed bytes.
Only the existing, explicitly recorded plan-record-only move can follow a full
review. A diff-only receipt retains its older exact-patch contract: a clean base
update can bind the same canonical patch at a new target, while the before/after
observations still identify the one fixed source present during review. No
post-review update acquires a full-tree review claim.
These compare endpoints, not transient changes restored between observations.
Remove owned observation files after the receipt is written. Historical records
without observations retain their shape contract; they do not acquire invented
measurements. No historical receipt is rewritten.
Live required evaluation verifies the same identities on every scope (#2197,
#2198). The recorded patch fingerprint is recomputed from the merge base and
target. A claimed `default_ref`, in the artifact or the observation, must be the
authoritative default branch, and an observed `merge_base` must be the recomputed
merge base. See [the receipt script](../scripts/counter-model-receipt.md).
The patch producer refuses dirty work rather than silently omitting it:

```bash
python3 scripts/counter-model-receipt.py review-patch --base origin/main > /tmp/review.patch
```

For a full-scope review, the reviewer must execute exactly `git rev-parse HEAD`
as a separate runtime shell tool call before inspecting the change. Keep the
runtime tool call and successful result, not a pasted head or startup metadata.
The receipt writer compares the last successful probe between the preceding
report and the current runtime `## Findings` report to the target commit.
Each report requires fresh evidence in that interval, including a fresh input
patch for diff-only reviews. A later report cannot inherit an earlier review's
patch or HEAD probe. It checks recorded ordering, not
the point at which semantic inspection began. Retain that assistant report
alongside the input and tool evidence.

For a diff-only review, give the reviewer the exact producer output as stdin.
Codex CLI 0.164.0 can record stdin as unframed user text. The writer accepts
that Codex input only when its entire UTF-8 text equals the freshly recomputed,
nonempty canonical patch byte for byte. It does not strip text, select a
substring, or accept a prefix or superset. Empty diffs still require explicit
framing, so an empty/nontext user message cannot stand in for a captured patch.
Supported `<stdin>` framing remains valid. A Claude or Qwen user request may
instead frame the unchanged patch as
`<cpp-review-patch>` followed by a newline, the exact bytes, then
`</cpp-review-patch>`. The closing marker immediately follows the patch's own
last byte. Retain the reviewer's runtime transcript; a patch supplied only as
a receipt-writer argument is not evidence. Unsupported or ambiguous runtime
input framing is UNKNOWN, and the write refuses.
Each runtime user message supplies at most one frame, across all its text
parts and both supported delimiter types. Competing frames in one input are
UNKNOWN. Exact raw Codex captures and framed inputs retain their runtime
chronology; the latest eligible capture in the current review interval supplies
the artifact. A later wrong framed patch still refuses even when an earlier raw
input matched. Findings headings
inside backtick or tilde fences are examples, not completed reports.

At write time the helper resolves the current base ref and target commit,
computes their merge-base then recomputes the canonical binary Git diff. It
forces repository-wide paths and short submodule diffs, including gitlink
changes even when Git config would hide them. The checkpoint guard likewise
enumerates untracked files and submodule changes explicitly. It
compares exact bytes without whitespace or context normalization. A clean
update that preserves those bytes still binds; changed hunks or context need
a fresh review. The receipt records base SHA, target head, current merge-base,
patch SHA256 and the binding method. Scope `unverified` uses captured-patch
binding too; it does not acquire a full-tree claim.

**A move confined to the plan record (#1862).** When the evidence names an
earlier commit than HEAD, the writer walks back along first-parent history
(at most 32 commits) while the diff from that commit to HEAD touches only the
issue's plan-record files: `docs/flow-runs/issue-<N>.md`, its `.as-read.md`
snapshot and its `.lanes-demonstrated.md` rows. The set is closed and per
issue: another issue's record, or any other name, ends the walk. If the
reviewed commit is in that range, the receipt binds it, so `head` and
`target_head` still name the reviewed commit, and
`reviewed_artifact.plan_record_move` records the HEAD it was written at and
the plan-record paths that moved. Any other path after the reviewed head is
refused, and the refusal names it: that fix needs a new checkpoint and review.
A merge of the base after review brings other paths, so it is refused too.
`validate` checks that a recorded move names a full head other than the
reviewed one and only paths inside that issue's set. Enrolment's ancestry rule
is unchanged.

**Trust boundary:** binding establishes which recorded artifact the reviewer
received or which commit its runtime probed, not how thoroughly it reviewed it.
Runtime transcripts and local Git are evidence sources, not tamper-proof
attestations. Snapshot digests identify the consumed evidence bytes; they do
not authenticate their author. `validate` checks stored receipt shape and
internal consistency without reopening host-local evidence. It does not
upgrade a historical record to an audited review.

## Historical receipt versions

`validate` reads schema 1 by its recorded extra-pass contract from
[`b6117e7b`](https://github.com/cooneycw/claude-power-pack/blob/b6117e7bcc465dc8879eefb325b87548fcd69357/scripts/counter-model-receipt.py),
before PR #1515. A run has a positive integer pass count; above two it needs
a nonempty `extra_passes_reason`, and at or below two it must not carry that
field. That version had no three-pass ceiling. Schema 2 retains today's
bounded escalation rules, as do the newer evidence schemas. Dispatch uses
the declared integer schema version, never a date, path, or validation retry.
The current writer's version selection is unchanged: scalar extra-pass
records use schema 2; richer evidence uses its existing newer version.

This preserves records, not permission. Historical receipts without a producer
revision do not establish which producer wrote them, and a valid schema-1
shape does not establish authorization for the recorded quota use. The finish
gate independently still requires a recorded escalation above three passes,
including when the selected receipt declares schema 1. No historical count,
timestamp, or authority is backfilled by validation (#1818).

The two readers deliberately answer different questions. `validate` refuses
an `escalation` block on schema 1 because that field belongs to newer
versions. Enrolment checks recorded ruling fields independently of full
schema validation, retaining its existing policy: a well-formed ruling can
satisfy enrolment even on a schema-1 record whose full shape is invalid.
An enrolment result is neither a whole-schema validation nor authentication
of the named authority. Tests exercise both answers on the same record.
No shape-only count ceiling is added to schema 1: its actual historical
contract had none. Even a very large count with a reason can validate as
historical shape; that result still grants no quota permission.

## Pair roles independently

For example, a native Codex TUI implementation reviewed by Claude needs no
invented exec stream:

```bash
python3 scripts/counter-model-receipt.py write --issue 1584 --branch issue-1584 \
    --status ran --implementer-thread-id "$CODEX_THREAD_ID" \
    --reviewer-session-id "$REVIEWER_SESSION_ID" --review-base origin/main \
    --scope full --network unverified --local-credentials unknown \
    --review-tree /tmp/review-after.json
```

The reviewer in this example must have executed the HEAD probe in its own
session. Use `--scope diff-only` with captured input for a reviewer that cannot
open the repository. `--reviewer-thread-id` and `--reviewer-rollout` support
Codex reviewers without an exec stream. Each side accepts exactly one selector.
Explicit selectors resolve inherited environment ambiguity.

Codex exec reviewers retain sandbox scope remeasurement and its downgrades.
Other adapters cannot assert a Codex network or credential probe they did not
run: use `unverified` and `unknown`. Keep exec stdout as JSONL and stderr
separate; damaged or non-JSON evidence refuses attribution rather than being
silently discarded. OpenCode full-scope binding reads its completed shell tool
events; diff-only OpenCode input is not guessed from an assistant text event.

Schemas 1-4 still validate under their historical contracts, with no corpus
migration. Their absent evidence does not become verified by compatibility.

## AGY native transcript adapter (#1886)

Measured against native `agy 1.5.30`: conversations persist JSONL logs under
`<app-data>/brain/<conversation-id>/.system_generated/logs/` (`transcript_full.jsonl`
untruncated, `transcript.jsonl` compact with `truncated_fields` markers), and
live sessions export `ANTIGRAVITY_CONVERSATION_ID` and `ANTIGRAVITY_APP_DATA_DIR`.

Select AGY independently for either role with:
- `--implementer-agy-conversation-id <id>` / `--reviewer-agy-conversation-id <id>`
  (resolved under `--agy-brain-dir`, `$AGY_BRAIN_DIR`, `$ANTIGRAVITY_APP_DATA_DIR/brain`,
  or `~/.gemini/antigravity-cli/brain`, preferring `transcript_full.jsonl` and
  refusing path separators, traversal, or symlinks).
- `--implementer-agy-transcript <file>` / `--reviewer-agy-transcript <file>` for
  an explicit transcript file path.

Served models (`agy/<model>`) are derived exclusively from model-sourced
`PLANNER_RESPONSE.model` records (context-window tags stripped per #1710).
`USER_INPUT` and `GENERIC` records can never supply model identity. Missing or
sentinel models, malformed JSONL, truncated reviewer fields, ambiguous reviewer
models, same-model self-review overlap, and wrong artifact bindings fail closed.
Full-scope AGY reviewers bind `git rev-parse HEAD` via `PLANNER_RESPONSE.tool_calls`
(`run_command`) paired with completed exit-0 `GENERIC` results; diff-only AGY
reviewers bind `<cpp-review-patch>` / `<stdin>` frames in `USER_INPUT.content`.
Ambient `ANTIGRAVITY_CONVERSATION_ID` applies only when no explicit implementer
selector is given and refuses if combined with `CLAUDE_CODE_SESSION_ID` or
`CODEX_THREAD_ID`. Full AGY flow parity remains outside this adapter's claim.
Skip receipts retain their reason contract. Enrolment still accepts reviewed
head ancestry; it does not claim that later commits were reviewed. The legacy
rollout-attribution audit examines only Codex reviewers; other schema-5
reviewers are explicitly outside that instrument's population.

Example schema-5 AGY implementer + Codex reviewer receipt command (with
before/after review-tree capture):

```bash
python3 scripts/counter-model-receipt.py write --issue 1893 \
    --branch issue-1893-agy-capability-receipt --status ran \
    --implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID" \
    --reviewer-thread-id "$CODEX_THREAD_ID" --review-base origin/main \
    --scope full --network unverified --local-credentials unknown \
    --review-tree /tmp/review-after.json --review-limitation network-unprobed
```

Committed AGY+Codex schema-5 receipts (for example
`docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json`) validate
offline via `python3 scripts/counter-model-receipt.py validate --dir docs/measurements/counter-model`
for stored schema shape, internal evidence consistency, and reviewer/implementer
model disjointness (offline validation does not reopen host-local transcripts).
Write-time transcript inspection (`controls/counter-model-agy`) fails closed on
missing/sentinel models, truncated reviewer fields, same-model overlap, or wrong
artifact bindings. See [Antigravity setup and recovery](../ANTIGRAVITY_SETUP.md)
for host setup and walkthrough details.

## CLI version and AGY measured-flag binding (#2230)

`agy-run.py` (#2220) runs any well-formed AGY CLI version and records both
`agy_version` and `agy_version_measured` in its run packet (`agy-run/1` for
review/ask, `agy-run-exec/1` for exec); `claude-run.py` records `cli_version`
in its `claude-run/1` review packet. Schema-5 receipts bind those values
directly to the run packet without a schema version bump:

- Pass `--reviewer-agy-packet <file>` (`agy-run/1`, `command == "code-review"`),
  `--implementer-agy-packet <file>` (`agy-run-exec/1`), or
  `--reviewer-claude-packet <file>` (`claude-run/1`, `command == "code-review"`,
  `provenance == "session-persisted"`) to `counter-model-receipt.py write`.
- Packet flags work standalone (auto-resolving `agy_conversation_id` or
  `session_id` from the validated packet) or paired with the matching selector
  flag (`--*-agy-conversation-id` or `--reviewer-session-id`). Pairing with a
  different runtime selector refuses. For Claude, the projects search root is
  always established independently of packet contents (`--claude-projects-dir`
  or the default `~/.claude/projects`) and cross-checked against the packet's
  `claude_projects_dir` so an untrusted packet cannot redirect transcript
  discovery.
- The writer loads the packet in a single read via full-path no-symlink
  traversal (`O_PATH | O_DIRECTORY | O_NOFOLLOW` on Linux ancestors so readable
  packets under `0711` search-only directories succeed, failing closed if
  `O_NOFOLLOW` is unavailable), validates it via
  `lib/agy_run.py` or `lib/claude_run.py`, cross-checks conversation/session
  identity, role/command, Claude `model`, `source.head`, and
  `source.patch_sha256`, records `run_packet`, `cli_version`, and (AGY only,
  strict boolean) `cli_version_measured`, and prepends the packet's
  sha256/bytes as `sources[0]` while keeping the runtime transcript last
  (`sources[-1]`).
- **Offline vs live validation:** offline `validate` checks optional
  all-or-nothing field shape, `sources` binding, and forbids
  `cli_version_measured` on non-AGY runtimes, leaving all historical receipts
  valid unchanged. Offline `validate` deliberately does **not** re-judge a
  historical `cli_version_measured` boolean against the current
  `AGY_MEASURED_VERSIONS` table: a receipt honestly written with
  `cli_version_measured: false` when that CLI version was unmeasured must stay
  valid after a later PR measures that version. Live
  `validate --file <receipt> --reviewer-agy-packet|--implementer-agy-packet|--reviewer-claude-packet <file>`
  re-reads the packet on disk (no symlinks), refuses any digest, size,
  `cli_version`, `cli_version_measured`, identity, model, head, or patch
  mismatch (recomputing AGY's `merge_base..target_head` diff from the checkout
  and failing with a named `unverifiable` error if the checkout cannot produce
  it - never silently passing), preserves historical `false` flags across later
  table growth while still requiring trusted CPP evidence
  (`AGY_MEASURED_VERSIONS` / `AGY_HISTORICAL_MEASURED_VERSIONS` in
  `lib/agy_run.py`, never files from the reviewed checkout) for any positive
  `true` claim, and prints `COUNTER_MODEL_PACKET_VERIFIED` for a role only when
  the whole receipt passed offline validation and that role's live packet check
  succeeded (never printing a `COUNTER_MODEL_PACKET_VERIFIED` line on an
  offline-invalid receipt, and deriving all runtime labels from a closed
  allowlist).
- `render --receipt <file>` surfaces `Reviewer CLI: <version> (measured=<true|false>)`
  for AGY and `Reviewer CLI: <version>` for Claude when `cli_version` is recorded.

## Escalated reviews: more than three passes (issue #1700)

The cap is two passes; a third is recordable with a reason. A review that
honestly needed more had no truthful receipt, so a finding accepted on the last
allowed pass left three bad choices: a false count, a false skip, or a gate left
red on purpose. By the owner's ruling of 2026-11-11 the cap stays the default,
and a named authority may raise it mid-run for that run.

- **The receipt.** `status` stays `ran`. `passes` holds the true count. An
  `escalation` object holds `ruled_by`, `reference` (where the ruling can be
  read) and `raised_cap`. `extra_passes_reason` is still required. Written with
  `--passes N --escalated-by ... --escalation-ref ... --raised-cap M
  --extra-pass-reason ...`.
- **The bounds.** `passes` may not exceed `raised_cap`, and `raised_cap` may not
  exceed `PASSES_OUTER_BOUND`, which is 10: a receipt already committed in kyle
  records 9 passes, and the bound should make every honest history
  expressible. The bound exists so that "raise the cap" cannot mean "no cap".
- **Recorded, not authenticated.** The writer requires the fields to be present
  and non-blank. It cannot check that the named authority exists or ruled. The
  reference is what lets a reader check it.
- **The gate reads the count (#1765).** A ruled review above three passes
  prints `escalated: N passes, ruled by WHO (FILE)` and passes enrolment. A
  selected review above three with no complete ruling, a missing pass count,
  or an unreadable/non-object receipt anywhere in the directory reports
  `unknown:` and fails. The unreadable-file diagnostic names the file. A
  readable schema-invalid historical record is not rejected merely by
  existing: it matters when selected for a branch. See the [enrolment state
  table](https://github.com/cooneycw/claude-power-pack/blob/main/docs/scripts/flow-finish-gate.md#counter-model-enrolment-decided-in-python-1765).
- **Exactly three passes** keeps its earlier form: a reason and nothing more,
  and the line reads `receipt:`.
- **No new status value, deliberately.** A repository whose CI pins an OLDER
  gate reads an escalated receipt the same way (`receipt:`, passing). The
  older VALIDATOR does reject it (`passes is 5, beyond the hard ceiling of 3`),
  so a consumer that runs the corpus check must move its pin before committing
  an escalated receipt.

### Asking for a further pass, and what happens on a refusal

When to stop is canonical in the issue contract's
[Review triage and deferral](issue-contract.md) rules (#2136): stop after Pass 2
when zero CRITICAL/HIGH remain; any further fix-and-review cycle needs the
approver. The approver is whoever approved the plan at Step 3: the user, or in
a wave the orchestrator. The receipt-binding final pass, at full scope on the
final head, is not a further cycle: it runs whenever the final head was not
reviewed at full scope.

If the approver declines a further cycle, the receipt never covers an
unreviewed head, and the approver chooses what happens to the fix made after
the last reviewed head:

1. It is backed out, and the finding is deferred under the canonical deferral
   rules.
2. It stays, and the receipt-binding final pass reviews the final head with
   it. That pass starts no new cycle.
3. It is backed out, or was never made, and the finding is
   [accepted as a limitation](issue-contract.md#supported-scope-and-proportional-prevention):
   no successor issue, and no fix promised. The PR records the approver's
   ruling and its reason.

There is never a receipt for an unreviewed head, never a false count, and
never silence.

**An accepted limitation is not a clean review and not a rejected finding.**
The receipt has no count of its own for one, so it is counted under
`deferred`, the only count for a valid finding left unfixed, and the PR's
review block says in words which of those were accepted as limitations and by
whom. The same holds when the ruling comes at triage, before any fix is made.

## REQUIRED policy and honest labels (issue #2013)

`validate` without --required remains historical shape validation. With
--required, and in enrolled finish/CI-enrolment, the shared policy refuses
diff-only, scope-unverified or explicitly network-unverified review unless
required_review_skip_reason records an explicit honest limitation, or the
completed full/no-probe exception below applies. The writer
accepts --required and --required-review-skip-reason for the same context.
A native reviewer adapter has no supported network probe, so it cannot claim a
verified network posture. If that limitation is the actual reason for skipping
the required obligation, record it explicitly; a generic review did not run
excuse must not erase a review that did run. The exception is recorded, not
authenticated. It does not turn partial work into a full review.

`render --receipt <file>` derives the PR block from stored observations, with
--required where applicable. It retains the measured scope/network and labels a
sandbox-probe proxy as such. Historical missing measurements render unverified,
never inferred network fencing. An advisory rendering says it is advisory, not
merge approval. Scope is remeasured from the completed Codex exec stream; it can
only weaken the caller's initial scope claim. The observed T6 comment was
advisory and wrote no JSON; the required regression is a separately labelled
policy-context variant, not a rewrite of that history.

### Completed full review without a network probe (#2015)

Use `--review-limitation network-unprobed` to record
`review_limitations: ["network-unprobed"]` for a completed full review whose
observation has network=unverified, network_source=unverified and no exec-stream
probe binding. REQUIRED policy accepts this as `accepted with limitation:
network not measured (no probe)`, keeping scope=full and network=unverified.
The field is refused on partial scope, skipped status, missing observations,
unknown values or a sandbox-probe source, even if an explicit skip reason is
also supplied. The explicit skip reason remains available for partial review;
legacy receipts without either field retain the #2013 refusal. Both enrolled
modes and the renderer use this policy. A limitation is recorded, not
authenticated, and supplies no network fencing assurance.

After upgrading, re-run the receipt writer at the branch head (with review-tree
capture) for any in-flight branch; a detached checkout must declare `--branch`.
Every branch-selected `ran` receipt needs capture and measured labels; no date
or missing-field exemption grants historical status at a gate. Standalone shape
validation preserves historical records. Detached enrolment without a declared
branch reports UNKNOWN instead of judging receipts from other branches.
