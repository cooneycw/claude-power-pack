# CPP #2024 and #2025 lane evidence

<!-- lanes-demonstrated run=bc79ef703d6a400bb581fa472cd72242 plan=3fc0554b6257df4fff41352a08dbde1f04d25c83f5cbc82a66c4dad984ee87ad -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `test_a_linked_worktree_is_reviewed` uses a linked worktree. The review and auto fixtures also use isolated main checkouts. |
| Harness | passed | `test_finding_kind_shipped_pair_resolves_without_environment` exercises the installed Claude helper. `test_codex_repair_bundle_carries_the_runner_and_its_guard` builds and inspects the Codex repair bundle. |
| Driver | passed | `test_accepted_values_apply_to_initial_and_retry` runs both Codex auto lanes. The real payload reader and review transcript reader tests consume runner output. |
| Coordination | passed | Kyle approved conditions C1-C8. Kyle's real `deploy.operator_config.stage_pinned_cpp` staged the helper pair from committed CPP Git objects in a scratch directory. No live adoption was exercised. |
| Project state | passed | `test_public_entry_qualification_before_review` exercises CPP and ordinary-consumer fixtures. |
| Toolchain version | passed | Focused controls ran on the host and with no network in the existing Kyle image `c309cb92b725f41d29bd6f2e60dccb20941982b3`, with stub Codex children. |
| Run location | passed | The auto fixture calls the runner from the parent directory and verifies that the child and guard run in the supplied checkout. |
| Gate target | not run | Full exact-head verification and independent review remain with Kyle. Focused tests and static checks were exercised locally. |
| Home and temporary paths | passed | `test_review_child_environment_keeps_only_the_codex_login` proves the isolated home, readable dedicated login and certificate path. `test_review_without_codex_home_names_the_refusal_before_launch` proves the required path. |
| Tool discovery | passed | Fixture PATH locates the real Git and fake Codex binary. The Codex repair bundle and Kyle scratch staging contain byte-identical executable helpers. |
