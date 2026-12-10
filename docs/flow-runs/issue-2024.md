# Flow run record - issue #2024

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=bc79ef703d6a400bb581fa472cd72242 -->
## Run 1

- Run-id:            bc79ef703d6a400bb581fa472cd72242
- Run-start:         ee64cd5eaca3587e7fd51730dc4fff8d4869573b
- Issue: #2024, bundled with CPP #2025
- Base SHA: ee64cd5eaca3587e7fd51730dc4fff8d4869573b
- Necessity verdict: Still needed
- Approval: granted
- Approver: cooneycw through Kyle master and kw-orch (fleet message 59718; conditions C1-C8)
- Recorded at: 2026-12-07T00:47:13Z

### Section A - Plain-language intent

The review command inherits session credentials beyond the login it needs. The implementation command also asks its model to build the very command line that Kyle needs to distinguish from an override. The two helpers will use the session's sandbox choice, and the review helper will use the dedicated login already available in the session.

### Section B evidence

- Issue filing times: 2026-12-06T23:35:55Z (#2024) and 2026-12-07T00:10:19Z (#2025). No landed commit touches the review runner or auto command after filing through ee64cd5e.
- Reviewed base and release baseline: ee64cd5eaca3587e7fd51730dc4fff8d4869573b (#2022), cda330b1 (#2020), 001e4388 (#2018). No later merged PR supplies either change.
- Related CPP #2023 (on hold) and downstream Kyle #2995; search found no competing fix. The paired issues name this single revision. No sibling worktree carries the change.
- K1225 observed an untracked bytecode file. Its writer and the runner mode were unmeasured.

### Section C - the approved plan

1. `scripts/codex-review-run.sh` - Allowlist the Codex child environment, preserve env-only review mode and Git/SSH isolation, and require the already-provisioned file-backed login path.
2. `scripts/codex-auto-run.sh` - Implement WORKTREE PROMPT_FILE ISSUE [RETRY] with env-selected mode, preserve initial HEAD, EOF, streams, exit capture and guard mapping.
3. `.claude/commands/codex/auto.md` - Use the managed helper in Step 4 and retry while preserving the delegated payload gate.
4. `.claude/commands/codex/code_review.md` - Describe the environment and dedicated login required by the existing managed entrypoint.
5. `scripts/flow-helpers-install.sh` - Add the auto runner to the stable installed farm and repair bundle.
6. `.claude/verify-coverage.json` - Record the auto runner's test consumer.
7. `controls/census.md` - Record the runner's guard/exit contract and committed negative controls.
8. `docs/scripts.md` - Index the new runner.
9. `docs/scripts/codex-review-run.md` - Document the host and container login path and explicit env contract.
10. `docs/scripts/codex-auto-run.md` - Document the auto CLI, logs and guard outcomes.
11. `tests/test_codex_auto_sandbox.py` - Exercise both real helper launches using a stub Codex, with red mode/inline-command cases and post-child guard outcomes.
12. `tests/test_codex_review_run.py` - Plant credentials and mode arguments, observe the exec child's actual environment, preserve runtime inputs and test named refusal without CODEX_HOME.
13. `tests/test_code_review_large_patch.py` - Supply test stub configuration independently of the production child environment.
14. `tests/test_code_review_network_fence.py` - Keep isolated withdrawal and network controls working against the clean-env child.
15. `tests/test_code_review_sandbox_scope.py` - Keep host/container scope controls exercising the real review stage.
16. `tests/test_delegated_lane_failure_detection.py` - Check the relocated invocation/status boundary and the unchanged document payload gate.
17. `tests/test_delegated_overrun_base.py` - Exercise the real helper for the Codex lane's before-HEAD and existing overrun reader.
18. `tests/test_delegated_post_child_guards.py` - Keep document checkpoint/shipping gates and exercise the helper's relocated post-child ordering via its own tests.
19. `tests/test_delegated_core_vendor.py` - Update Codex-specific source markers for the managed runner.

Scope: 19 planned source, fixture and reference files, a few hundred lines including tests.
Risks: a missing provisioned CODEX_HOME blocks review by name; a bundle missing the new helper breaks managed auto. Kyle owns its installed-path guard, exact-head CI/review and later adoption. No tag, live change or CPP pin change is part of this branch.

### Lanes for this change

| Lane | Answer | How |
|---|---|---|
| Checkout | will test | main checkout and linked worktree via test fixtures |
| Harness | will test | Claude install and Codex install via build/repair fixture, not a live install |
| Driver | will test | delegated drivers, focused on /codex:auto initial and retry plus unchanged /flow:auto review handoff |
| Coordination | will test | without Kyle locally; with Kyle via the orchestrator handoff and scratch pinned bundle, live adoption deferred |
| CI provider | not covered | Kyle queues exact-head Woodpecker after review |
| Project state | will test | a repository that has adopted a feature's file or record, and a repository that has not, through review fixtures |
| Toolchain version | will test | the host or container's installed versions, using host Bash/Git and Codex-shaped runtime stubs |
| Clone shape | not applicable | clone cloning/fetch behavior stays in the existing review collector |
| Run location | will test | from another directory via the auto runner's worktree argument |
| Gate target | will test | CPP itself using project verify and test controls |
| Wave role state | not applicable | no change to registration |
| CI shape identity | not covered | Kyle owns exact-head qualification |
| Source permissions | not applicable | no change to source-mode handling |
| Home and temporary paths | will test | private HOME plus optional runtime certificate and existing dedicated login |
| Tool discovery | will test | host PATH and fixture-scoped PATH for stubs; build confirms packaged commands |
| CI environment | not covered | no new CI-dependent branch in product code, exact head queued via Kyle |
| Reader: delegated-run-check.sh | tested against real output | run the packaged helper and feed its emitted child status and JSONL to the real payload checker |
| Reader: overrun base | tested against real output | real runner records HEAD, unchanged document reader detects a subsequent commit |
| Reader: counter-model receipts | tested against real output | existing tests parse transcript and observe actual review stream produced by runner |
| Reader: Kyle pinned scripts tree and guard | tested against real output | scratch stage from committed Git objects; C8 actual guard and live adoption remain Kyle-owned |

Reader search: the existing markers delegated-pre-exec-head and CODEX_REVIEW_STREAM locate the known overrun and receipt readers; the new auto helper is explicitly consumed by the two command lanes and by Kyle's managed script bundle.
