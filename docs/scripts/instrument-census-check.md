# `instrument-census-check` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `instrument-census-check`

- instrument-census-check - derives ADR 0008's census MEMBERSHIP from `scripts/` and checks it both ways (#1060): `UNACCOUNTED` is a file named by neither the census nor the exclusions table, `STALE` a subject naming neither a live file nor a declared external subject. #1002 had already made the census COUNT derived, on the grounds that a hand-maintained number is stale from the next append onward; the ROWS stayed hand-appended, so deriving the count made an omission HARDER to see - `65` reads as "the census is current" when it only means "the table has 65 rows". Eight instruments were in neither table when this landed, among them `counter-model-receipt.py`, which then shipped carrying #1047 and #1048, the exact defect class the census exists to bound. It reds on ENUMERATION and never on coverage: an enumerated row with no control stays green, because a gate failing 59 rows on day one is switched off inside a week, which is the oscillation ADR 0009 predicts. The matching rule is the FIRST backticked token of a census row's instrument column - the same rule `scripts-inventory-check` applies to headings, and for the same reason: two looser rules were measured against the real document first, and reading every backticked token anywhere reported 13 unaccounted files of which 7 were false plus 110 non-file subjects bled in from the verdict and consumer columns. The exclusions table reads ALL its tokens, because its first column is a population where a census cell is one subject. The fourteen census subjects with no file under `scripts/` - `ruff`, `mypy`, `pytest`, `gitleaks`, `hadolint`, `make` and the `lib.*` entry points - are declared on an `instrument-census: external-subjects:` marker inside the ADR, a list that narrows and therefore fails loudly. Stdlib-only, git-free and offline, so `make verify` and the slim CI image agree; registered in `controls/instrument-census`, and row 73 of the table it checks, so it accounts for itself
- instrument-census-check typed subjects (#1276) - `make <target>` in a census or exclusions cell is the subject `make:<target>`, not `make`: under the head-word rule every make target collapsed onto one declared external, so a row for a deleted target resolved silently forever. A typed subject is validated as a target the root `Makefile` defines (STALE otherwise, and STALE naming the reason when the Makefile cannot be read). The POPULATION does not widen: only the targets a row names are checked, never every target. `INSTRUMENT_CENSUS_TYPED_SUBJECTS` counts them. `make` left the external-subjects marker because no row reads as bare `make` any more. Committed case `controls/instrument-census/cases/bad-stale-make-target` (a `make nosuch` row) is clean on the pre-#1276 gate and STALE now; `good-accounted` carries a `make verify` row so the typed path is exercised where it must not fire
- instrument-census-check #1268 - rows are the CENSUS TABLES' (`census_rows`: every table whose header is `| # | instrument | verdict ...`, each to its first non-table line; a comment-only line inside a table no longer ends it), so a numbered row in any other table - the Retired table included - cannot join the census. EVERY census table, not the first: kyle's ADR 0005 splits its census into four, and reading only the first gave kyle 24 of 78 rows (measured on this branch before it shipped). A duplicate row number across the census and Retired tables is `DUPLICATE_ROW`. RULING R2: a `### Retired, with the issue that retired it` table - a retired row keeps its number (never reused), may name an absent file (not STALE), is `RETIRED_LIVE` if it names a live one, and is outside the denominator. Rows 32 (`project-next-vendor.py --upstream`, #1069) and 45 (`hadolint`, #943) moved into it, replacing the gap comment, the numbering gaps and the retirement paragraph. The table is the one under its section with the `| # | instrument | retired by |` header: no section is `absent`, a section with no such table is `RETIRED_UNREAD` (a finding - not zero retirements)
- instrument-census-check #1671 - the census is DATA at `controls/census.md`; ADR 0008 keeps the rule and carries no table. `resolve_adr` (still the one resolver all three readers share) tries the data file, then the decision record, then another repository's single matching record, so kyle's in-record census resolves unchanged. A data file WINS OUTRIGHT: a table left in the record beside it is not read. A record emptied of its table with no data file parses to 0 rows and refuses as unread. `controls/instrument-census` gained `bad-unaccounted-data-home` (a leftover record table accounts for the script the data file omits; the pre-#1671 gate scores it clean) and `good-accounted-data-home` (a table-free record; the pre-#1671 gate refuses it), and its constructed anchor resolves the same way.
- instrument-census-check typed `lib.<pkg>` subjects (#1394), the same shape #1276 gave `make:<target>` - a `lib.<pkg>` census subject (row 61, `lib.security gate`) is now validated STRUCTURALLY, against a real `lib/<pkg>/` directory, rather than requiring it stay declared an external subject forever. `lib_subject_problem` is the typed check, read in the main population loop right after the `externals` branch: a subject still DECLARED external (every OTHER `lib.*` row - the kind exists for them too, but nothing registers a marker yet) resolves there first and never reaches it, so this is additive, not a replacement. `lib.security` left the `external-subjects` marker because it now has a real registered `lib-module` control (`controls/lib-security-gate`, see check-negative-controls); row 60 (`lib.security scan`/`quick`/`deep`) shares that one subject and resolves the same way. `INSTRUMENT_CENSUS_TYPED_SUBJECTS` counts `lib.<pkg>` subjects alongside `make:` ones. A row naming a package that does not exist is `STALE`, exactly like a row naming a deleted Makefile target


## Prose preservation (#1999)

These source-indexed excerpts preserve rationale removed from the live files
at `ca8f2d78697518f84675987c375f4e16e7ebac8a`. They describe the decisions and
measurements at the time of each original comment, not current acceptance
results. Read the live source and control manifests for current contracts.
Repeated paragraphs already present in this reference are indexed rather
than copied again. Source line ranges refer to that pre-trim revision.

<a id="prose-1999-203"></a>

### controls/census.md row 1

Historical excerpt (not a current procedure):

````text
Instrument: `flow-finish-gate.sh` + `lib.cicd run` / `resume`

| 1 | `flow-finish-gate.sh` + `lib.cicd run` / `resume` | `FLOW_FINISH_GATE: ok\|warn\|skipped\|fail`, and since #1027 the exit code that carries it (0/3/4/1); since #1147 the published gate set must be accounted for, and since #1155 the resolved plan must carry every gate the built-in plan of its name declares (`fail (gate dropped from the plan: ...)`, with `null` reported as not-applicable rather than as clean). Launch-metadata decoder consistency and exact restoration are covered by `controls/cicd-environment-handoff` (AST-extracted function; malformed pairs refuse). Before-CLI-import ordering is separately checked by the entrypoint unit tests, not this registered control. The target interpreter-policy refusal is controlled by `controls/cicd-target-python` (AST-extracted policy plus owned later-effect sentinel; readable pins and authoritative override remain ready). Maintained real-runner tests separately establish zero target steps and no target effect; the extracted control alone does not establish execution-loop ordering. Opt-in suite admission is covered by `controls/flow-finish-coordination`: refused supervisor starts no gate work, held supervisor runs the green fixture, and the unmodified pre-opt-in caller misses refusal. This does not establish service renewal or process stopping. Three original registered controls: `controls/flow-finish-gate` (Makefile fallback, af348f8), `controls/flow-finish-gate-declared-gates` (runner lane accounting, af348f8) and `controls/flow-finish-gate-plan-reconciliation` (manifest-vs-declaration, e7c8708 - a separate registration because that anchor DETECTS the declared-gates control's known-bad input and would score it INERT) and `controls/flow-finish-gate-subsumption` (a not-run record cannot coexist with a pass, 529d470). The RESUME side is covered by `controls/flow-finish-gate-resume` (#1166), the first control here whose cases span two runner invocations - the defect is unreachable in one, so each case carries its own two-phase driver, and its `good_exit` is 3 because a resumed run in a non-git case tree correctly warns about the one step it carries. Its anchor is CONSTRUCTED and reproduces the fix the issue body itself prefers: settle each NOT_RUN record from the persisted `not_run_reason` instead of re-deriving, which reports `subsumed` over a lint the resumed tree's `verify` no longer runs. THE REVIEW OF THAT FIX IS THE ROW'S OWN LESSON: reopening only NOT_RUN records left a REPLAYED step that FAILED sitting below the resume frontier, and the third invocation then reported success over a still-broken lint - so the repair for a rejected GREEN retry produced an accepted RED tree, a false positive grown from the fix for a false negative. Every UNSETTLED status is reopened now (NOT_RUN, FAILED, PENDING; only SUCCESS, SKIPPED and SUBSUMED settle a record) and the frontier never retreats. The control did not catch it and could not have: its cases end at the second invocation, and the defect needs a third. That bound is why the counter-model step is not redundant with a registered control - they fail in different directions. The subsumption DERIVATION is covered too, by `controls/flow-finish-gate-derivation` (a `verify:` naming test and typecheck but not lint, with lint broken; constructed assume-subsumption anchor). SINCE #1165 THAT DERIVATION IS GATED ON A POSITIVE, CLOSED GRAMMAR rather than on reading make's answer, and the reason is the count: two counter-model passes produced FIFTEEN findings against the answer-reading version - an inactive `ifeq`, an empty `MAKECMDGOALS`, a `MAKEFLAGS`-sensitive conditional, a recursive `$(MAKE)` whose child database prints first, a target-specific variable, an escaped `#`, an escaped space, a `$(error)` that still prints a partial database, an unchecked aggregate command, a newline-permissive allowlist, an ignored step environment - every one of them a quality gate recorded as covered while never running, and every one a construct nobody had listed. A list of forbidden constructs can only name what someone already imagined, so the set is now what is ALLOWED and it is closed; anything outside it refuses by construction, names the line and the construct, and every gate runs. The control's `bad-step-command-mismatch` case was WITHDRAWN in the same change after the second pass showed it detected through an unrelated pydantic ImportError rather than through subsumption - deleting the command check would not have changed its verdict - and command equivalence is now covered by unit tests and named as NOT control-covered in control.json, because a case that detects for the wrong reason reports coverage that does not exist. That control could not exist until #1163: no control whose gate path reached `lib.cicd` could run in the negative-controls image, because `lib/cicd/__init__.py` re-exported sixteen submodules eagerly and `cli.py` imported seven more at module scope, several reaching `.config`, which imports pydantic - and that image has neither pydantic nor a virtualenv. Deferring both made `python3 -m lib.cicd` start on the stdlib alone. VERIFIED AS A WHOLE CONTROL under the pinned image digest with `--network none` and a read-only workspace: both cases and the anchor, PASS, with pydantic confirmed absent and the workspace confirmed unwritable in the same run. The case is copied to a scratch directory first because the runner writes `<project_root>/.claude/runs/<run_id>.json` after every step - measured, and the only write it makes into the tree ; since #1783 an armed BASHPID guard confines the exit marker, coordination status and cleanup to the owning shell; `controls/flow-finish-gate-owner` injects the pre-exec child fork window for three signals and reports unavailable tracing explicitly (Bash without BASHPID remains unguarded) ; since #1768 existing CPP environments on a different minor or with unverified interpreter evidence are refused before uv (`controls/flow-cpp-runtime`), with a named explicit rebuild opt-in for verified mismatches ; since #1452 `--enrolment-only` (`controls/counter-model-enrolment-ci`) exits ok/fail/undecidable (0/1/5) on the counter-model enrolment line alone, and undecidable is never a pass | the Step-5 commit, push and PR; the Step-6 re-gate; the same gate in kyle and CxPP; since #1452 the CI `counter-model-enrolment` step, which decides whether a pull request can merge | G, X |
````

<a id="prose-1999-204"></a>

### controls/census.md row 6

Historical excerpt (not a current procedure):

````text
Instrument: `flow-worktree-claim.sh`

| 6 | `flow-worktree-claim.sh` | `FLOW_CLAIM: self\|held\|free` | take-over and removal decisions across sessions. Committed controls in `tests/test_flow_worktree_claim.py`: `test_shared_pid_different_session_keeps_claim` requires `held` and preserves the lock/worktree for different sessions sharing one live PID/start witness; `test_our_own_live_claim_is_still_self` and `test_shared_pid_without_session_identity_remains_self` pin same-session and legacy fallback. Restoring PID fall-through makes all three different-session actions fail (#1563). These are pytest cases, not a registered `controls/` harness. Registered control `controls/flow-worktree-claim` (#1726): a recycled pid and a zombie owner must read `stale`, a live owner `held`; its historical anchor is the helper before #1032, which calls both held | X |
````

<a id="prose-1999-205"></a>

### controls/census.md row 8

Historical excerpt (not a current procedure):

````text
Instrument: `flow-worktree-sweep.sh`

| 8 | `flow-worktree-sweep.sh` | five conditions per worktree; `SWEEP_WORKTREE:` | removal of other sessions' checkouts (ADR 0006). Registered control `controls/flow-worktree-sweep` (#1281): one worktree meeting all five conditions must be reported `removable`, and five neighbours that each break one (dirty, a commit beyond the merged head, a process inside, no PR, an open PR) must not - deleting the dirty, unpushed or occupied skip each turns the control BLIND, measured. Its anchor is CONSTRUCTED (the gate with a bare-prefix occupancy match, the collision the gate's own comment records) and misses the known-bad worktree by reading a sibling directory's process as its own. Dry-run only: `--apply` and worktree-remove.sh's refusals are not exercised | X |
````

<a id="prose-1999-206"></a>

### controls/census.md row 10

Historical excerpt (not a current procedure):

````text
Instrument: `flow-ci-status.sh` (`controls/flow-ci-status`, `controls/flow-ci-status-cancellation`, `controls/flow-ci-status-stalled`, `controls/flow-ci-credential-pair`, `controls/flow-ci-status-wait`, `controls/flow-ci-status-boundary`)

| 10 | `flow-ci-status.sh` (`controls/flow-ci-status`, `controls/flow-ci-status-cancellation`, `controls/flow-ci-status-stalled`, `controls/flow-ci-credential-pair`, `controls/flow-ci-status-wait`, `controls/flow-ci-status-boundary`) | `FLOW_CI_STATUS` (since #1552 including the terminal `stalled`: running past the repo timeout + grace); on failure `FLOW_CI_FAILURE_ORIGIN: code\|precode\|canceled\|mixed\|unknown`, where a failed step is pre-code by its `clone` type or, since #1411, by exit code 75 (`EX_FETCH_FAILED`) from a `*-stage` step (a stager that could not fetch) - an absent exit code is never read as 75. Since #1644, mismatched partial credential sources refuse before HTTP and report unknown without leaking either token; complete and matching pairs remain usable. Since #1684, under `--wait` a found pipeline with an unreadable status is polled rather than ending the wait, and a wait that ends `unknown` (exit 2) or expired (exit 5) is never exit 0 Explicit public planning and worker context; fallback unknown/not-found exits 2, stalled automation exits 1, invalid refs stop before requests, and valid-ref wait expiry retains 5. Isolated pre-change bundle misses all approved boundary cases | Step 7a deploy-or-stop | G |
````

<a id="prose-1999-207"></a>

### controls/census.md row 13

Historical excerpt (not a current procedure):

````text
Instrument: `delegated-run-check.sh`

| 13 | `delegated-run-check.sh` | `DELEGATED_RUN_STATUS` | whether a `/codex:*`, `/qwen:*`, `/gemma:*` run is treated as success (#892). Registered control `controls/delegated-run-check` (#1265): a failed tool call nested 8 and 50 levels deep must be COUNTED (`DELEGATED_RUN_TOOL_ERRORS` > 0) and its succeeding twin must not. Its anchor is HISTORICAL (b935d64), whose recursive walks stopped at depth 6 and report 0 on both - the count, not STATUS, is the finding, because a failed call is deliberately not a failed run | G |
````

<a id="prose-1999-208"></a>

### controls/census.md row 14

Historical excerpt (not a current procedure):

````text
Instrument: `lane-serveability-check.sh`

| 14 | `lane-serveability-check.sh` | `LANE_SERVE_STATUS` | whether `/qwen:auto` and `/gemma:auto` delegate at all (#921). Registered control `controls/lane-serveability-check` (#1281): a stub `curl` on PATH answers the gate's real request from files, so a 500, two error-bearing 200s and two dropped connections must be `dead`/`unreachable` and a generated token `serving`. Its anchor is CONSTRUCTED from the pre-#895 registration check (/api/version + /api/tags) and answers `serving` on every bad case. It proves response CLASSIFICATION, not transport; CI has python3 and no curl, which is why the stub is used rather than staging a curl | G |
````

<a id="prose-1999-209"></a>

### controls/census.md row 16

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-registry.sh`

| 16 | `flow-wave-registry.sh` | `FLOW_WAVE: registered\|...` | role-to-address resolution by a different session. Registered control `controls/flow-wave-registry-takeover`; #1762 work-reset refusals: `controls/flow-wave-reregister-work` (independent active-lane/observation loss witnesses, locked unchanged-on-refusal, per-guard mutation tests) (#1014 Part 2) on the TAKEOVER guard: a role held by a session on ANOTHER host must be `refused` without `--force` (the registry cannot observe a remote pid, so the holder is `unknown`, not proven gone), while `--force` and a same-host dead holder still take it. The remote fixtures record a pid that is ALIVE on this host, so a gate consulting the local process table would refuse for the wrong reason. Its anchor is HISTORICAL (e1dc763), which read a remote holder as `stale other-host` and answers `registered` identically on all three cases. (The #1190 lane-overlap control, `controls/flow-wave-registry`, covers `list`, not this guard.) The #1562 `close` deletion gate has committed live-role, consuming-watcher (including force), and archive-verification-failure controls in `tests/test_flow_wave_close.py`; the clean retirement case checks the archive, removed key/directory and untouched remaining wave. | X |
````

<a id="prose-1999-210"></a>

### controls/census.md row 17

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-lexicon.sh`

| 17 | `flow-wave-lexicon.sh` | `FLOW_LEXICON` accept/reject of a transition token | the wave protocol acting on the message. Registered control `controls/flow-wave-lexicon` (#1189): a `GATE: HOLD` whose reason was written as prose beneath the token was ACCEPTED and stored as `(no reason given)`, so the hold stayed enforced while its argument was lost; it is now refused. Its anchor is HISTORICAL (c5b1c5e) and answers `ok` identically on the bad and good cases | X |
````

<a id="prose-1999-211"></a>

### controls/census.md row 18

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-plan.py`

| 18 | `flow-wave-plan.py` | the startable set and path-contention index; since #1189 the ledger reader also reports how many rulings named a subject it cannot plan against, so a skipped entry stays distinguishable from a file that never held one | which issues an orchestrator hands out. Registered control `controls/flow-wave-plan` (#1189): one ruling whose subject is not an issue number used to make `int()` raise and the WHOLE ledger be rejected, so a hold stopped being enforced because of an entry that had nothing to do with it. Its anchor is HISTORICAL (250d56f) and misses the known-bad input by refusing the ledger - which the runner must score as a MISS and not as `unavailable`, since the pre-fix planner looked at a readable file and discarded it | X |
````

<a id="prose-1999-212"></a>

### controls/census.md row 27

Historical excerpt (not a current procedure):

````text
Instrument: `check-negative-fixture-preconditions.py`

| 27 | `check-negative-fixture-preconditions.py` | `negative-fixture: ok - N wholesale PATH replacement(s) in M of K test file(s) are in functions that assert a precondition`, followed by its `not inspected:` scope line; a finding line naming the unasserted sites; and since #1180 `negative-fixture: UNKNOWN - ` when any test file could not be parsed. THE ROW'S QUOTED MESSAGE WAS STALE UNTIL #1180: it carried the pre-#933 wording `ok - every constructed absence ...`, which is the ANCHOR's line and not the gate's, under an annotation describing the overclaim #933 had already fixed - a census row reading true and being false, which is the defect class this ADR exists to bound. When UNKNOWN fires it is the SOLE verdict marker: findings from readable files still print, as labelled diagnostics, but are not scored, because a run holding an unexamined file cannot support a coverage claim and `detect_signal` is how the harness scores a successful detection. The trade is recorded at the decision site - a masked marker is recoverable, a refusal scored as a detection certifies a blind instrument as sighted. Registered control `controls/check-negative-fixture-preconditions` (anchor eae94b5), whose two `unknown-*` cases each declare `anchor_expect: clean` with a reason: the frozen anchor has no survey and no refusal branch at all (measured: zero occurrences of `unparseable`, `UNKNOWN` or `files_scanned`), so it answers `ok` over a population it never established | `make verify`; CI `validate` | G |
````

<a id="prose-1999-213"></a>

### controls/census.md row 37

Historical excerpt (not a current procedure):

````text
Instrument: `skills-check.py`

| 37 | `skills-check.py` | name conformance to the Agent Skills spec, trigger vocabulary reachable from `description`, provenance, references, and mirror parity with a SKIPPED count (#1034) | the canonical-surface rules by `tests/test_skills_check.py::test_real_repo_skills_are_valid_without_host_managed_state` in `make test` / CI `validate`; `make skills-check` itself is deliberately in NO gate (#1028: it compares host-local managed installs under `.agents/skills`, so wiring it into `verify` would fail a merge for an environment reason), and the managed-mirror half is consumed only by `install-drift.sh`. `make verify`'s closing report now names it as unexamined, with that reason | G |
````

<a id="prose-1999-214"></a>

### controls/census.md row 40

Historical excerpt (not a current procedure):

````text
Instrument: `make verify` as an aggregate

| 40 | `make verify` as an aggregate | the AND of its prerequisite list | the operator running it under the CLAUDE.md directive "after any fix, verify through the full pipeline with `make verify`" - no lifecycle command invokes it (finish uses `flow-finish-gate.sh`, deploy the runner's plan); its own failure mode is a sub-gate silently dropped from the list, which no member row can see | G |
````

<a id="prose-1999-215"></a>

### controls/census.md row 43

Historical excerpt (not a current procedure):

````text
Instrument: the test suite, as one instrument (`pytest` via `make test` / CI)

| 43 | the test suite, as one instrument (`pytest` via `make test` / CI) | exit code, the zero-collected case (#621), and - since #1086 put it on `-n` - the COLLECTED COUNT, because a green over a smaller population prints the same colour as a green over the whole one | `make verify`; the finish gate; CI | G |
````

<a id="prose-1999-216"></a>

### controls/census.md row 63

Historical excerpt (not a current procedure):

````text
Instrument: `check-negative-controls.py` (CI `negative-controls` with `--strict`; `make negative-controls`, in `verify`, with `--strict --allow-unavailable`)

| 63 | `check-negative-controls.py` (CI `negative-controls` with `--strict`; `make negative-controls`, in `verify`, with `--strict --allow-unavailable`) | per-gate `PASS\|BLIND\|INERT\|UNRESOLVED\|UNPROVEN\|UNSIGNALLED\|UNAVAILABLE`, then `negative-controls: ok - N of M enumerated instruments ... discriminate` plus a NAMED list of any UNEXAMINED controls, or a non-zero refusal. `UNAVAILABLE` (#1117) is the gate's own tool being absent - an environment fact rather than a claim about the control, tolerated only under `--allow-unavailable` and never silently: bare `--strict`, which is what CI passes, still fails on it. `UNSIGNALLED` also arises on the GOOD side since #1350 (2026-09-28): a control may declare `good_signal`, and a run at `good_exit` without it is not GOOD - so a gate whose clean answer is a warn is judged by WHICH warn. The harness's own red case for that branch is `controls/check-negative-controls` case `bad-good-exit-wrong-warning` (its 3a90f96 anchor, which scores by exit code alone, misses it). Since #1732, under `--verify-provenance` a HISTORICAL anchor is byte-compared with the commit it names: `NEGATIVE_CONTROL_PROVENANCE: ok`, `MISMATCH`, or `UNCOMPARED` when the commit cannot be reached (it read `unverified` before, the word for an anchor with nothing to compare), with `--strict` failing on the last two; committed cases in `controls/check-negative-controls-provenance` | CI at `.woodpecker.yml`, and `make verify`, both of which let work through on its verdict; read by other sessions and other repos without re-derivation (#964, #981). TWICE-CORRECTED, and the sequence is the point. This cell named `make verify` for months while no `negative-controls` target existed at all; #1028 corrected it to CI-only and added the target deliberately OUTSIDE `verify`, because the harness could not then tell "UNSIGNALLED because the tool is absent" from "UNSIGNALLED because the gate stopped signalling" and a host without gitleaks, shellcheck or jq would have failed the gate for an environment reason. #1117 split that distinction out and put the target IN `verify`, so the consumer is real now in a way it was not when it was first written down. A census cell asserting a consumer that does not exist is how #1028's own premise came to be written down as settled | G, X |
````

<a id="prose-1999-217"></a>

### controls/census.md row 65

Historical excerpt (not a current procedure):

````text
Instrument: `dependency-audit.py` (`make dep-audit`, CI `dependency-audit`)

| 65 | `dependency-audit.py` (`make dep-audit`, CI `dependency-audit`) | `dependency-audit: ok - N file(s) examined (source=walk\|capture), M package(s), G gating finding(s), S stale allowlist line(s)`, or `DEP-AUDIT-FINDING:` / `DEP-AUDIT-STALE:` (exit 1) / `DEP-AUDIT-UNKNOWN:` (exit 2) | CI at `.woodpecker.yml`, which lets work through on its verdict and does not re-derive it. NOT `lib/security/modules/pip_audit.py`, which is a different instrument with a different consumer: that adapter runs only inside `/security:scan`, skips silently when the binary is absent, and reads a `requirements.txt` this repository does not have (#961) | G |
````

<a id="prose-1999-218"></a>

### controls/census.md row 74

Historical excerpt (not a current procedure):

````text
Instrument: `stash-worktree-guard.sh`

| 74 | `stash-worktree-guard.sh` | refusal on `git stash push` from a linked worktree, exit 1 aborting the ref transaction; `STASH_GUARD: installed\|current\|stale\|absent\|foreign\|unsupported\|disabled\|error` on the installer lane, where `disabled` is a RECORDED OPT-OUT and exits 0 - a settled user choice, not a fault an automatic caller repairs | THE CALLER, at the moment of the stash - and nothing re-derives it: a permitted push is indistinguishable from a safe one, which is how #1056's worker popped another session's work. Bounded to `push`: on `pop`/`drop` git removes the entry BEFORE the hook can veto, so the guard deliberately stays silent there and its silence is not approval. Installed automatically by `flow-start-resolve.sh --verify` (every worktree, every lane), `/cpp:init` and `/cpp:update`; all three consume the verdict ADVISORILY and fail open, so none can fail the step it runs in (#1056) | G |
````

<a id="prose-1999-219"></a>

### controls/census.md row 75

Historical excerpt (not a current procedure):

````text
Instrument: `toolchain-provenance.sh`

| 75 | `toolchain-provenance.sh` | `TOOLCHAIN_PROVENANCE: current\|behind\|ahead\|diverged\|unknown`, with `behind`/`ahead` as NUMBERS and `-` where nothing was measured | `install-drift.sh` prefixes every install-parity verdict with it, and `flow-wave-registry.sh register` emits it to the orchestrator - a DIFFERENT session, which cannot re-derive which checkout this one executes. Nothing downstream recomputes the gap; #1029's 21-commit case ran eleven hours on a green toolchain nobody had measured (#1029) | G, X |
````

<a id="prose-1999-220"></a>

### controls/census.md row 76

Historical excerpt (not a current procedure):

````text
Instrument: `checkout-readers.sh`

| 76 | `checkout-readers.sh` | `CHECKOUT_READERS: stale\|busy\|clear\|unknown`, plus `CHECKOUT_READERS_UNREADABLE: <n> (<m> same-user)` on every verdict whenever anything was uninspectable | THE OPERATOR SEQUENCING A PULL, and often not the session that ran it. `clear` is the declared safe moment; `stale` names the pids to re-arm. Nothing re-derives either - a pull made at an unsafe moment is indistinguishable from a safe one afterwards, which is the whole failure (#1029) | G, X |
````

<a id="prose-1999-221"></a>

### controls/census.md row 78

Historical excerpt (not a current procedure):

````text
Instrument: `deletion-accounting.sh`

| 78 | `deletion-accounting.sh` | `DELETION_ACCOUNTING_LINES:` / `_FILES:` / `_BLINDSPOT:`, then `DELETION_ACCOUNTING_FINDING: <n> deleted line(s) across <m> file(s)` (exit 1) or `deletion-accounting: ok - 0 deleted line(s)` (exit 0); `unknown` on every axis at exit 2, because "I examined nothing" and "nothing is deleted" must not share a verdict | A HUMAN OR AGENT ABOUT TO PUSH, and nothing downstream re-derives which lines a branch deletes: `git log --oneline origin/main..HEAD` shows one commit with your message, two-dot and three-dot diffs are identical after a `reset --soft` onto a moved ref, and a green suite cannot object to work that is absent. Not wired into any gate - its verdict is read by the person who ran it (#1031) | G, X |
````

<a id="prose-1999-222"></a>

### controls/census.md row 79

Historical excerpt (not a current procedure):

````text
Instrument: `check-consolidation-ledger.py` (`make consolidation-ledger-check`, CI `consolidation-ledger-check`)

| 79 | `check-consolidation-ledger.py` (`make consolidation-ledger-check`, CI `consolidation-ledger-check`) | `LEDGER_MISSING: cxpp#<n>` per finding, then `check-consolidation-ledger: ok - all N open entry(ies) ... have a row` | the Codex-consolidation children #1069-#1076 read `.specify/specs/codex-consolidation/ledger.md` to decide what may be moved, adapted or retired, and #1076 reads it to decide whether codex-power-pack may be ARCHIVED. Nothing downstream re-derives it: a capability with no row is not reported as undecided, it is never considered again. Read by other sessions and by the other repository, so both halves of the bound apply (#1068) | G, X |
````

<a id="prose-1999-223"></a>

### controls/census.md row 80

Historical excerpt (not a current procedure):

````text
Instrument: `pytest-workers.sh` (`make test`, CI `validate`)

| 80 | `pytest-workers.sh` (`make test`, CI `validate`) | the resolved integer on stdout and `pytest-workers: -n <N> (source: ...)` on stderr; `pytest-workers: REFUSED` and exit 2 on `auto`, a non-integer, or 0 | `make test` and the CI `validate` step, which pass the number straight to `-n` and never re-derive it. Its refusal is the only thing standing between a host-set `PYTEST_WORKERS=auto` and 24 workers per invocation on a box already carrying up to nine concurrent suites (#640, #1086). Its committed two-sided case is `tests/test_pytest_worker_cap.py` rather than `controls/`: the harness hands a gate a case DIRECTORY and this gate's whole input is an environment variable | G |
````

<a id="prose-1999-224"></a>

### controls/census.md row 82

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-mailbox.sh` `supervise`/`__supervise_daemon`

| 82 | `flow-wave-mailbox.sh` `supervise`/`__supervise_daemon` | `FLOW_MAILBOX: supervising\|duplicate` (exit 0/4) from the lifetime-flock ownership check | whether a session believes a role already has a live supervisor and skips arming its own, across sessions - a distinct verdict contract from row 15's `watch armed\|deaf` (a different question: not "is a listener running" but "did MY attempt to become one succeed"). Fixed under #1033 to close the fd-inheritance gap that let an orphaned child of a SIGKILLed daemon keep the flock held after its owner no longer existed, so `duplicate` stopped being trustworthy exactly when it mattered most | X |
````

<a id="prose-1999-225"></a>

### controls/census.md row 83

Historical excerpt (not a current procedure):

````text
Instrument: `counter-model-uniformity-check.py`

| 83 | `counter-model-uniformity-check.py` | `UNIFORMITY-OK:` / `UNIFORMITY-FINDING:` / `UNIFORMITY-UNKNOWN:`, always with `examined=<n> verifiable=<m> distinct=<k>` (exit 0/1/2) | THE OPERATOR deciding the disposition of the 13 landed counter-model receipts (#1048 items 1-2), which will not independently re-derive whether the corpus's reviewer uniformity is a copied literal or a genuine constant. Advisory only - not wired into any gate or CI step in this repository, deliberately: a gating version would block on that same undecided disposition. Controlled at `controls/counter-model-uniformity` (#1091) | X |
````

<a id="prose-1999-226"></a>

### controls/census.md row 85

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-registry.sh` `list --any-live`

| 85 | `flow-wave-registry.sh` `list --any-live` | `FLOW_WAVE_ANY_LIVE=yes\|no-roles-ended\|no-roles-registered\|undeterminable` (exit 0/1/1/2) | `flow-wave-mailbox.sh`'s `__supervise_daemon`, which acts on `no-roles-ended` by releasing its lifetime flock and exiting - a decision nothing downstream re-derives, since the daemon that made it is gone. A distinct verdict contract from row 16's role-to-address resolution (a different question: not "where do I reach role R" but "is anything in this WAVE still alive at all") and from row 82's per-role supervising/duplicate ownership check (a different question again: not "did MY attempt to become the supervisor succeed" but "is there still anyone left in the wave to supervise"). `undeterminable` is its own case, not folded into `no-roles-registered`, so a registry file that exists but fails to parse cannot be misread as a genuinely empty wave (#1095) | X |
````

<a id="prose-1999-227"></a>

### controls/census.md row 86

Historical excerpt (not a current procedure):

````text
Instrument: `check-version-consistency.py`

| 86 | `check-version-consistency.py` | `ok - N location(s) agree`, mismatches, or `UNKNOWN` (exit 2) when derived locations fall below `MIN_LOCATIONS`, `git ls-files` itself fails, or `git` is not on PATH at all (counter-model review, #1037: README/CHANGELOG alone could otherwise clear the floor without ever examining a tracked file; CI pipeline 2128 found the git-absence case uncaught); since #1348 also `uv.lock`'s own-project entry (name + local source), with a missing/unparseable/ambiguous/versionless entry `UNKNOWN`, kept apart from the floor | `make verify` | G |
````

<a id="prose-1999-228"></a>

### controls/census.md row 88

Historical excerpt (not a current procedure):

````text
Instrument: `check-co-authored-by-trailer.py`

| 88 | `check-co-authored-by-trailer.py` | `ok - no pinned ... trailer found`, matching lines, or `UNKNOWN` (exit 2) when `git grep` itself fails, `git` is not on PATH at all, or the eligible tracked-file population falls below its floor (counter-model review, #1037: exit 1 alone cannot tell "searched, found nothing" from "nothing to search") | `make verify` | G |
````

<a id="prose-1999-229"></a>

### controls/census.md row 89

Historical excerpt (not a current procedure):

````text
Instrument: `counter-model-reviewer-attribution.py`

| 89 | `counter-model-reviewer-attribution.py` | `ATTRIBUTION-OK:` / `ATTRIBUTION-FINDING:` / `ATTRIBUTION-UNKNOWN:`, always with `examined=<n> linked=<m> agreed=<a> disagreed=<d> ambiguous=<x> unlinked=<u> extractor_distinct=<k>` (exit 0/1/2) | THE OPERATOR deciding the disposition of the 13 landed counter-model receipts (#1048 items 1-2), which will not independently re-derive whether a receipt's stored reviewer matches the rollout that produced it. Distinct from row 83, which asks whether the CORPUS's uniformity is a copied literal; this asks whether an INDIVIDUAL receipt agrees with its own evidence, and can answer it for receipts that carry no exec-log manifest - the case row 83 records as unreachable. Advisory only, wired into no gate or CI step: its subject is a decided disposition (annotate, do not rewrite), not a condition to block on. Its own blindness refusal (`extractor_distinct <= 1` withdraws any finding to UNKNOWN) is the load-bearing half, controlled by a committed PAIR supplying the same disagreement under a discriminating and a non-discriminating extractor. Controlled at `controls/counter-model-reviewer-attribution` (#1048) | X |
````

<a id="prose-1999-230"></a>

### controls/census.md row 90

Historical excerpt (not a current procedure):

````text
Instrument: `bandit-audit.py` (`make bandit-audit`, CI `bandit-audit`)

| 90 | `bandit-audit.py` (`make bandit-audit`, CI `bandit-audit`) | `bandit-audit: ok - N file(s) examined under <roots> (source=walk\|capture), L loc, G gating finding(s) at severity>=MEDIUM, S stale allowlist line(s), B below threshold, A accepted`, or `BANDIT-FINDING:` / `BANDIT-STALE:` / `BANDIT-SUPPRESSION:` (exit 1) / `BANDIT-UNKNOWN:` (exit 2) | `make verify` and the CI `bandit-audit` step, both of which let work through on its verdict and neither of which re-derives it. NOT `lib/security/modules/` - those nine adapters carry no Python SAST at all, so `/security:scan` cannot produce this verdict and this does not duplicate it. The SUPPRESSION verdicts are load-bearing rather than decorative: a bare `# nosec` (`metrics.<file>.nosec`) and a rule-scoped `# nosec <ID>` (`metrics.<file>.skipped_tests` - a DIFFERENT field, which the first cut missed) each delete a finding before the report exists, so without both the visible ledger has an invisible twin. `skipped_tests` does NOT report a CLI `--skip`; that question is answered by pinning the argv, not by reading a metric (#962) | G |
````

<a id="prose-1999-231"></a>

### controls/census.md row 91

Historical excerpt (not a current procedure):

````text
Instrument: `verify-coverage-check.py` Its Makefile reader moved to `lib/cicd/makefile_declaration.py` in #1162 and is imported rather than defined here; the control's verdicts were captured before and after the move and are byte-identical, which is the evidence that an extraction changed no instrument. `lib/cicd/makefile.py::parse_makefile` reads the SAME module and is deliberately NOT a row of its own: its only consumers are `generate_manifest`, a generator whose output a caller reviews, and `check_makefile`, reached by the advisory `lib.cicd check` - both re-derive, which is the bound's own exclusion. What is load-bearing is the reader underneath, and that is covered here and by `check-ci-coverage.py`; the #1162 extraction put `parse_makefile` behind two controls that already existed rather than needing a third, and the move was proved by capturing both controls' verdicts before and after and requiring them byte-identical.

| 91 | `verify-coverage-check.py` Its Makefile reader moved to `lib/cicd/makefile_declaration.py` in #1162 and is imported rather than defined here; the control's verdicts were captured before and after the move and are byte-identical, which is the evidence that an extraction changed no instrument. `lib/cicd/makefile.py::parse_makefile` reads the SAME module and is deliberately NOT a row of its own: its only consumers are `generate_manifest`, a generator whose output a caller reviews, and `check_makefile`, reached by the advisory `lib.cicd check` - both re-derive, which is the bound's own exclusion. What is load-bearing is the reader underneath, and that is covered here and by `check-ci-coverage.py`; the #1162 extraction put `parse_makefile` behind two controls that already existed rather than needing a third, and the move was proved by capturing both controls' verdicts before and after and requiring them byte-identical. | `VERIFY_COVERAGE_TARGETS:` / `_EXAMINED:` / `_SCRIPTS:` / `_CENSUS:` on every run, then `UNACCOUNTED:` / `MISCLASSIFIED:` / `STALE:` / `UNDECLARED:` findings (exit 1) or `verify-coverage-check: ok - ...` (exit 0); `_CENSUS: unread` says the `not-a-checker` cross-check did not run, because unread must not read as empty | `make verify` - as a prerequisite, and again as the RECIPE that prints the closing 'what this run did NOT examine' report. Nothing downstream re-derives either: the report IS the consumer, and a report that under-names is indistinguishable from a repository with less to name. It is the only instrument that can see row 40's own failure mode - a sub-gate silently dropped from `verify`'s prerequisite list, which no member row can self-report - and the only one that asks whether a checker in `scripts/` is reachable from any gate at all (#1028). Controlled at `controls/verify-coverage` | G |
````

<a id="prose-1999-232"></a>

### controls/census.md row 92

Historical excerpt (not a current procedure):

````text
Instrument: `undeclared-import-audit.py` (`make undeclared-import-audit`, CI `undeclared-import-audit`)

| 92 | `undeclared-import-audit.py` (`make undeclared-import-audit`, CI `undeclared-import-audit`) | `undeclared-import-audit: ok - N file(s) examined under <root>/ (pruned: ...), I distinct module-level third-party import name(s), U undeclared, A accepted, S stale allow line(s); D guarded/deferred name(s) are outside this gate's question`, or `UNDECLARED-IMPORT:` / `UNDECLARED-IMPORT-STALE:` (exit 1) / `UNDECLARED-IMPORT-UNKNOWN:` (exit 2) | `make verify` and the CI `undeclared-import-audit` step, both of which let work through on its verdict and neither of which re-derives it. It is the instrument for the blind spot `dependency-audit` (row 87) structurally cannot cover: that gate asks OSV about what `uv.lock` PINS, so a package imported directly and declared nowhere is never queried and cannot appear in any advisory row however vulnerable it is. The STALE direction is load-bearing rather than decorative - an entry that accounts for nothing exits 1, and it fired on its own author's intended entry before that entry was committed (#1041). Resolution reads COMMITTED METADATA ONLY and never `importlib.metadata`, which reports what is installed and would make the verdict depend on the machine, the ambient-scan failure #1044 closed one gate over | G |
````

<a id="prose-1999-233"></a>

### controls/census.md row 94

Historical excerpt (not a current procedure):

````text
Instrument: `mutation-probe.py` (`make mutation-probe`, CI `mutation-probe`)

| 94 | `mutation-probe.py` (`make mutation-probe`, CI `mutation-probe`) | `MUTATION_PROBE_SOURCE:` / `_SANDBOX:` / `_BASELINE:` / `_POPULATION:` / `_COVERAGE:` on every run, then `MUTATION-CAUGHT:` / `MUTATION-ACCEPTED:` per declared protection, or `MUTATION-UNCAUGHT:` / `MUTATION-STALE:` / `MUTATION-INAPPLICABLE:` / `MUTATION-UNRESOLVED:` (exit 1 under `--strict`) | The CI `mutation-probe` step, which lets work through on its verdict and which nothing downstream re-derives. It answers the question `negative-controls` (row 60) structurally cannot: that gate asks whether a control DISCRIMINATES, and a battery can discriminate perfectly while covering one of an instrument's protections - #955's nine controls all passed with four protections disabled (#970). The ACCEPTED verdict is load-bearing rather than decorative in both directions: it records a gap whose control cannot be written, and reverts to `MUTATION-STALE` (exit 1) the moment a control does reach it, so an acceptance cannot outlive its reason. The declared count is NOT a coverage fraction and the summary line says so - enumerating an instrument's protections is not a mechanical question, so the number states how hard somebody looked | G |
````

<a id="prose-1999-234"></a>

### controls/census.md row 95

Historical excerpt (not a current procedure):

````text
Instrument: `flow-vantage.sh`

| 95 | `flow-vantage.sh` | `FLOW_VANTAGE_BASIS:` / `FLOW_VANTAGE_SOURCE: measured\|declared` / `FLOW_VANTAGE: host\|container\|unknown`, one exit code per verdict (0/3/4) | `flow-wave-registry.sh register` derives it once and STORES it on the role entry, and `get` / `list` serve it to the ORCHESTRATOR - a different session, on a different machine, which cannot re-derive a fact about somebody else's process. The decision it feeds inverts across the boundary: past it the mailbox is lane 1 and `SendMessage` addresses a population holding no fleet peer, so a wrong `host` is not a slower send but a silent non-delivery that returns success (#947, #958). `unknown` is a first-class third state for the same reason - the two usable signals can disagree, and a default that quietly absorbs the disagreement is how a three-state contract decays into a two-state one. Controlled at `controls/flow-vantage`, whose anchor is CONSTRUCTED: the gate is new, so there is no blind ancestor to vendor, and the vendored artifact is instead the mount-shaped check `register.md` recommended until 2026-09-16, which answers `host` on both sides of the boundary | X |
````

<a id="prose-1999-235"></a>

### controls/census.md row 96

Historical excerpt (not a current procedure):

````text
Instrument: `gate-lib.sh --check` (the module's self-check; `controls/gate-lib`)

| 96 | `gate-lib.sh --check` (the module's self-check; `controls/gate-lib`) | `GATE_LIB: ok` (exit 0) / `refused` (exit 1) / `unknown` (exit 2), the last covering BOTH a probe that died without a refusal and a probe whose answer differed between `sh` and `bash` | `make verify`, through `make negative-controls`, which lets work through on the battery's verdict and does not re-derive it. **Registered AHEAD of its consumers, deliberately.** Nothing sources `scripts/gate-lib.sh` yet, so the library half of this row - the `gate_map` / `gate_arg_value` / `gate_emit` / `gate_exit` refusals - has no consumer today and the row would be an overclaim if it named one. #1061's constraint 1 is why it is here anyway: the module is the one instrument whose fail-open would reach every migrated gate at once, so its control has to exist BEFORE the first caller rather than after. #1127 is what makes the library half load-bearing, and it does not get to add this row to its own diff. The self-check half is a real gate today and is what this row's class records | G |
````

<a id="prose-1999-236"></a>

### controls/census.md row 97

Historical excerpt (not a current procedure):

````text
Instrument: `cpp-commands-link.sh` (install and `--check`)

| 97 | `cpp-commands-link.sh` (install and `--check`) | `CPP_COMMANDS_LINK: ok\|installed\|drift\|drift-missing\|unowned\|error`, exit 0/0/1/3/4/2 | `/cpp:init` Tier 1 installs the user-scope command surface on its verdict and `/cpp:update` Step 5b runs `--check` and acts on the result - neither re-derives whether the families are actually served from this checkout. Moved here from the exclusions table by #1138 after its re-derivation reason was measured false (below). `unowned` exists because the two states `everything is linked` and `nothing is linked and every name is taken` printed the same word: measured in a kyle session container, all 18 families classify `foreign` - the substrate projects them as read-only bind mounts, and a bind mount is not a symlink this installer created - so the run reported `ok` having installed nothing. Controlled at `controls/cpp-commands-link`, whose anchor is HISTORICAL: the gate at `a144b54`, which prints `ok` on the known-bad input | G, X |
````

<a id="prose-1999-237"></a>

### controls/census.md row 98

Historical excerpt (not a current procedure):

````text
Instrument: `codex-skill-resync.sh`

| 98 | `codex-skill-resync.sh` | `CODEX_RESYNC: current\|resynced\|unavailable\|error`, exits 0/3/0/2 | `/flow:auto` Step 5 and Step 6 and `/flow:finish` re-sync the generated Codex surface on its verdict, and nothing downstream re-derives whether the mirrors match before the squash - a stale mirror reaches `main` and fails the parity gates there, which is the race those steps exist to prevent. It replaced three inline copies of a path-pattern condition that was blind to bundled-doc edits and cost two full gate cycles in two hours (#1136). Controlled at `controls/codex-skill-resync`, whose anchor is SYNTHETIC: the blind condition never lived in a file, so it is lifted from the three markdown sites at `a144b54` into an executable unchanged in substance | G, X |
````

<a id="prose-1999-238"></a>

### controls/census.md row 102

Historical excerpt (not a current procedure):

````text
Instrument: `check-ci-coverage.py` (`controls/ci-coverage`) Since #1162 it IMPORTS that reader instead of loading `verify-coverage-check.py` by file path, so this gate's population no longer depends on a sibling gate's private layout.

| 102 | `check-ci-coverage.py` (`controls/ci-coverage`) Since #1162 it IMPORTS that reader instead of loading `verify-coverage-check.py` by file path, so this gate's population no longer depends on a sibling gate's private layout. | `CI_COVERAGE_PREREQUISITES:` / `CI_COVERAGE_STEPS:` on every examined run, then `UNDECLARED:` / `MALFORMED:` / `ABSENT-STEP:` / `ORPHANED-CLAUSE:` findings (exit 1) or `check-ci-coverage: ok - N verify prerequisite(s) dispositioned against M pipeline step(s): R run in CI, E excluded` (exit 0); `check-ci-coverage: UNKNOWN - derived 0 prerequisites` / `0 steps` (exit 2) when a population came back empty, which an accounting gate must not print `ok` over | `make verify`, through `make ci-coverage-check`, and the CI `ci-coverage-check` step - both let work THROUGH on its green and neither re-derives whether a gate is dispositioned against CI. It is the only instrument that reads the `verify:` prerequisite list AGAINST `.woodpecker.yml`: #1146 found 27 gates in `verify` and 16 in the pipeline with nothing in the tree able to say so, and #1144 merged green over one of the eleven, leaving `main` red from the moment it landed. A declaration is a CLAIM, so both sides are read - `ci: runs <step>` naming a step the pipeline has not got reds by name. `ORPHANED-CLAUSE` names, by file and line, a `## ci:` written on its own line rather than on the directive: such a line reads as a declaration to a human and is invisible to a gate parsing only directives, which is this row's own subject one level in, and the `UNDECLARED` it would otherwise surface as is a false diagnosis. The gate is a MEMBER OF ITS OWN POPULATION and declares `ci: runs ci-coverage-check` on itself; a check auditing "does CI run what verify runs" that is itself absent from CI is the class it audits. Sibling of row 91 rather than a branch inside it: that verdict already stands for two populations and calls itself a tripwire, and this is a per-prerequisite enumeration over a third pair. Controlled at `controls/ci-coverage`, whose anchor is CONSTRUCTED: the declaration-COUNTING framing this issue itself used at `a9408bc` before the gate existed | G |
````

<a id="prose-1999-239"></a>

### controls/census.md row 103

Historical excerpt (not a current procedure):

````text
Instrument: `host-surface-observe.py` (`controls/host-surface-observe`)

| 103 | `host-surface-observe.py` (`controls/host-surface-observe`) | `host-surface-observe: ok - N member(s) ran twice against a sandboxed HOME and wrote nothing they did not declare` (exit 0) / `UNDERSTATED - <script> wrote surfaces it did not declare` / `FALSE CLAIM - <script> declares ~/<surface> certified=observed, but this run did not observe it` / `UNCLASSIFIED - <script> is in the derived population with no observable/escapes decision; it was NOT run` / `REFUSED - <cause>`, where the cause is a sandbox problem, git containment that could not be established (#1182), a classification file at the repository root, an unclassified member, or a member that could not be run / `UNEXERCISED - <script> declares N surface(s) and produced none` (exit 1), plus two non-failing states that must stay visible: `unobserved - <script> declares ~/<surface>, which no invocation here reaches` and `unresolved - <script> declares its surface unresolved`, the second because reading `unresolved` as `none` converts an absence of evidence into a positive certification | `make verify`, through `make host-surface-observe`, which lets work through on this gate's verdict. Its OTHER consumer is the `certified=` field itself: this is the only instrument that can move a declaration from `authored` to `observed`, and a consumer reading `host-surface-check.py --manifest` weighs the two differently - that is the point of having two. Nothing downstream re-derives whether a declaration is COMPLETE; `host-surface-check.py` (row 99) checks only that one EXISTS and prints that bound in its own verdict, so an understatement is invisible to every static reading of the manifest and to the drift gate a consumer inherits from it. The `certified=observed` values are themselves re-derived here on every run - a surface claiming `observed` that a run did not observe reds - which is what keeps the field a measurement rather than a label | G, X |
````

<a id="prose-1999-240"></a>

### controls/census.md row 104

Historical excerpt (not a current procedure):

````text
Instrument: `check-behavioral-eval.py` (`controls/behavioral-eval`)

| 104 | `check-behavioral-eval.py` (`controls/behavioral-eval`) | `behavioral-eval: pass` (exit 0) / `failure` (1) / `absent` (2) / `unreadable` (3) / `forged` (4) / `inconclusive` (5); usage 64, deliberately not argparse's 2, which is `absent`. Exactly one verdict maps to 0, per the rule `gate-lib.sh` states - restated and TESTED here because gate-lib enforces it only for shell gates and this one is Python. `forged` is a record whose declared `status` does not follow from its own `criteria`; it is well-formed and parses, so only re-derivation catches it. A non-boolean `mandatory`, a foreign `kind` and an unhashable enum value are refused as `unreadable` - each previously produced a confident wrong answer (a clean `pass`, a `pass` about another population, and an uncaught TypeError exiting 1 as `failure`) rather than noise. | A human reading `make verify` and the CI step output. Nothing re-derives it. | gate |
````

<a id="prose-1999-241"></a>

### controls/census.md row 106

Historical excerpt (not a current procedure):

````text
Instrument: `step3-record-guard.sh` (`controls/step3-record-guard`)

| 106 | `step3-record-guard.sh` (`controls/step3-record-guard`) | `step3-record-guard: REFUSED - <reason>` on stdout with exit 2, or silence with exit 0. A PreToolUse hook: in a flow worktree whose branch is `issue-<N>-<slug>`, an edit is refused unless `docs/flow-runs/issue-<N>.md` exists AND records `Approval: granted`. Exactly one exemption - the record's own path, keyed on the ISSUE NUMBER and not the directory - because the record is written BY an edit and a guard without it deadlocks every run on its first edit | the EDIT ITSELF, which the harness blocks on a non-zero exit; nothing downstream re-derives it. BOUNDED, and the bound is wider than the instrument: it establishes an ARTIFACT is present, never that an APPROVAL occurred, and only on the tool paths it is matched against. It does NOT enforce #775 - meeting that needs /flow:auto to record Step 3 where a hook can read it before the first edit, which is a command-document change and the named residual. In THIS fleet coverage is near zero because sessions are steered to edit through Bash heredocs rather than Write/Edit, and that blindness is committed as a CASE rather than asserted so a change in the steer or the matcher flips it; where CPP ships it, coverage is genuinely useful | G |
````

<a id="prose-1999-242"></a>

### controls/census.md row 107

Historical excerpt (not a current procedure):

````text
Instrument: `maintain-loop-indicator.py` (`controls/maintain-loop-indicator`)

| 107 | `maintain-loop-indicator.py` (`controls/maintain-loop-indicator`) | `maintain-loop: median <d>d to file, over N of M finding(s) (P% attributable, X excluded as dismissed, Y UNDETERMINED)` (exit 0), or `maintain-loop: population is EMPTY` (exit 0, an OBSERVED zero), or `maintain-loop: UNKNOWN - <reason>` (exit 2). THE PARTITION IS THE METRIC, not a number with a denominator attached: the median is computed over the attributable subset only, which on the real population is a minority, and a median presented as the headline would claim more than its input supports. UNDETERMINED is never folded into the denominator and never renders as zero. Three input states are separately registered because #1085 turns on them - an OBSERVED empty population (lists present and explicitly `[]`) reports zero and exits 0, while a ZERO-BYTE capture (what a failed `gh ... > capture.json` leaves), unparseable JSON, and a document that never declares its population are each UNKNOWN. The friction ledger is in the POPULATION but UNDETERMINED BY CONSTRUCTION: measured across every record, its keys carry no filing linkage, and matching on signal text would be inference dressed as measurement. NO BAND is proposed or implied; #1085 defers thresholds and ADR 0009 governs the first one. The control declares NO `detect_signal` - a reporter has no finding to mark, so the marker requirement is carried by `unknown_signal` (#1085 harness follow-up). Anchor is CONSTRUCTED (`constructed-inbox-without-indicator.py`) because the instrument is new: it reproduces "CPP has the inbox and not the indicator" by counting the population and computing no delay. Its most instructive case is `unknown-undeclared-population`, where it exits 0 with `0 finding(s) recorded` over a document declaring no population - an unread input rendered as a confident zero, which is why that case carries `anchor_expect: clean` | a person reading the maintain-loop baseline; nothing downstream re-derives it | G |
````

<a id="prose-1999-243"></a>

### controls/census.md row 109

Historical excerpt (not a current procedure):

````text
Instrument: `qa-regression-export.py` (`export` and `run`)

| 109 | `qa-regression-export.py` (`export` and `run`) | `export`: `QA_REGRESSION_EXPORT: ok\|bad-spec\|bad-config\|missing-prerequisite\|not-enabled\|exists` (exit 0/2/2/3/5/6); `run`: `QA_REGRESSION_RESULT: passed\|reproduced\|unavailable\|error` (exit 0/1/4/5). The four `run` verdicts exist because the runner's own two cannot tell an unreachable app from a reproduced bug, and a zero-test green is `error`, never `passed` (#1291). No `controls/` registration, like rows 3-5 and 108: the known-bad classification and refusal cases are in `make test` (`tests/test_qa_regression_export.py`), and the behavioural red case is row 110's buggy arm | `/qa:test` Step 7b, which hands a test off as a regression test only on `reproduced` against the buggy app, and stops on `missing-prerequisite` without installing anything | G |
````

<a id="prose-1999-244"></a>

### controls/census.md row 110

Historical excerpt (not a current procedure):

````text
Instrument: `qa-regression-demo.sh`

| 110 | `qa-regression-demo.sh` | `QA_REGRESSION_DEMO: ok\|fail\|unavailable\|error` (exit 0/1/3/1) over three arms - buggy fixture `reproduced`, fixed `passed`, no app `unavailable`; `--negative-control` serves the fixed app to the buggy arm and exits 0 only when the demo reports that arm red (`QA_REGRESSION_DEMO_CONTROL: ok\|BLIND`). The buggy arm is the committed red case, and it has fired once already: the first fixture registered one listener twice, the DOM dropped the duplicate, and the arm PASSED (#1291). Not in `make verify` (it needs node, npm, the network and Playwright's browsers); CI runs both modes in the pinned Playwright image | the `qa-regression-demo` CI step, read as "the exported test fails on the bug and passes on the fix"; nothing downstream re-runs a browser | G |
````

<a id="prose-1999-245"></a>

### controls/census.md row 112

Historical excerpt (not a current procedure):

````text
Instrument: `remote-branch-sweep.py` (`report`, `plan`, `delete`)

| 112 | `remote-branch-sweep.py` (`report`, `plan`, `delete`) | `plan`: `SWEEP_DELETE:` / `SWEEP_REFUSED:` per branch, then `SWEEP: plan examined=<n> delete=<d> refused=<r>` (exit 0 only when every examined branch is deletable, 1 otherwise); `report`: the categorised markdown and `SWEEP: report ...` (exit 0); an unreadable API, a failed worktree scan or an unread PR listing is `SWEEP: unknown` (exit 3), never an empty clean report. Controlled at `controls/remote-branch-sweep` (#1262): one GOOD shape and seven BAD ones, anchored by a sweeper that deletes every listed branch | THE ORCHESTRATOR checking the posted #1262 report before authorising deletion, and `delete` itself, which lets deletions through; nothing downstream re-derives a deleted branch. `delete` re-derives every input per branch immediately before its push, pushes only to a verified host-and-path URL, and deletes under a git lease on the tip | G |
````

<a id="prose-1999-246"></a>

### controls/census.md row 114

Historical excerpt (not a current procedure):

````text
Instrument: `nit-store-resolve.sh`

| 114 | `nit-store-resolve.sh` | `NIT_STORE_STATUS: ok` with `NIT_STORE=<n>` (exit 0) only for an OPEN issue titled exactly "Nit Store"; `none` (exit 1) for a mapped issue that is closed or retitled, or an unmapped repository with no exact-title match; `unknown` (exit 3) when gh cannot answer or two exact matches exist. Committed cases in `tests/test_nit_store_resolve.py` (closed, retitled, unreadable, ambiguous) and `tests/test_nit_store_routing.py` (#1272, #1273) | the posting step of `/flow:finish`, `/flow:auto` Step 5b and `/codex:code_review` Step 4, which posts a finding into the number it prints; nothing re-derives it before the comment is written | G |
````

<a id="prose-1999-247"></a>

### controls/census.md row 116

Historical excerpt (not a current procedure):

````text
Instrument: `check-skill-coverage-map.py` (`controls/check-skill-coverage-map`, `controls/check-skill-coverage-map-axis1-files`)

| 116 | `check-skill-coverage-map.py` (`controls/check-skill-coverage-map`, `controls/check-skill-coverage-map-axis1-files`) | `skill-coverage-map: <skill> (<family>): <state>`, five states over `SKILL_FAMILY_MAP` (#1370): `not evaluated` (unmapped - axis work never attempted), `current` (axis 1 and axis 2 both current), `stale (content)` (axis 1 stale - EVERY file shipped under `codex/skills/<skill>/` is compared, not only SKILL.md's description/body, #1390; axis 2 is STILL COMPUTED and named in the `reason`, counter-model review 2026-10-06, but content-staleness dominates the combined `state`), `stale (dependency)` (axis 1 current, axis 2's vendored `skillc profile diagnose` result reports the skill broken), `unknown` (either axis undecidable - no snapshot, no reference, absent skill directory, missing per-file reference map, or axis 2's OWN staleness check: the vendored snapshot's recorded closure digests no longer match the current `codex/skills/<skill>/` tree, so a cached verdict is never silently reused over a closure that moved). Exit 0 only when every mapped skill reads `current`; exit 1 otherwise; `--advisory` reports without failing. NO SKILLC RUNTIME IN THIS GATE OR IN CI - axis 2 reads a snapshot vendored by the separate, never-CI, operator-run `skill-coverage-snapshot.py` (excluded below, same shape as `codex-skill-sync.py --write`), which is the one place skillc actually runs | `make verify` and a human or orchestrator reading its output, per R10 (`.specify/specs/per-skill-audit/spec.md`). Nothing re-derives axis 2 between snapshot regenerations - skillc cannot run again in CI - so a blind drift check would let a cached `intact`/`broken` verdict outlive the closure it was measured against. TWO SEPARATE REGISTRATIONS, because disabling one does not make the other's anchor blind (same shape as the flow-finish-gate family, row 1): `controls/check-skill-coverage-map` isolates axis 2's OWN staleness check - a closure that grew a file after the snapshot was recorded, with axis 1 held current, must read `unknown`, not a silently-reused `current`; its anchor is CONSTRUCTED, the real drift comparison replaced with a hardcoded empty list. `controls/check-skill-coverage-map-axis1-files` isolates axis 1's per-file check (#1390) - a changed `reference.md` with axis 2 held current must read `stale (content)` naming the file, not a silently-reused `current`; its anchor is CONSTRUCTED, the per-file comparison removed entirely (the real pre-#1390 behavior) | G |
````

<a id="prose-1999-248"></a>

### controls/census.md row 118

Historical excerpt (not a current procedure):

````text
Instrument: `codex-global-agents.py --check` (`controls/codex-global-agents`)

| 118 | `codex-global-agents.py --check` (`controls/codex-global-agents`) | `CODEX_GLOBAL_AGENTS: current\|stale\|hand-edited\|unmanaged\|absent\|overridden\|not-applicable\|unknown`, exits 0/3/3/3/3/3/5/4 | `/cpp:status` Tier 5 reports it to the owner, who does not re-derive whether `~/.codex/AGENTS.md` still carries `~/.claude/CLAUDE.md`'s rules. The two host files were hand-written separately and on 2026-10-12 contradicted each other on the Nit Store format, with Codex never given the Negative Control directive (#1441). Controlled with sandboxed homes; the CONSTRUCTED anchor is the status quo it replaces - "a Codex file is present" - and reads `current` on both bad cases | G |
````

<a id="prose-1999-249"></a>

### controls/census.md row 119

Historical excerpt (not a current procedure):

````text
Instrument: `check-md-relative-links.py` (`controls/check-md-relative-links`)

| 119 | `check-md-relative-links.py` (`controls/check-md-relative-links`) | `ok - N relative link(s) across M tracked .md file(s) resolve`, `N dead relative link(s)` naming each `path:line`, or `UNKNOWN` (exit 2) when `git ls-files` cannot list the tree, the tracked population falls below its floor, or no relative link was examined; `UNAVAILABLE` when git is not installed (#1413). Inline relative links only - URLs, fragments, images, reference-style links and backtick paths are not examined | `make verify` | G |
````

<a id="prose-1999-250"></a>

### controls/census.md row 120

Historical excerpt (not a current procedure):

````text
Instrument: `check-eval-enrollment.py` (`controls/check-eval-enrollment`)

| 120 | `check-eval-enrollment.py` (`controls/check-eval-enrollment`) | `eval-enrollment: <skill> (<family>): <state>`, every state advisory or a named refusal (#1371, ADR 0011): `advisory - evidence current` (0), `unknown` (2: absent, unreadable, unsupported schema, a missing required field, a pass-rate threshold, or a `blocking` decision), `advisory - STALE (content)` (3: the flow-check closure digest is not the evaluated one), `advisory - STALE (aged)` (4: past `review_by`), `advisory - evidence records a FAILURE` (5), `fixture population - not behavioural evidence` (6); usage 64. `--advisory` maps every printed verdict to 0; a crash still fails. Never prints assurance; the record's limits print beside every reading | `make verify` and a human or orchestrator reading it - the advisory decision itself is consumed by nobody that re-derives whether the evidence still applies, so a blind content check would let 'evidence current' outlive the skill it was measured on. The control isolates that check: a closure changed after the evidence was taken must read STALE (content); its anchor is CONSTRUCTED, `content_stale` hardcoded False. The other states are plain field reads, pinned by `tests/test_eval_enrollment.py`, each run red on a mutant | G |
````

<a id="prose-1999-251"></a>

### controls/census.md row 121

Historical excerpt (not a current procedure):

````text
Instrument: `flow-preflight.sh`

| 121 | `flow-preflight.sh` | Shared host readiness: ready, required gaps, or unknown; `controls/flow-preflight` discriminates aggregate gaps, unknown providers and wrong engines from healthy/optional-only populations | `/flow:doctor` and the readiness decision consuming its report | G |
````

<a id="prose-1999-252"></a>

### controls/census.md row 122

Historical excerpt (not a current procedure):

````text
Instrument: `flow-preflight.py`

| 122 | `flow-preflight.py` | Full or explicitly selected host observations; strict schema/population/verdict validation is exercised by `controls/flow-start-preflight` against zero-exit malformed and contradictory reports | doctor and live/start consumers of the shared report | G |
````

<a id="prose-1999-253"></a>

### controls/census.md row 123

Historical excerpt (not a current procedure):

````text
Instrument: `check-cpp-init-promises.py` (`controls/cpp-init-promises`)

| 123 | `check-cpp-init-promises.py` (`controls/cpp-init-promises`) | `cpp-init-promises: ok` (exit 0) / named `PROMISE_FINDING:` (exit 1) / unreadable population `UNKNOWN` (exit 2). Resolves CPP-supplied source expressions extracted from `cpp:init`; unknown shapes and fewer than 43 expressions fail. Generated, consumer and external targets are classified and listed, not validated | `make verify` and the CI `cpp-init-promises-check` step let work THROUGH; neither independently resolves the paths. Committed missing-helper, real unfixed hooks.json, unclassified, empty/near-empty, retirement, placeholder and escape cases plus good cases discriminate against a constructed always-green anchor. Source existence does not establish installation, permissions, registration, generated content or readiness | G |
````

<a id="prose-1999-254"></a>

### controls/census.md row 124

Historical excerpt (not a current procedure):

````text
Instrument: `lib.cicd detect --generate-makefile` (`write_makefile`, `controls/cicd-makefile-write`)

| 124 | `lib.cicd detect --generate-makefile` (`write_makefile`, `controls/cicd-makefile-write`) | Returns the written path or raises a refusal/write error; `lib.cicd detect --generate-makefile` reports the path on exit 0 and a named generation failure on exit 1. Existing entries are refused unless --force is explicit, including a competing file created after the initial check | `cicd:init` and callers in consumer repositories decide whether generation succeeded without re-deriving the overwrite authorization. Four BAD cases (file, symlink, dangling symlink, late competing file) and two GOOD cases (new file, explicit force) discriminate against a constructed unguarded writer. The control is stdlib-only; end-to-end tests separately exercise the real CLI; the historical Tier 4 wizard generator was retired by #1609 | G |
````

<a id="prose-1999-255"></a>

### controls/census.md row 125

Historical excerpt (not a current procedure):

````text
Instrument: `check-cpp-init-cicd-args.py` (`controls/cpp-init-cicd-args`)

| 125 | `check-cpp-init-cicd-args.py` (`controls/cpp-init-cicd-args`) | `cpp-init-cicd-args: ok` / named `CICD_ARGV_FINDING:`; real argparse parses literal init/helper argv without dispatch. Fewer than 1 call (host-ci after #1609 retired Tier 4 project generation) and unsupported shapes fail. Counts name the inspected population; runtime values and command behavior are unverified | `make verify` and CI consume this syntax verdict. Committed invented-flag, helper, unknown-shape, empty/floor and good cases plus a constructed always-green anchor; repairing the planted flag must stop detection. The bad flag is independent of the writer added by #1596 | G |
````

<a id="prose-1999-256"></a>

### controls/census.md row 126

Historical excerpt (not a current procedure):

````text
Instrument: `coordination-admission.sh`

| 126 | `coordination-admission.sh` | rollout decision consumed by the finish gate and merge caller; the caller refusal behavior is registered under `controls/flow-finish-coordination` in row 1 | the owner-controlled flag decides whether the existing path or service-supervised suite path executes | G |
````

<a id="prose-1999-257"></a>

### controls/census.md row 127

Historical excerpt (not a current procedure):

````text
Instrument: `cpp-install-receipt.py` summary/status (`controls/cpp-install-receipt`, `controls/cpp-host-install-receipt`)

| 127 | `cpp-install-receipt.py` summary/status (`controls/cpp-install-receipt`, `controls/cpp-host-install-receipt`) | `CPP Installation Complete/Incomplete` and distinct `CPP_INSTALL_RECEIPT` absent, invalid, failed, stale and incomplete records; nonzero exit marks incomplete or unexaminable state | Init completion and later sessions reading a project receipt do not replay its observed commands. Offered-step membership prevents a missing optional observation from becoming success; recorded state is historical, not present-day readiness. Registered nonzero-mislabeled, missing-offered, failed-write-over-old-green and summary-read-fault BAD cases each have repaired GOOD controls; an always-complete constructed writer/summary is blind on all four, retaining UNKNOWN behavior for absent/invalid records | X |
````

<a id="prose-1999-258"></a>

### controls/census.md row 128

Historical excerpt (not a current procedure):

````text
Instrument: `lib.cicd host-ci` (`lib/cicd/host.py`, `controls/cpp-host-ci`)

| 128 | `lib.cicd host-ci` (`lib/cicd/host.py`, `controls/cpp-host-ci`) | Independent provider `ready` / `missing` / `unknown` capability verdicts, with controlled reasons; the side-effect-free reader returns unknown for containers and unavailable records | `/project:init` and other project consumers use host capability without re-running authentication; `controls/cpp-host-atomic` separately pins shared-seam write/defer/failure verdicts and preservation | G |
````

<a id="prose-1999-259"></a>

### controls/census.md row 130

Historical excerpt (not a current procedure):

````text
Instrument: `lib.cicd doctor-ci` (`lib/cicd/doctor.py`, `controls/doctor-ci`)

| 130 | `lib.cicd doctor-ci` (`lib/cicd/doctor.py`, `controls/doctor-ci`) | Four provider-consistency rows retain `ok`, proven `drift`, and `unknown`; aggregate 0 requires a complete known-ok population, drift is 1, otherwise unknown is 3 | `/flow:doctor` and other sessions consume the report. Standalone controls pin normalized-fact verdicts, while offline collector tests separately exercise canonical readers, both protection mechanisms and the published recipe. The fallback row reports canonical offline default/explicit runtime lane plans, or unknown when unavailable. Its normalized mismatch BAD case exercises a defensive verdict only: stable records use the same canonical reader/registry for both inputs, so it does not prove runtime lane drift detection without running probes | G |
````

<a id="prose-1999-260"></a>

### controls/census.md row 131

Historical excerpt (not a current procedure):

````text
Instrument: `lib.cicd` generated enrolment bootstrap (`lib/cicd/enrolment.py`, `controls/pinned-enrolment`, `controls/pinned-enrolment-fork-evidence`, `controls/pinned-enrolment-exit-class`, `controls/pinned-enrolment-main-provenance`)

| 131 | `lib.cicd` generated enrolment bootstrap (`lib/cicd/enrolment.py`, `controls/pinned-enrolment`, `controls/pinned-enrolment-fork-evidence`, `controls/pinned-enrolment-exit-class`, `controls/pinned-enrolment-main-provenance`) | Generated main-app enrolment bootstrap: ok / known-fork warn (0), missing same-repo receipt fail (1), or unknown/retry (5) for unverified pin, metadata, fetch or bootstrap | Consumer CI merge decisions use the pinned trusted checker without re-deriving its source or fork attribution. Committed unsafe-proceed cases refuse moving/short refs, SHA mismatch, fetch/bootstrap faults, missing receipts and unreadable PR metadata; constructed unenforced and case-scoped near-miss anchors expose missing fork evidence and UNKNOWN/FAIL conflation; exact expected exits are pinned per case. Schema-1 and schema-2 install receipts retain their immutable pin; unknown or boolean schemas refuse enrolment, with committed reader-to-bootstrap cases and the same blind anchor. Full official CPP main history must retain the pin before checkout or execution; BAD unmerged permissive pins, GOOD historical main ancestors and UNKNOWN missing/shallow main run through both real job emitters with owned Git. A constructed bypass anchor preserves UNKNOWN while fetching arbitrary pins; the historical unit anchor independently executes the feature sentinel. Infrastructure-only templates remain excluded | G, X |
````

<a id="prose-1999-261"></a>

### controls/census.md row 132

Historical excerpt (not a current procedure):

````text
Instrument: `flow-wave-completion.py` (`controls/flow-wave-completion`)

| 132 | `flow-wave-completion.py` (`controls/flow-wave-completion`) | Matching terminal receipt/outcome, waiting, one persisted extension, escalated or UNKNOWN; messages never authorize completion | Wave coordinators consume assignment-bound receipt/deadline verdicts without replaying worker work. The actual CLI controls recover a dropped done message, preserve failed/cancelled outcomes and retain missing evidence as UNKNOWN. The constructed message-only anchor misses dropped completion; setup probes and operator timer checks remain required for real store visibility and deadline execution | G |
````

<a id="prose-1999-262"></a>

### controls/census.md row 133

Historical excerpt (not a current procedure):

````text
Instrument: `cpp-install-receipt.py` capability plan/section and schema-2 population (`controls/cpp-capability-selection`)

| 133 | `cpp-install-receipt.py` capability plan/section and schema-2 population (`controls/cpp-capability-selection`) | Selected section admitted (0), unselected section skipped (3), invalid selection or unselected receipt step refused (1) | The installer uses this decision before component writes, and later readers trust selection-bound receipt membership. Codex + Gemma adds required scripts and refuses MCP/CI/CD, including host-ci receipt insertion; Gemma alone refuses scripts; explicit CI/CD selection repairs the refusal. A constructed all-components resolver misses all four BAD cases while preserving GOODs; preset contents and the actual Bash guard are separately exercised | G, X |
````

<a id="prose-1999-263"></a>

### controls/census.md row 134

Historical excerpt (not a current procedure):

````text
Instrument: `ci-provider-advisory.sh` (`controls/ci-provider-advisory`)

| 134 | `ci-provider-advisory.sh` (`controls/ci-provider-advisory`) | One `CPP CI: <project> has no recorded CI provider (...)` line, or silence; exit 0 always | The SessionStart hook and `/cpp:update` relay it to a session that will not re-derive the provider record before attempting a merge (#1677). Silence also covers "could not ask", so the control's adapter establishes reader availability on its own channel. A constructed anchor that takes an existing `.claude/cicd.yml` as a record misses the provider-less config; the no-file, linked-worktree, scope and could-not-ask inputs are pinned in `tests/test_ci_provider_advisory.py` | X |
````

<a id="prose-1999-264"></a>

### controls/census.md row 136

Historical excerpt (not a current procedure):

````text
Instrument: `lane-file.py age` (`controls/lane-file-age`)

| 136 | `lane-file.py age` (`controls/lane-file-age`) | `LANE_FILE_AGE: fresh` or `absent` (exit 0), `stale` when the `Reviewed:` date inside `.claude/lanes.md` is more than the threshold (60 days) old (exit 3), or `unknown` (exit 4) when a lane file exists and cannot be dated: no date, an impossible or future date, disagreeing dates, an unreadable file, a directory, a dangling symlink | the plan step (`/flow:eli5`) relays the line to whoever approves the plan, and `/lane:update` is offered on it (#1696); neither re-derives the age. An advisory: it never blocks, so its green lets nothing through, but a planning session and its approver read `fresh` as "this lane list was reviewed recently" | X |
````

<a id="prose-1999-265"></a>

### controls/census.md row 137

Historical excerpt (not a current procedure):

````text
Instrument: `check-driver-parity.py` (`controls/driver-parity`)

| 137 | `check-driver-parity.py` (`controls/driver-parity`) | Derived helper/approve/compliance membership: ok (0), uncovered or invalid policy fail (1), unexamined inventory UNKNOWN (2) | `make verify` and CI consume cross-driver static coverage without re-deriving it. Invented-call, uncovered-driver and invalid-exemption fixtures fail; the constructed fixed helper list misses them. Explicit equivalents and tracked gaps do not establish live execution or flag/phase parity (#1810) | G |
````

<a id="prose-1999-266"></a>

### controls/census.md row 138

Historical excerpt (not a current procedure):

````text
Instrument: `check-doc-helper-flags.py` (`controls/doc-helper-flags`)

| 138 | `check-doc-helper-flags.py` (`controls/doc-helper-flags`) | `ok - F flag(s) on I invocation(s) in D doc(s) checked` (exit 0), one `UNKNOWN_FLAG: doc:line: helper flag` per flag a command document, skill or template passes a `~/.claude/scripts/` helper that the helper's source (or a sibling it delegates to) never names (exit 1), or `UNKNOWN` (exit 2) when no document or no resolvable invocation was examined | `make verify` and the CI `doc-helper-flags-check` step read its green as "no instruction document passes a helper a flag it lacks" (#1835); nothing downstream re-derives it. The match is literal and permissive (comments count), so it can miss a bad flag but not block a good one; flag-to-verb binding is not checked | G |
````

<a id="prose-1999-267"></a>

### controls/census.md row 139

Historical excerpt (not a current procedure):

````text
Instrument: `codex-review-run.sh`

| 139 | `codex-review-run.sh` | the probe markers `CODEX_REVIEW_SCOPE: full\|diff-only\|unverified`, `CODEX_REVIEW_NETWORK: open\|blocked\|unverified` and `CODEX_REVIEW_LOCAL_CREDENTIALS: present\|absent\|unknown`, then the verdict line `CODEX_REVIEW: ran` (exit 0), `blocked` (exit 1, CPP qualification BAD/UNKNOWN via `controls/ci-shape-review-entry`, a patch over the input limit or an enrolled repository with no committed checkpoint - never a skip) or `unavailable` (exit 3: no codex, no common ancestor, a failed listing or diff, a refused sandbox value, no empty reviewer HOME, a failed `codex exec`); each relay marker one `NAME: value` transcript line (#1847, extracted unchanged from `/codex:code_review`'s six blocks; #1261, #1450, #1458, #1459, #1494, #1714). Committed cases: a sandbox that cannot start is `diff-only` (`tests/test_code_review_sandbox_scope.py`); a GET the sandbox lets through is `open`, and the verdict table's eleven rows (`tests/test_code_review_network_fence.py`); an owner token, helper, header or askpass that would reach the reviewer, and a credential in the repository's own config that must read `present`; an oversize patch is `blocked` before any model call (`tests/test_code_review_large_patch.py`); an unenumerable or unstageable untracked file and a base with no common ancestor are `unavailable` (`tests/test_code_review_diff_range.py`, `tests/test_codex_review_run.py`); a failed `codex exec` is never `ran`, and a marker missing from the transcript reaches `/flow:auto`'s reader as nothing, never a default (`tests/test_codex_review_run.py`) | `counter-model-receipt.py write` records the network and local-credential verdicts as measured, and re-measures only `full` scope (downgrade only) against the stream; `/flow:auto` Step 5 treats `unavailable` as a recorded skip; a PR reader takes the relay banner as the review's posture. Nothing re-derives the credential withdrawal or the network fence | G, X |
````

<a id="prose-1999-268"></a>

### controls/census.md row 140

Historical excerpt (not a current procedure):

````text
Instrument: `pi-skill-sync.py` (`controls/pi-skill-build`, `controls/pi-skill-install`)

| 140 | `pi-skill-sync.py` (`controls/pi-skill-build`, `controls/pi-skill-install`) | Deterministic topic build/snapshot and explicit core installation; current/finding/unknown, native per-member outcomes | Builder/snapshot and installation consumers read expected/actual byte, ownership and lock outcomes. Separate real-core controls retain foreign content and distinguish adoption and metadata refresh. No runtime-effectiveness claim | G, X |
````

<a id="prose-1999-269"></a>

### controls/census.md row 141

Historical excerpt (not a current procedure):

````text
Instrument: `cpp-host-update.py` (`controls/host-update-core`, `controls/antigravity-skill-install-fidelity`, `controls/claude-host-links`)

| 141 | `cpp-host-update.py` (`controls/host-update-core`, `controls/antigravity-skill-install-fidelity`, `controls/claude-host-links`) | `HOST_UPDATE: current` (0), `failure` (1), `unknown` (4), `not-applicable` (5), invalid fixture (2); versioned per-adapter JSON with expected/examined counts, conflicts and separate runtime effectiveness | Fixture CLI/adapter consumers take installed membership/hash/mode, ownership and lock outcomes without re-deriving them. Committed good/bad/unknown fixture inputs and a constructed always-current inspector prove discrimination; real lock/concurrency/no-write mutation cases are in tests. Production copy-adapter fidelity is tested through actual Claude topics/Codex/AGY adapters; shared-registry coverage is PARTIAL, with typed existing Claude links verified separately against confined/outside/dangling/regular-replacement inputs and a blind anchor; native effectiveness remains separate; maintained B2b-1 command reading has its own typed Make control in row145 | G, X |
````

<a id="prose-1999-270"></a>

### controls/census.md row 142

Historical excerpt (not a current procedure):

````text
Instrument: `pi-host-fixture.py` (`controls/pi-rpc-observer`)

| 142 | `pi-host-fixture.py` (`controls/pi-rpc-observer`) | RPC pair matches/finding/unknown with nonzero expected population, diagnostics and attribution | Another session consumes returned host records; controls cover supplied raw pairs and shape-only blind anchor. Live fixture execution and missing tool inventory remain separate unknown evidence | G, X |
````

<a id="prose-1999-271"></a>

### controls/census.md row 143

Historical excerpt (not a current procedure):

````text
Instrument: `pi-syscall-audit.py` (`controls/pi-syscall-observer`)

| 143 | `pi-syscall-audit.py` (`controls/pi-syscall-observer`) | Supplied child traces match/finding/unknown; incomplete children, unresolved paths or syntax are unknown | Host boundary acceptance consumes classified actual child operations, including failed credential probes and transient writes. Synthetic classifier controls and framing-only blind anchor do not establish live tracing | G, X |
````

<a id="prose-1999-272"></a>

### controls/census.md row 144

Historical excerpt (not a current procedure):

````text
Instrument: `antigravity-skill-sync.py` (`controls/antigravity-skill-build`)

| 144 | `antigravity-skill-sync.py` (`controls/antigravity-skill-build`) | Complete topic build/output fidelity: current (0), failure (1), unknown (4) | Real CLI/core readers consume full nonzero package/member bytes and modes. Committed changed-output, removed-package and broken-reference BAD inputs distinguish a blind current verifier; missing source is UNKNOWN. Historical Codex generator/parser parity has committed mutation cases; live AGY selection is separate (#1888) | G, X |
````

<a id="prose-1999-273"></a>

### controls/census.md row 145

Historical excerpt (not a current procedure):

````text
Instrument: `make:host-update-command-check` (`controls/cpp-update-host-refresh`)

| 145 | `make:host-update-command-check` (`controls/cpp-update-host-refresh`) | Actual maintained refresh/finish verdict in separate Bash processes with explicit literal inputs: current, failure, unknown or not-applicable; typed Make fixture target | The command summary is read without re-deriving installed state. GOOD repairs a stale installation without pulling source; BAD uses a genuinely unwritable executing identity and malformed producer output; UNKNOWN covers a missing shared entry and real historical stale legacy output with no migration consent. Named diagnostics, a usable scoped command and preserved original bytes are required. A constructed masked-summary anchor still executes refresh but reports current/0. The all49-fence input audit in command tests has lost-variable, lost-function and conditional-assignment controls. Native effectiveness and B2b-2 probe authorization remain unexamined (#1889-B2b-1) | G, X |
````

<a id="prose-1999-274"></a>

### controls/census.md row 146

Historical excerpt (not a current procedure):

````text
Instrument: `ci-shape-check.py` (`controls/ci-shape-check`)

| 146 | `ci-shape-check.py` (`controls/ci-shape-check`) | Tier-specific GOOD/BAD/UNKNOWN; real physical clone canary and independent pytest completion | Required review and pinned-image CI consumers use exact-checkpoint results; physical BAD inputs and availability-only blind anchor, plus `controls/ci-shape-ci-entry` for CI context/image/identity admission. `controls/ci-shape-runner-replay` binds the explicit 41-node serial profile, physical missing-Make and duplicate-report cases, and a blind always-green producer. Image/root acceptance is separately measured (#1917, #1958, #1973) | G, X |
````

<a id="prose-1999-275"></a>

### controls/census.md narrative paragraph 1

Historical excerpt (not a current procedure):

````text
# The instrument census
````

<a id="prose-1999-276"></a>

### controls/census.md narrative paragraph 2

Historical excerpt (not a current procedure):

````text
This file is the census of instruments that
[ADR 0008](../docs/decisions/0008-instrument-negative-control-bound.md) bounds:
every instrument whose verdict is consumed without being re-derived, the
populations excluded with their reason, and the rows that were retired. The ADR
holds the rule, the bound and the rationale; this file holds the list, so adding
or changing an instrument edits this file and not the decision (issue #1671).
````

<a id="prose-1999-277"></a>

### controls/census.md narrative paragraph 3

Historical excerpt (not a current procedure):

````text
It lived inside the ADR, under "The enumeration", until #1671. It was moved
here verbatim: row numbers are unchanged, and prose that cites a row by number,
in the ADR or anywhere else, means the row of that number in this file. "This
ADR" and "this document" in the text below predate the move and mean ADR 0008
together with this census.
````

<a id="prose-1999-278"></a>

### controls/census.md narrative paragraph 5

Historical excerpt (not a current procedure):

````text
## The enumeration
````

<a id="prose-1999-279"></a>

### controls/census.md narrative paragraph 6

Historical excerpt (not a current procedure):

````text
### Universe and derivation
````

<a id="prose-1999-280"></a>

### controls/census.md narrative paragraph 7

Historical excerpt (not a current procedure):

````text
The universe is hardcoded so the enumeration cannot silently narrow itself:
````

<a id="prose-1999-281"></a>

### controls/census.md narrative paragraph 9

Historical excerpt (not a current procedure):

````text
**One population has shrunk since that date (issue #943, 2026-09-19): CI steps.**
The table above is left as measured on 2026-09-14 rather than rewritten, for the
reason this ADR gives receipts generally - a dated measurement records what was
true then, and editing it in place asserts a reading nobody took. What changed:
`dockerfile-lint` was retired, so the pipeline's last Dockerfile lint is gone and
row 45 (`hadolint`) has been removed from the census below.
````

<a id="prose-1999-282"></a>

### controls/census.md narrative paragraph 10

Historical excerpt (not a current procedure):

````text
The cause is worth stating because it is the failure mode this ADR is about
rather than a tidy-up. #469 retired CPP's container runtime but left one
Dockerfile in the tree, so the step kept a population of one. #943 retired
`mcp-evaluate/`, which owned it. The step's command was
`find . -name Dockerfile -print0 | xargs -0 -r hadolint`, and `xargs -r` does not
run on empty input - so from that moment the step would have exited 0 having
linted nothing, printing a green indistinguishable from a tree whose Dockerfiles
all passed. A zero-file population is UNKNOWN, not clean. The step was deleted
rather than left standing, because an absent instrument is visible in this table
and a blind one is not.
````

<a id="prose-1999-283"></a>

### controls/census.md narrative paragraph 11

Historical excerpt (not a current procedure):

````text
Row 45's number is NOT reused and the rows below it are NOT renumbered: prose in
this document cites rows by number, and renumbering would silently repoint every
one of those citations.
Members were derived by applying the bound to each entry: *name the decision
that acts on its verdict, and say whether that decision re-derives the fact.*
**One row per distinct verdict contract.** Wrappers of one verdict are one row
(`make lint` and the CI `validate` step both run `ruff`; `flow-finish-gate.sh`
invokes `lib.cicd run`, and `resume` is the same runner's continuation). Two
modes of one script that answer different questions to different consumers -
an offline manifest check and a live upstream-drift probe, a full scan and a
quick gate - are separate rows, because each needs its own control scenario
and they can legitimately disagree. Classes: **G** = a gate that lets work
through a lifecycle path; **X** = its green is read by another session or
another repo (the escalation clause); a row can be both.
````

<a id="prose-1999-284"></a>

### controls/census.md narrative paragraph 12

Historical excerpt (not a current procedure):

````text
### Captured
````

<a id="prose-1999-285"></a>

### controls/census.md narrative paragraph 13

Historical excerpt (not a current procedure):

````text
> **Row count versus the prose figures.** The original census enumerated **61**
> instruments, and every count in the analysis below ("twenty-five of the 61",
> "nine are library entry points", "which of the 61 have a control") is a
> statement about that census. Row 62 was appended by #960 when `shellcheck` was
> adopted. The prose figures are deliberately NOT renumbered: they are analyses
> of the original 61, and incrementing them would silently restate conclusions
> nobody re-derived - `shellcheck-gate.sh` is not a lifecycle helper and does not
> belong to any of the groupings those sentences describe. The census figures
> stay attached to the census.
>
> **The live row count is DERIVED, not written here.** The original clause said
> "a row added later is appended and noted here", and that upkeep rule was
> followed once - for row 62 - and then not: row 63
> (`check-negative-controls.py`, appended by #988) went unnoted, so a reader
> checking the note against the table found the note already behind. A count
> written in prose is stale from the next append onward, which is the same
> hand-maintained-number failure this ADR's own subject is about.
>
> So the note no longer carries one. `scripts/check-negative-controls.py` parses
> this table and prints `NEGATIVE_CONTROL_UNIVERSE: <n>` on every run; that
> number is the live census size, and it cannot drift from the table because it
> is read from it. **Frozen prose figures above, derived count below, and
> nothing in between that has to be remembered.**
````

<a id="prose-1999-286"></a>

### controls/census.md narrative paragraph 15

Historical excerpt (not a current procedure):

````text
> **Rows 66-73 were added by #1060, and how they were found is the point.** None
> of the eight was a judgement that had been made and deferred - they were simply
> never asked about. Seven predate #1060 by between four days and three weeks;
> `counter-model-receipt.py` (row 67) is the one that then shipped carrying
> #1047 and #1048, the exact defect class this table exists to bound.
>
> `scripts/instrument-census-check.py` now derives this membership from
> `scripts/` and goes red on a file named by neither table, so the next
> instrument cannot arrive unasked. Row 73 is that gate accounting for itself;
> without its own row it would report itself `UNACCOUNTED` on its first run,
> which is the self-reference working rather than a paradox.
>
> **The count moved 65 -> 73, and the coverage fraction got worse, correctly.**
> `check-negative-controls.py` printed `13 of 65` before this change and `13 of
> 73` after. Nothing regressed: the denominator stopped under-counting. Anyone
> quoting the older figure - the v8.0.0 notes do - is quoting a number taken
> against a table that described a smaller repository than the one that existed.
````

<a id="prose-1999-287"></a>

### controls/census.md narrative paragraph 16

Historical excerpt (not a current procedure):

````text
> **Row 63 closes an ACCOUNTING gap, not a verification one.** The harness that
> checks whether instruments carry controls was itself missing from the list of
> instruments that need one, which is the omission #964 names. Registering it in
> `controls/` (#974) and enumerating it here (#981) means it is counted and it
> carries a control like any other row.
>
> It does **not** make the harness self-verifying, and the distinction matters
> because the opposite reading is available and wrong. A control is executed BY
> the harness, so a harness mutated to emit `PASS` unconditionally would report
> its own control passing. Nothing in this table catches that. What catches it is
> `tests/test_negative_controls.py` under pytest - a DIFFERENT runner, which
> drives the register and asserts the verdicts rather than accepting them. The
> instrument and the thing that can falsify it have to be separable, and here
> they are separable only because the test suite is not the harness.
````

<a id="prose-1999-288"></a>

### controls/census.md narrative paragraph 17

Historical excerpt (not a current procedure):

````text
> **Row 65 is the first row added under the third-party-tool shape below**, and
> the reason it is a separate row from 60/61 is the part worth keeping. CPP
> already had a pip-audit consumer - `lib/security/modules/pip_audit.py`, reached
> by `scan_full` and `scan_deep` - so the tempting reading was that the tool was
> adopted and #961 was a shopping decision about a second copy.
> `docs/research/class-enumeration-2026-09-15.md` took that reading explicitly
> ("an unadopted tool is *absent*, not dormant"). It is wrong about this ticket:
> the adapter appends to `skipped` when the binary is missing and passes, reads a
> `requirements.txt` CPP does not have - so with pip-audit installed it audits the
> ambient environment rather than the project's lock - and `lib.security gate`
> runs only the quick scan, which never reaches it (row 61 records that half
> already). A tool wired into a path no gate reads is the dormant shape, not the
> absent one.
>
> The distinction the two rows draw is the one the bound cares about: row 60's
> consumer is a person reading `/security:scan` output in any repo, and row 65's
> is this repository's CI, which merges or refuses on the verdict. Same binary,
> different decisions, and only the second one lets work through unexamined.
````

<a id="prose-1999-289"></a>

### controls/census.md narrative paragraph 18

Historical excerpt (not a current procedure):

````text
> **Row 60's pip-audit half now carries a committed negative control (#1044).**
> It lives in `tests/test_pip_audit.py` and covers a missing binary, a missing
> dependency population that refuses an ambient-environment fallback, a missing
> `uv` binary when `uv.lock` is the only population, and invalid JSON returned
> with exit zero. `make verify` exercises it through pytest; it does **not** live
> under `controls/`, so `scripts/check-negative-controls.py` does not include it
> in the row-63 "N control(s) discriminate" count. The harness therefore
> understates row 60's control coverage rather than showing it absent; #1036 is
> the underlying observation that this denominator is not homogeneous.
````

<a id="prose-1999-290"></a>

### controls/census.md narrative paragraph 19

Historical excerpt (not a current procedure):

````text
### Excluded, with the reason
````

<a id="prose-1999-291"></a>

### controls/census.md narrative paragraph 21

Historical excerpt (not a current procedure):

````text
**Subjects with no file under `scripts/`.** Fourteen rows above name a
third-party binary or a Python module entry point - there is no file for a
`#: NEGATIVE-CONTROL:` marker to live in, which is the structural half of
#1036's second point. They are declared here so
`scripts/instrument-census-check.py` can tell "names something outside
`scripts/`" from "names a script that has been deleted", which need opposite
responses and otherwise render identically. The list NARROWS what is checked, so
it fails loudly: an undeclared non-file subject is reported `STALE` until
someone adds it here.
````

<a id="prose-1999-292"></a>

### controls/census.md narrative paragraph 22

Historical excerpt (not a current procedure):

````text
**Row 74's control is in `tests/`, not `controls/`.** Its negative control needs a
real repository with a real linked worktree, and git is absent from the
`negative-controls` CI image by design - the anchors are vendored precisely
because of that. A git-dependent control registered there reports UNSIGNALLED and
fails the pipeline, so registering one would trade a working control for a red
build. `tests/test_stash_worktree_guard.py` carries both halves issue #1056
names, plus a blind-hook variant asserting the known-bad outcome flips.
````

<a id="prose-1999-293"></a>

### controls/census.md narrative paragraph 24

Historical excerpt (not a current procedure):

````text
`ruff`, `mypy`, `pytest`, `gitleaks`, `lib.cicd`, `lib.creds`,
and the `lib.cicd` subcommands `pipeline`, `infra-init`, `infra-discover`,
`infra-pipeline` and `init-manifest`. `hadolint` was on this list until issue #943;
see the note under **Universe and derivation** for why it left. `make` was on it
until issue #1276: a `make <target>` row is now the TYPED subject `make:<target>`
(row 40 is `make:verify`), validated as a target the Makefile defines, and
REGISTRABLE - a `#: NEGATIVE-CONTROL:` marker directly above the rule, with a
`gate: {kind: make-target, file: Makefile, target: <t>}` manifest, is discovered
and scored like a `scripts/` gate. The population does not widen to every make
target; only the targets a row names are checked, and a registered make-target
gate with no row FAILS the negative-control run rather than being named.
`lib.security` left the same way, at issue #1394: a `#: NEGATIVE-CONTROL:`
marker directly inside a `lib/` module file is now discovered too, resolved to
the TYPED subject `lib.<pkg>` (the file's own package, dotted - row 61,
`lib.security gate`, is `lib.security`), validated against a real `lib/<pkg>/`
directory the same way `make:<target>` is validated against a real Makefile
target. Rows 60 and 61 share that one subject and both now resolve
structurally rather than by declaration. `controls/lib-security-gate` is the
registered control (#1394's own acceptance demo: a gate implemented entirely
under `lib/security/`, with no `scripts/` entry point at all, that could not be
registered by any arrangement before). `lib.cicd` and `lib.creds` remain on
this list - the KIND now exists for them too, but nothing registers a marker
for either yet, so they are unchanged by this issue. Being on this list is a
statement about where the instrument LIVES, never that it is out of the bound -
`gitleaks` is row 44 and carries a control today, reached by wrapping it in
`secret-scan-check.sh` (row 72). The wrapper is the route for `lib.cicd` and
`lib.creds` until one of them gets its own direct marker.
````

<a id="prose-1999-294"></a>

### controls/census.md narrative paragraph 25

Historical excerpt (not a current procedure):

````text
A row that stops being an instrument is RETIRED, not deleted: it moves to the
**Retired** table below with the number it held, so no number is reused and the
gap in this table is explained by a row rather than by a comment or a paragraph
(issue #1268, which collapsed four artifacts per retirement into that one row).
````

<a id="prose-1999-295"></a>

### controls/census.md narrative paragraph 26

Historical excerpt (not a current procedure):

````text
No script-level instrument is excluded by the re-derivation clause alone. The
first enumeration listed `flow-stale-check.sh` there on the grounds that Step 6
re-derives it; the counter-model review (Codex, Step 5 of the run that landed
this) showed that Step 6 re-derives "behind" and not the file-overlap
distinction Step 4 acts on, so it is row 4. The second pass added row 25 and corrected rows 40 and 61. **It has now happened a second time, and the sentence above needs reading with that in mind.** #1138 measured the re-derivation claim for `cpp-commands-link.sh`, which this table excluded as an installer whose state "is re-derived by the drift and parity checks": on the input that matters - a target whose family names are occupied by entries the installer does not own - `--check`, the re-derivation itself, returns the IDENTICAL wrong answer (`ok`, exit 0). A re-deriver that shares the blind spot produces agreement carrying no information, so the clause did not hold and the script is row 97. The same change corrected `.claude/verify-coverage.json`, which classed it `not-a-checker` with the reason "it issues no verdict" - it issues five. Note what that pairing did to the cross-check `verify-coverage-check.py` performs between these two documents: it passed, because both were wrong in the same direction, one having been written from the other. Two documents agreeing is evidence only when they could have disagreed. The carve-out does nearly all of
the excluding in this tree, and that is worth knowing: the population the
bound removes is the test functions, not the scripts.
````

<a id="prose-1999-296"></a>

### controls/census.md narrative paragraph 27

Already preserved above; no second copy is needed.

<a id="prose-1999-297"></a>

### controls/census.md narrative paragraph 28

Historical excerpt (not a current procedure):

````text
A retired row keeps the number it held in the census, so numbers are never
reused and a citation of one never silently points at a different instrument.
Its subject may name a file that no longer exists; `instrument-census-check.py`
reports `RETIRED_LIVE` if it names one that still does, because an instrument in
the tree was not retired. Retired rows are outside the denominator: neither
reader counts them (issue #1268).
````

<a id="prose-1999-298"></a>

### controls/census.md dated universe table

Historical excerpt (not a current procedure):

````text
| population | size on 2026-09-14 | how it was listed |
|---|---|---|
| `scripts/` | 62 files | `ls scripts/` |
| Makefile targets | 39 | `grep -E '^[a-z0-9_.-]+:' Makefile` |
| CI steps (`.woodpecker.yml`) | 7 | `secret-scan validate codex-skills-check eli5-vendor-check eli5-upstream-drift tool-risk-drift dockerfile-lint` |
| registered hooks (`~/.claude/settings.json`) | 2 | `PermissionRequest`, `SessionStart` |
| `lib/` command-line entry points | `lib/cicd` 16 subcommands, `lib/security` 5, `lib/creds` 8 | `add_parser(` in each `cli.py` |
| the test suite | 102 files, 2,408 `def test_` functions (grep count) | `grep -hE '^\s*(async )?def test_' tests/*.py \| wc -l` |
| pre-push hook | none in this repository | `.git/hooks` empty; kyle carries one, CPP does not |
````
