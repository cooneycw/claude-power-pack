# #1889-A lane and reader evidence

<!-- lanes-demonstrated run=b9ec164e15eb4b14826b3f2a0d09dc16 plan=47f2049b42b802c01cd931073d94e6ebe1fd125b709688a0764b1f5934c3d147 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Actual core/CLI use a main fixture checkout in `test_actual_cli_refresh_then_verify_with_real_report`, and a real linked Git worktree in `test_source_binding_supports_linked_worktree_and_shallow_clone[worktree]` |
| Project state | passed | `test_real_build_install_and_verify`, `test_unmanaged_same_name_target_preserved` and `test_selected_absent_vs_unselected_not_applicable_without_mutation` exercise managed, unmanaged, selected absent and unselected output |
| Clone shape | passed | Main/full fixture clone and `test_source_binding_supports_linked_worktree_and_shallow_clone[shallow]`; dirty/wrong binding reports unknown in `test_dirty_source_and_wrong_build_revision_fail_unknown` |
| Run location | passed | Both parameters of `test_actual_cli_refresh_then_verify_with_real_report`: actual CPP root cwd and external temporary-directory cwd |
| Harness | not run | Production Claude/Codex/AGY and pi adapters are outside A; fixture-only CLI does not establish those installations |
| Driver | not run | No flow/delegated-driver instructions or semantics changed |
| Coordination | not run | No product Kyle path; the local transaction stress itself ran under a real renewing supervisor |
| CI provider | not run | No provider-selection behavior changed; PR CI not started |
| Toolchain version | not run | Host Python 3.11 only; pinned PR CI and a version matrix are not local evidence |
| Gate target | not run | No consumer quality-gate runtime/PATH changes |
| Wave role state | not run | No role or mailbox registry change |
| Reader: fixture CLI | passed | `tests/test_host_update_cli.py` consumes actual core reports/installed trees through the real subprocess CLI |
| Reader: control harness | passed | `make host-update-controls`: 3 GOOD, 5 BAD and 1 UNKNOWN input; constructed anchor misses each BAD, agrees on GOOD, and its blind clean lock result is explicitly declared |
| Reader: pi adapter | not run | Interface and additive manifest helper coordinated; pi A2 awaits completed core review/gate evidence |
| Reader: real adapter/status/drift | not run | Claude/Codex/AGY integrations belong to B and later reader deliveries |

Local focused result: 49 tests passed. The real transaction suite's 12 tests
passed 20 consecutive runs (240 executions) under the full-suite lease
supervisor. Pipe handshakes establish real flock EAGAIN before the other process
is released, and both same-package acquisition orders are tested.

Red evidence: bypassing the lock makes the concurrency handshake fail;
creating a lock during read-only verify makes the exact-tree comparison fail.
Both are committed mutation cases. The inherited GIT_DIR/GIT_WORK_TREE regression
test was run before environment isolation and failed (expected exit 0, observed
unknown 4), then passed with the fix. This is a regression of the initial WIP
implementation, not a claim that the new core existed on the old main branch.
The ignored-source-member regression also failed before the fix (expected
unknown 4, observed success 0). The fixture builder now reads only regular
blobs present in the pinned commit; the complete focused suite then passed.
Two further self-audit cases ran red before correction: a retired absent member
left in the ledger was incorrectly current, and explicit adoption could give
two CPP identities ownership of one package. They now require metadata refresh
and refuse ambiguous cross-identity takeover, respectively; both passed after
the corrections, along with the complete focused suite.

Review pass 1 requested two corrections, both accepted: independent shared
ledger/work serialization and support for system aliases above the approved
root. Four regression instances ran against the exact reviewed `e62b003b`
implementation and all failed: deterministic ledger record loss, shared-ledger
and shared-work process lock handshakes, and a symlinked system ancestor.
All four pass after correction. Additional cases refuse a symlink at/below the
root, descriptor-selected aliases below the fixture anchor, and primary locks
colliding with management data or transaction cleanup. Public signatures remain
unchanged; the pi consumer was notified of the derived management lock paths.

The registered negative-control inputs report exit 1 for stale bytes, missing
members, hand edits, unmanaged collisions and modified orphans; current/no-lock/
safe-prune inputs exit 0, held-lock input exits 4. The blind anchor misses those
five detections, proving the controls are not satisfied by an always-current
verifier. Preservation-oracle failures suppress detector output and are not
counted as successful detection.

## Plan substitution

The planned manual `.claude/verify-coverage.json` entry was unnecessary: the new
fixture Makefile targets already derive the CLI's coverage. The checker rejected
the redundant manual entry as stale, so it was removed. The approved plan record
and its stability digest remain unchanged; the compliance report correctly
names this one planned-but-untouched path. No acceptance item was removed.

## Carried follow-ups

These remain later deliveries, not work folded into A:

- #1888 baseline availability: [Nit record](https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-7168402700).
- #1888 attributed input changes and explained baseline decisions: [Nit record](https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-7168403197); compare historical/candidate generators on the same inputs, never silently re-pin.
- #1888 historical parser isolation: [canonical Nit record](https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-7172824059); the pinned generator must not share the candidate link parser through its module path.
- #1889-B real-adapter same-revision assertion: [canonical Nit record](https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-7168730806); fixture-adapter success does not discharge it.

## B1 copy adapters, Run 3

<!-- lanes-demonstrated run=cbff69dcdd074f20b794f98166080f42 plan=a36e1de7753c0a694a93599086f83f4f8a9f03ac0482894d609c9c42b19c1059 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `test_actual_entry_source_shapes` runs the actual pinned production CLI from full main-like fixture clones and real linked worktrees under masks 022 and 000 |
| Harness | passed | `test_current_checkout_refreshes_all_from_one_revision` feeds actual Claude topics, Codex and AGY copy adapters from A to the same full B commit and independently compares installed membership/bytes/modes |
| Project state | passed | `test_cli_presence_and_foreign_directory_do_not_enroll`, `test_real_adapters_and_claude_checker`, legacy exact/stale cases and explicit selected-absent setup exercise managed/unmanaged/missing output; foreign-only roots do not enroll |
| Clone shape | passed | `test_actual_entry_source_shapes` includes full and asserted depth-1 sources; dirty/moved sources and unavailable old entry refuse without host mutation |
| Run location | passed | `test_current_checkout_refreshes_all_from_one_revision` refreshes from an unrelated initialized Git repository and verifies from CPP root; actual results bind the same full source revision |
| Reader: real copy adapters/core | passed | 39 adapter tests; complete fresh builds compared with actual installed files and ownership records; wrong real adapter revision rejects while the other two progress |
| Reader: production CLI/report/control decisions | passed | Actual CLI and nine registered GOOD/BAD/UNKNOWN cases pass; four bad current producers reject and all four fail when report validation is bypassed |
| Reader: Claude skills-check | passed | `test_real_adapters_and_claude_checker` requires the unchanged existing reader to validate all 18 actual managed topics |
| Reader: fixture and pi API | passed | Unchanged consumer battery: 49 core, 26 pi passed; one pi real-root test skipped; no public type/default/schema changes |
| Reader: Kyle/skillc/kyle-candidate | passed | Unchanged independent AGY/Codex parity suite: seven passed; generator, command sources and baseline unchanged |
| Reader: cpp/update/generated command routes | not run | B2 delivery; direct standalone shared CLI only |
| Reader: drift/status/capability planner | not run | Existing readers not switched; follow-up deliveries retain their acceptance |
| Reader: AGY runtime | not run | No native model run or contextual runtime selection evidence |

`make test-host-update-adapters`: 39 passed in 314.73 seconds on the final
pre-freeze implementation cut. The final fidelity control, lint and 558-file
typecheck passed. Detailed discrimination results and permission/CI limits are
in [the B1 acceptance record](../measurements/host-update-adapters.md). These
results do not complete B2 maintained invocation or all-harness parity.

## B1 bounded review amendment, Run 4

<!-- lanes-demonstrated run=5ee1db43f88c41459157642b8e64db24 plan=a567ed000a8fc1864760477ee1c69c47532b656f3cbbce2ced829773375ac7fb -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Amended `test_actual_entry_source_shapes`: full clones and actual linked source worktrees under 022/000; private standalone clones leave source Git metadata byte-unchanged in `test_private_snapshot_never_registers_in_source` |
| Harness | passed | Actual Claude topics/Codex/AGY copies receive the same full B commit; `test_foreign_same_name_refuses_only_that_package` independently compares all 17 safe Claude packages while preserving foreign boot |
| Project state | passed | Existing managed/unmanaged/selected-absent tests plus foreign, edited and edited-orphan cases; blocked bytes/records and another identity's records survive while safe packages refresh |
| Clone shape | passed | Full, asserted depth-1 and linked source histories in `test_actual_entry_source_shapes`; dirty/moved/old-entry sources refuse without host mutation; no source worktree registration |
| Run location | passed | Actual shared CLI refreshes from an unrelated initialized repository and verifies from CPP root in `test_current_checkout_refreshes_all_from_one_revision` |
| Reader: real copy adapters/core | passed | 45-test amended suite plus two focused follow-ups (46 distinct tests); full after counts/conflicts, partial exit1 and blocked record/orphan preservation; global cross-identity failure still prevents all package writes |
| Reader: production CLI/report/control decisions | passed | Actual partial-refresh CLI outputs consumed by the report validator; nine-case fidelity control passes and the declared blind anchor misses all four BAD inputs |
| Reader: Claude skills-check | passed | Existing reader validates all 18 real managed topics in the clean case; the collision case independently compares the 17 safe expected packages |
| Reader: fixture and pi API | passed | Unchanged core49, pi26 passed with one root-only skip; paired real Pi/default versus AGY/opt-in control; trailing false Policy flag preserves Pi's positional predicate and refusal-before-publication |
| Reader: Kyle/skillc/kyle-candidate | passed | Seven unchanged independent AGY/Codex parity tests; generator, parser, canonical command inputs and baselines unchanged |
| Reader: cpp/update/generated command routes | not run | B2; only actual standalone shared CLI exercised |
| Reader: drift/status/capability planner | not run | Existing readers not switched |
| Reader: AGY runtime | not run | No native model run, recorded probe ruling or runtime-selection acceptance |

Review fixes ran red on `875f4a47` before implementation: foreign boot, an edited
package, an edited orphan and the opt-in half of the paired case prevent safe
package progress; source worktree registration changes source metadata. The
default Pi half passed before and after. The amendment's final focused results
and limits are in [the acceptance record](../measurements/host-update-adapters.md).
Pi's later opt-in is [tracked separately](https://github.com/cooneycw/claude-power-pack/issues/1896#issuecomment-7180740166).

The paired gate later caught a declared-runtime mismatch in the new control:
the full system-Python driver could not import PyYAML, although the focused
project-runtime target passed. The declaration now uses `uv run python`.
`test_control_declared_runtime_works_without_global_yaml` ran red before that
change and passed after it with a proven no-site/no-YAML launcher. The amended
focused suite passed 47 tests; the complete 146-registration control batch
passed with all 54 historical anchors compared. No application/core/Pi change
was made for this correction. Third review is recorded with this gate-found
reason under orchestrator40914; the earlier receipt is not reused.


<!-- lanes-demonstrated run=eee1b090f5f641d7ac3150286d52c057 plan=a9d6cfa49669fa8f4317eae360c8c8bcb8f8fffd343e3dc54c34c1f1d4eff6d7 -->

## Run5 B2a existing links and schema2

| Lane | Result | Evidence and limits |
|---|---|---|
| Checkout | passed | Actual private pinned snapshot with independently validated persistent checkout; wrong/dirty/moving source and alias preservation cases in the real adapter battery. |
| Harness | passed | Real Claude link/copy, Codex copy and AGY topic-copy adapters and schema2 consumers; maintained command wiring and native model invocation are not covered. |
| Project state | passed | Existing-kind farms, absent kinds, foreign replacements, mixed farms, unsafe orphan preservation and independent package progress in owned homes. |
| Clone shape | passed | Full/depth1 owned source histories, linked worktree and umask000 checkouts; missing prior orphan proof remains preserved and non-current. |
| Run location | passed | CLI snapshot source and helper stable symlink bootstrap invoked from another directory; predecessor bootstrap failed with ModuleNotFoundError. |

The merged-main adapter battery passed89 tests (210.21s). The additional
command-family gitlink regression failed before its guard and passed afterward
(1test,6.04s), preserving both verify and refresh. These are focused results,
not a paired full-gate receipt. Native launch, actual maintained cpp/update and
any generated Codex cpp-update enrollment remain outside B2a.

<!-- lanes-demonstrated run=bc14f6b573de4be1bc7edb774d951803 plan=e4e9cb614601173638767e4ec9a4b9235aafa543a441a26bdd6ccf27c013d711 -->
| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree only: finish gate at 6d5f3eff and tests/test_agy_native_probe_gate.py::test_default_head_is_this_checkout ran from the flow worktree; main checkout not run |
| Toolchain version | passed | host uv + Python 3.11.16 finish gate at 6d5f3eff (FLOW_FINISH_GATE: ok, 15270 passed); CI's pinned image is PR #2044 CI, not yet read here |
| Clone shape | not run | only the local full clone ran the real resolver; CI's depth-1 filter=tree:0 clone has no git binary, so test_default_head_is_this_checkout skips there; carried to B2b-2b on #1889 |
| Run location | passed | test_default_head_is_this_checkout runs the CLI with cwd outside the checkout; make test-agy-native-probe smoke runs it from the CPP root |

Correction (B2b-2b, run 8, item 13): the Clone shape row above is wrong about
its reason. CI's `validate` job puts the staged `.ci-bin` git on PATH, so a git
binary is present there; the row's "not run" stands only because no
depth-1 `filter=tree:0` case existed. B2b-2b adds fixture-owned linked-worktree
and depth-1 `filter=tree:0` clone tests of the real resolver. The Toolchain
row's "passed" is the host run only; no pinned-image result was read for it.

<!-- lanes-demonstrated run=f85b2b1f8913497da9dca7a4b19f243e plan=ba9fb801e8a36155569ebde3a205294f001fa4cec27ba2791520c91f91e74320 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | main checkout and linked worktree fixture repos: `tests/test_agy_native_probe_gate.py::test_default_head_is_this_checkout`, `test_default_head_from_a_linked_worktree`, `test_run_in_clean_fixture_checkout_reaches_the_callback`, and `test_run_refuses_when_gate_code_differs_from_head` (all passed in the 360-test probe suite at `7b10f3cd`) |
| Toolchain version | passed | host `uv 0.12.5` + venv Python 3.11.16 / system Python 3.12.3: targeted probe suite (`360 passed`), `make test-agy-native-probe` (`337 passed` + control + smoke), `ruff check`, and `mypy` (6 files) all passed at `7b10f3cd`; CI's pinned image runs on the PR (not yet read here) |
| Clone shape | passed | full clone and fixture-owned depth-1 `filter=tree:0` partial clone: `tests/test_agy_native_probe_gate.py::test_default_head_from_a_depth1_tree0_partial_clone` and `test_copy_inside_another_repository_has_no_head` (both passed at `7b10f3cd`) |
| Run location | passed | from another directory (`test_default_head_is_this_checkout` runs `scripts/agy-native-probe.py` with cwd in `tmp_path`) and from the CPP worktree root (`make test-agy-native-probe` smoke check runs `scripts/agy-native-probe.py check ...` from the repo root); both passed at `7b10f3cd` |
| Reader: negative-control harness, make smoke, CLI Decision use, live-run issue comment reader | passed | `controls/agy-native-probe-gate` PASS (all 6 BAD cases + 1 GOOD case + blind anchor via `check-negative-controls.py --control controls/agy-native-probe-gate`), `make test-agy-native-probe` smoke passes (`AGY_PROBE_GATE: refused - no recorded ruling supplied`), CLI Decision & verdict-line tests (`test_every_bad_control_case_refuses_with_its_own_reason`, `test_injected_operation_cannot_forge_a_second_verdict_line`), and live-run issue comment verifier tests (`test_verifier_accepts_the_matching_owner_comment`, `test_verifier_refuses_a_comment_that_is_not_this_ruling`, `test_verifier_refuses_a_superseded_ruling`, `test_verifier_unreachable_github_is_unknown_never_verified`) all passed at `7b10f3cd` |
