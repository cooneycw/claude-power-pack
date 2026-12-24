# `counter-model-receipt` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `counter-model-receipt` (#934)

- counter-model-receipt BOUNDS EXTRA PASSES (#1495) at 3 regardless of reason: the committed corpus max is 2 and #1320 is the only historical extra-pass request, exactly pass 3, with none above 3; reasons are stripped before storage and using `extra_passes_reason` requires schema 2, with no backward-compatibility shim needed because no committed receipt used the field yet.

- counter-model-receipt - records ONE counter-model review run (#934), one JSON file per run under `docs/measurements/counter-model/`. The stage it records moved out of `/flow:auto_codex` (retired in #1017, once its committed trigger was actually evaluated) and into `/flow:auto` Step 5, where it runs BY DEFAULT: measured over merged PRs #585..#1000, the opt-in stage ran on **0 of 170** across two months, then 21 of 30 in two days because a wave orchestrator declared `driver: flow:auto_codex` in policy. Adoption tracked an external mandate that dies with the wave, not anyone's per-run judgement - so the thesis is not "nobody wants it" but "an opt-in stage exists exactly as long as someone with authority keeps re-imposing it" New ran records use schema 5 per-role evidence adapters and reviewed-artifact binding; `review-patch` emits the canonical committed artifact. Schemas 1-4 remain historical shape validation. See [counter-model evidence](../agents/counter-model-evidence.md).
- counter-model-receipt A RECEIPT, NOT A MARKER, and PR #1000 is the argument. That PR ran two review passes and fixed eleven findings, and greps as having had NO cross-model review - because its author rewrote the PR body by hand under the heading `## Codex: 11 findings across two passes` instead of the prescribed `## Codex pre-PR review`. A marker is written by the thing being measured and is therefore defeated by whoever writes it; the PR block is now a RENDERING of the receipt rather than the record. The receipts live in the repository because evidence about an instrument that does not live in the tree cannot be re-derived by anyone else - a count held outside the repo is a green nobody can audit
- counter-model-receipt A SKIP WRITES A RECEIPT TOO, with one of a CLOSED set of reasons - since #1015 exactly two, `codex-absent` and `reviewer-unavailable`, and BOTH are an inability to run the reviewer (owner ruling 2026-09-16: "the only condition for skipping a codex review is the inability to run codex"). A skip with a receipt is a state; a skip without one is indistinguishable from a stage that was never wired in, which is exactly the condition #934 was opened about - nothing anywhere recorded that the stage had not run, for two months. The two are kept apart because "the reviewer binary is missing" and "the reviewer was invoked and returned nothing usable" say different things about whether the stage works. `no-diff` and `explicit-opt-out` were removed: an empty diff now gets an ordinary review and an ordinary `ran` receipt, and there is no discretionary skip at all. The trigger that would bring `no-diff` back is committed beside `SKIP_REASONS`; `explicit-opt-out` is excluded from that trigger by name, because re-adding a discretionary skip is the swing it exists to catch
- counter-model-receipt ENFORCES THE PROPERTY RATHER THAN DOCUMENTING IT - the scalar reviewer must differ from every derived implementer identity, refused at write time with a non-zero exit and no file written. Issue #934 item 2 asks for the rule to be stated as a property, not a tool name, so a qwen or gemma lane inherits it with no edit. A run whose reviewer appears anywhere in its scalar `implementer` or schema-4 `implementers` population is the author agreeing with themselves recorded as independent evidence, which is worse than no receipt because it is counted. `red_cases.already_covered > proposed` is refused for the same reason: it makes the diversity ratio exceed 1 and corrupts the only measurement that can tell an excellent reviewer from an uncritical author
- counter-model-receipt `parse_review` HAS THREE OUTCOMES, NOT TWO - `findings`, `clean`, `unparseable`. A transcript that is absent, truncated mid-finding, or written in some other shape contains zero finding headings, which is byte-identical to a clean review for anything counting headings. `clean` is returned ONLY when the reviewer says so in the prescribed words; everything else with no findings is `unparseable` and exits non-zero, so a caller that forgets to read the verdict still stops. #952's denominator convention applied to a review
- counter-model-receipt an EMPTY receipt directory is `unknown`, never `ok`. "No receipts" and "no receipts with problems" are different facts, and conflating them is how 0 of 170 went unnoticed for two months
- counter-model-receipt is NOT a gate and carries no committed negative control: `validate` checks SHAPE only and its failure is caught by `tests/test_counter_model_review.py`, which is the ADR 0008 bound working as intended. Reading the accumulated counts is a documented `jq` query in ADR 0007 rather than a summarising instrument, deliberately - a number that decides whether the stage becomes blocking should be derived in the open by whoever is deciding
- counter-model-receipt THE STAGE'S OWN RED CASE IS A PAIR OF RECORDED TRANSCRIPTS, not a live call: the same nine-line file reviewed twice by `codex exec` on 2026-09-15, once with a seeded defect (the reviewer named the exact bug) and once without (the prescribed clean statement). Neither `codex` NOR `git` is in the CI image - verified by loading `CI_IMAGE_BINARIES` rather than grepping around it - a live call spends the user's quota, and the reviewer is not deterministic. What CI checks is the STAGE's handling of a reviewer's output; that limit is stated in ADR 0007 and the fixture README rather than implied by the absence of a network call
- counter-model-receipt `--implementer` IS ALSO DERIVED NOW, not the literal `claude/opus-5` every run used to copy from the doc example (#1047 - the exact shape #1048 already fixed on the reviewer side). Claude Code keeps its own session transcripts at `~/.claude/projects/<project>/<session-id>.jsonl` (verified against a real live transcript, 1292 genuine `"model":"..."` entries found), so the writer derives from `$CLAUDE_CODE_SESSION_ID` (or `--implementer-session-id`) the same way the reviewer derives from a codex exec log - found by exact filename match, never the newest transcript on the host. The model value is SHAPE-CHECKED (must not start with `<` - a real identifier, never an angle-bracketed sentinel like `<synthetic>`), never denylisted by name, and the LATEST matching entry wins, because a session can switch models mid-conversation and the receipt should record what was implementing at write time (what counts as a "matching entry" was narrowed in #1109 - see the next line - because it originally meant any `"model"` anywhere in the file). This runs on `--status skipped` too, which is a real behaviour change from #1046: a skip in an environment with no derivable session now REFUSES where it previously succeeded with the literal - fail closed, deliberately, per #1047's own scope
- counter-model-receipt AN IDENTITY COMES FROM THE ASSISTANT, NOT FROM WHAT IT ASKED FOR (#1109). #1047's derivation regex-scanned the whole transcript for `"model": "..."` and kept the last hit, which treats a session log as a bag of strings. It is not: it also records every tool call the assistant made, arguments included, and some of those arguments are themselves named `model` - on this host `mcp__substrate__add_worker` carries `input.model: "opus"`, found in 7 records across a 60-transcript survey. So a session whose last action was spawning a worker recorded `claude/opus` as its own implementer: an identity taken from a REQUEST rather than from the responder. The sharper half is that DELETING the real `message.model` changed nothing - the decoy answered either way, so "the transcript says who wrote this" and "the transcript does not" produced byte-identical receipts, and the field that exists to prove `reviewer != implementer` could be filled from either. The extractor now PARSES each JSONL line and reads `message.model` only from records whose `type` is `assistant`; nested tool arguments, tool results and bare metadata records cannot supply an identity at all, and there is deliberately NO fallback to the old scan - a fallback would restore the fabrication on the path reached when something has already gone wrong. Unparseable lines are COUNTED rather than pattern-matched, and the refusal names its population (`read N record(s); M unparseable; K eligible assistant message(s)`), so a truncated transcript and a transcript with no assistant turns stop looking alike - #952's denominator convention at the extraction seam. Sentinel handling is unchanged: `<synthetic>` and blanks are eligible records without an identity, counted but never overwriting a real value. VERIFIED BOTH WAYS: the five new cases in `tests/test_counter_model_review.py` were run against a copy of the pre-#1109 source and all five failed there (the nested-argument, deleted-model, non-assistant-record, truncated-record and extraction-seam specimens), and the new parser derives real, DIFFERING identities (`claude-opus-5` / `claude-sonnet-5`) from six real host transcripts, so it is neither blind nor uniform. Two adjacent shapes were deliberately NOT widened into and went to the Nit Store instead: `_derive_reviewer_from_exec_log` has the same broad-text-search shape but no reproduced defect, and subagent (`isSidechain`) assistant records could in principle declare a different model - zero of ~25,700 assistant records surveyed carried that flag, so an exclusion for it would be untested speculation
- counter-model-receipt EVERY NAMED IDENTITY IS NOW RE-DERIVABLE, AND ONE RUN WRITES ONE RECEIPT (#1269). Four changes, each pinned by a test run red on `164fdd4` first. (1) A `ran` receipt carries `reviewer_evidence` `{thread_id, rollout}` - the thread the derivation was anchored on and the rollout it read, relative to the sessions directory - so the reviewer string has a pointer someone can re-check. It is OPTIONAL in `validate` (orchestrator ruling): 120 receipts predate it and keep validating; a skip must not carry one. (2) The reviewer is read STRUCTURALLY from `turn_context.payload.model` by `rollout_turn_model`. A codex-cli 0.158.0 rollout carries five `model` keys and the FIRST is `session_meta.payload.base_instructions.provenance.model` - the model the instructions were written for, not the one that ran. Measured on three real runs (default, `-m gpt-5.5`, `-m gpt-5`) all five agreed, so no landed receipt is wrong; turns that disagree are now REFUSED, and so is a rollout with no `turn_context` record (an older Codex shape), because a reviewer nobody can re-derive is worse than no receipt. `counter-model-reviewer-attribution.py` and `counter-model-uniformity-check.py` read through the same function, so the three cannot drift. (3) The `isSidechain` exclusion #1109 deferred is added: the current harness writes sub-agent records to `<session>/subagents/agent-*.jsonl`, which the stem lookup never opens, so this guards the older INLINE layout rather than a live defect. (4) A second `ran` receipt for the same (`branch`, `head`) is REFUSED, naming the one already recorded - a pass-1 receipt followed by a pass-2 one reads as two runs to every corpus reader (Nit Store 5749736750). A new head and a run after a skip are distinct attempts and are not refused; a head that could not be derived cannot be matched, so nothing is refused for it. The writer also prints `COUNTER_MODEL_TRACKED: tracked | untracked (<reason>) | unknown (<reason>)` and warns on anything but `tracked`. It WARNS and never stages (orchestrator ruling): it runs mid-flow, and an index mutated behind the caller's back is a harder surprise than an untracked file. Outside a work tree the answer is `unknown`, never `tracked`
- counter-model-receipt an ESCALATED review records more than three passes with who ruled (#1700) - the writer refused `--passes` above 3 outright, so a review that honestly ran more had no truthful receipt. `write` now accepts a count above 3 only with `--escalated-by`, `--escalation-ref`, `--raised-cap` and `--extra-pass-reason`: passes at most the raised cap, the raised cap at most `PASSES_OUTER_BOUND` (10: a receipt already committed in kyle records 9 passes). The receipt keeps `status: ran` and gains an `escalation` object. `validate` accepts exactly that shape and refuses every other count above 3, and an `escalation` block on a receipt of three passes or fewer. One function, `escalation_problems`, serves the writer's arguments and the validator. The finish gate delegates its complete enrolled answer to the Python `enrolment` verb (#1765): a ruled review above three prints `escalated:`, an unruled one or a selected missing count fails as `unknown:`, and unreadable/non-object files block before branch filtering. Shell receives only a fixed private answer code and a complete rendered line, never receipt fields. RECORDED, NOT AUTHENTICATED: the fields are required and non-blank, never verified. Exactly three passes is unchanged

- Finding kinds (#1864): `finding-kinds` prints the canonical closed vocabulary
  consumed by the review prompt. `parse` classifies each recognized finding's
  own unfenced `- Kind:` field, using `unstated` for missing, unknown or repeated
  fields, and prints `COUNTER_MODEL_KIND: <kind> <count>` for every bucket.
  Clean reports print zeros. Schema-5 writes also persist `counts_by_kind`
  from the same runtime Findings report selected by `reviewed_artifact.report_record`.
  Its object declares `scope: "selected_report"`, the matching `report_record`,
  and `kinds` (every canonical bucket plus `unstated`). Counts describe that
  report only, even when `passes` is greater than one; dispositions remain
  cumulative. Unparseable or off-shape reports store `kinds: null` (UNKNOWN).
  Historical receipts without the optional field still validate and read as
  UNKNOWN for kinds. Present fields are shape-checked; no corpus is backfilled.
  Committed mixed, missing
  and clean transcripts under `tests/fixtures/counter_model/kinds-*.review.md`
  exercise both recognition and absence through the real parse CLI.

- Installed helper-family exit contract (#1864): direct CLI execution prints
  `COUNTER_MODEL_EXIT=<code>` last on stderr after flushing stdout. Existing
  stdout lines and stored receipts are unchanged. Usage/refusal errors keep
  their status; an unexpected exception or failed stdout flush reports 1.
  Imported Python callers do not run the CLI footer. Tests exercise success,
  usage, refusal, exception, merged-stream ordering and failed-flush outcomes.


## Read diagnostics and dispositions (#2166)

Both `review-tree` and `write` check completed Codex command output for
whole-line read errors from common utilities, shells, Git and Python. A
diagnostic naming an entry in the checkout changes `full` to `unverified`,
even for `cat private; echo done`. Paths are normalized lexically from the
working directory, including quoted paths and parent components. This does
not follow symlinks or reconstruct a shell's internal directory changes.
Outside paths, incidental phrases and diff or log prefixes do not count.

The stream combines standard output and error. A simple successful `cat`,
numeric `sed -n ...p` or `git log` can print an entire example diagnostic.
For those narrow forms the detector treats it as content, retaining Git's
own warnings. For compound commands it treats a matching diagnostic as
evidence of a possible denial. Other diagnostic formats and localized
messages are outside this check.

For each new `ran` receipt with measured kinds, the sum of accepted,
rejected and deferred findings must cover the selected report, including
`unstated`. A larger total is valid across passes. Missing or unknown kinds
provide no lower bound. Offline validation preserves records from before
2026-12-20T16:48:28Z, when #2166 was filed. The writer enforces the rule
even with a backdated `--at`.

## Review artifact and REQUIRED context (#2013)

`review-tree --output BEFORE` captures HEAD, tree and a working-content hash.
`review-tree --before BEFORE --output AFTER --scope SCOPE --network NETWORK
--exec-log STREAM` captures the other endpoint and derives final scope from the
actual Codex stream. `write` requires `--review-tree AFTER` or
`--review-tree-json JSON`. Changed or unexaminable endpoints refuse the write.
This compares endpoints; an edit restored between them is outside the claim.

Standalone `validate` preserves historical shape validation. `validate --required`,
`write --required` and both enrolled finish/CI modes share the REQUIRED policy:
a partial scope or explicitly unverified network needs a nonblank, explicit
`--required-review-skip-reason`. This records why the required review was honestly
skipped; it does not upgrade its scope or network label.

Live (non-archival) required evaluation verifies a partial review too (#2170): a
`reviewed_artifact.tree_observation` requires schema 5, so a lower schema cannot carry
one past the live checks, and for every partial scope (`diff-only`, `unverified`) the observed heads must be commits in
history whose committed trees match the observation, the observation's `default_ref`
must exist and be the authoritative default, and its `merge_base` must be a real
ancestor. Archival default-branch records keep their offline validation unchanged.
Those trees are read offline, so in a treeless partial clone (CI's `--filter=tree:0`)
`prepare-default-ref --fetch` materializes them first: for every `ran` receipt of the
target branch, the committed trees of observed heads this checkout holds and HEAD
contains, failing `unknown` when one cannot be fetched (full scope already had this,
#2137).
Both scopes now verify every identity a receipt carries, through one shared check
(#2197, #2198). Before, each path checked only its own half. Full scope verified
`reviewed_artifact` but never the observation's `default_ref` or `merge_base`.
Partial scope verified the observation but never recomputed
`reviewed_artifact.patch_sha256` or checked `reviewed_artifact.default_ref`, and it
accepted any ancestor as the observed merge base. On either scope, a `default_ref` the receipt claims, in the
observation or the artifact, must be the authoritative default branch. An observed
`merge_base` must equal the merge base recomputed from git, not merely some ancestor.
A partial review's patch fingerprint is recomputed with the same canonical diff and
legacy forms as a full one. An absent optional field stays unchecked, because older
writers omit it. For CI's treeless clone, `prepare-default-ref --fetch` also
materializes each partial receipt's (merge base, target) diff objects, under the same
rules: only "not an ancestor" skips, and one deadline bounds every git call.
Every reader reaches receipts through one walk of `docs`, `docs/measurements` and
`docs/measurements/counter-model` that refuses symlinked, non-directory and unsearchable
components (`unknown`, never `not-enrolled`) and reads files through the pinned
directory descriptor; every receipt is decoded by one bounded loader (256 KiB, nesting
refused, integers capped at 64 digits independently of the interpreter's own
conversion limit), and `recorded_at` must be an exact UTC second that exists on the
calendar. `write` takes the same walk with the same refusals, refuses any `..` in a `--dir` that names
the receipts directory (an ordinary directory keeps filesystem meaning for `..`), refuses a component it cannot create rather than raising, and
refuses a receipt whose serialised form exceeds the readers' 256 KiB bound.
Intermediate components need read as well as search permission: an unreadable but
searchable `docs` reads `unknown` (fail-closed), because opening a directory without
read permission portably would need `O_PATH`/`O_SEARCH`.

`render --receipt RECEIPT [--required]` emits the PR block using validated measured labels,
including whether the review was advisory or honestly skipped. Network labels
from a Codex launch remain sandbox-probe proxies, not continuous network proof.
The committed controls are `counter-model-tree-unchanged`,
`counter-model-required-review`, `counter-model-honest-labels` and the actual
`counter-model-tree-entry`. The observed T6 is an advisory comment with no JSON;
the REQUIRED receipt carrier is clearly marked as constructed.

`write --review-limitation network-unprobed` records a completed full review
with no supported network probe (#2015). REQUIRED validation, enrolled consumers
and rendering accept only full/ran/unverified with an observation source of
unverified (no probe). Partial scope still requires the honest-skip reason;
forged limitations on sandbox-probe observations refuse. The five verdict cases
are committed under `controls/counter-model-required-review`.

- During #2019 the writer accepted the original reviewed reader seal
  `fc833b79...` and persisted-metadata repair seal `be60d8e4...`. Both
  producer corpora and the authenticated-fetch control are retained. A wrong
  type or unlisted seal refuses before the writer can create a receipt.

## Codex rollout-facts model projection (#2028)

Codex implementer facts use the model and effort rows in
`scripts/counter-model-codex-projection.json`, copied byte-for-byte from
Kyle's `core/codex_model_choices.json`. The checkout, generated skill bundle
and helper installer keep the data beside the receipt writer. The writer
checks the pinned SHA-256 before parsing bounded, canonical JSON. A missing
or unreadable file returns UNKNOWN with `codex_model_projection_unavailable`.
An invalid pin, digest mismatch or invalid content returns REFUSED with
`codex_model_projection_mismatch`. Facts with an
unlisted model or disallowed effort return `codex_model_not_projected` or
`codex_effort_not_projected`.

Reader seals are reviewed separately from the projection. A fact writer
still verifies the retained record with the authenticated Kyle endpoint.
Offline receipt readers verify the retained shape, bindings and digests.

## CLI version and packet provenance (#2230)

`write` accepts `--reviewer-agy-packet` (`agy-run/1`),
`--implementer-agy-packet` (`agy-run-exec/1`), and `--reviewer-claude-packet`
(`claude-run/1`), either standalone or paired with the matching conversation or
session selector. The writer reads the packet without following symlinks,
validates it through `lib/agy_run.py` or `lib/claude_run.py`, cross-checks
identity, command, Claude model, and `source.head`, records `run_packet`,
`cli_version`, and (AGY only) strict boolean `cli_version_measured`, and binds
the packet bytes in `sources[0]` ahead of the transcript in `sources[-1]`.
Offline `validate` checks optional all-or-nothing Schema-5 shape without
re-judging historical `cli_version_measured` against later
`AGY_MEASURED_VERSIONS`; live `validate --file <receipt>` with the matching
packet flag re-reads the packet on disk and refuses any digest, version,
measured-flag, identity, model, or head disagreement. `render` prints
`Reviewer CLI: <version> (measured=<true|false>)` for AGY and
`Reviewer CLI: <version>` for Claude when recorded.

## Codex rollout-facts CLI version policy (#2235)

Following the #2220 warn-not-refuse policy, `FACTS_MEASURED_CLI_VERSIONS` in
`scripts/counter-model-receipt.py` is **evidence, not a gate**. It is CPP's own
constant naming `codex-cli` versions backed by a committed upstream core/ORM
capture corpus (never supplied by the reviewed checkout or packet).

- `rollout_facts_models()` accepts any well-formed bounded ASCII version token
  (`is_facts_cli_version`, including independent optional `-prerelease` and
  `+build` identifiers up to 64 characters), while refusing malformed versions
  and keeping every reader/format refusal intact: `FACTS_READER_SHA256S`,
  closed schemas and `FACTS_RECORDS`, `unknown_records == 0`,
  `attribution_complete is True`, reviewed SHA binding, envelope SHA-256 digest,
  live write-time origin fetch, and the sealed model projection
  (`codex_model_not_projected` / `codex_effort_not_projected`).
- `_read_implementer_facts()` records `cli_version` and `cli_version_measured`
  as sibling fields on `implementer_evidence` without mutating the retained
  `observation` (which is compared byte-for-byte against Kyle's response). When
  `cli_version_measured` is `False`, the writer emits one sanitized single-line
  `COUNTER_MODEL_FACTS_WARNING:` line on stderr (never stdout) and
  `render --required` notes `unmeasured codex cli_version=<version>`.
- `_validate_facts_evidence()` keeps the pre-#2235 6-key compatibility shape
  strictly for `cli_version == "0.167.1"` (`_FACTS_LEGACY_6KEY_CLI_VERSIONS`,
  independent of future growth of `FACTS_MEASURED_CLI_VERSIONS`) so deleting
  both version fields from a newer receipt cannot bypass measurement evidence.
  On 8-key receipts it refuses forged `cli_version_measured: true` outside
  `FACTS_MEASURED_CLI_VERSIONS`, non-boolean flags, partial keys, or
  disagreement with `observation`, while keeping a historical
  `cli_version_measured: false` valid if `FACTS_MEASURED_CLI_VERSIONS` grows
  later.
