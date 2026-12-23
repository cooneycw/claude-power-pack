# Issue #2195 verification

<!-- lanes-demonstrated run=08db71cdb0ac486fa3caec825e9facde plan=054a858b7594a6411a1ef0003cd86e80ebe3ab55a02b7a10346afc9b8f7ea462 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Ran all five affected test modules in the linked issue worktree. |
| Toolchain version | passed | The local pytest run used Python 3.11.18 and uv 0.13.15. |
| Clone shape | passed | The issue worktree used the full clone. Git reported is-shallow-repository false. |
| Run location | passed | Invoked the tests at the CPP root. |
| Gate target | passed | The CPP checkout passed all 41 fast verify targets. |
| Wave role state | passed | TestLeftoverSocketIsNotProofOfLife registered a fresh role and confirmed stale ownership after SIGKILL. |
| CI shape identity | passed | Non-root local execution as uid 1000. Root image unexamined. |
| Source permissions | passed | Ran all affected modules under umask 022. |
| Home and temporary paths | passed | Ordinary host HOME and direct /tmp for the targeted run. |
| Tool discovery | passed | Host PATH provided Python, bash, jq and flock. |
| CI environment | passed | The five modules ran with CI unset and 12 focused cases passed again with CI=true. |
| Reader: probe and launcher cleanup tests | passed | test_review_reaps_a_probe_that_ignores_term covered both probe variants. test_term_resistant_child_retains_locks_after_its_launcher_dies verified the resumed launcher. |
| Reader: cancellation and registry probes | passed | test_live_read_errors, test_death_confirmation_requires_absence and the cancellation tests covered disappearance, permission errors and live witnesses. |
| Reader: supervise owner cleanup | passed | test_owner_gone_requires_confirmed_absence, test_an_owner_that_cannot_be_read_is_spared and test_owner_gone_reads_a_reused_pid_as_gone_and_never_errs_toward_killing covered absence, unreadability and reuse. Compared the zombie and start-time checks with c76d91ec byte for byte. |
