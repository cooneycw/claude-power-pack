# Evidence for issue #1877, run 1

<!-- lanes-demonstrated run=c799cb6e95da4838876b844475ee8755 plan=e0d76f9cdf13ebf856b5bc29a76d298baf750faa05f588e8ced6e76f20a1b715 -->

The local pre-review gate at `e125666b` passed 17,229 tests with 12 skips
on rerun. An earlier private Git checkout failure passed in isolation first.
Local CI qualification ran 330 tests and skipped six in each clone.
The table records evidence available before opening the PR. Woodpecker
results belong to the PR head and can be checked on the linked build.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | The gate ran in the linked issue worktree. A fresh main checkout of `e125666b` passed all 16 selected capture and packaged-helper tests under CI=true. |
| Harness | passed | `make codex-skills delegated-core-check` checked the Claude sources and generated Codex packages. AGY compared all five bundled contract copies. No live install. |
| Driver | passed | `test_fix_capture_at_pr_creation` exercised all seven command documents. Removing the pointer from each breaks routing. No live delegation. |
| Coordination | passed | `test_fix_capture_posts_only_validated_pair_to_one_issue` ran locally without Kyle using an offline gh fixture. |
| CI provider | not run | Woodpecker receives the pull request after publication. |
| Project state | passed | The publication fixture exercised missing evidence, an existing paginated pair, conflicting evidence and an ambiguous issue link. Only the first permits a new comment. |
| Toolchain version | not run | Local uv 0.12.5 and Python 3.11.16 passed. The pinned CI toolchain is pending. |
| Clone shape | passed | The worktree has full history. `codex-review-run.sh --qualify-only` also passed depth-1 and filtered local clones. |
| Run location | passed | The gate ran from CPP. `test_generated_flow_auto_package_runs_optional_finish` exercised a temporary consumer. Both qualification clones verified external cwd. |
| Gate target | passed | The pre-review gate tested CPP. The packaged helper fixture ran finish against a consumer with its own PATH. |
| CI shape identity | not run | Local classification was GOOD at uid 1000. The uid 0 image remains UNKNOWN pending CI. |
| Source permissions | passed | Gate under umask 022 and qualification checkouts under 000 with source modes verified. |
| Home and temporary paths | passed | Local qualification verified private HOME and symlink temporary directories in both clones. |
| Tool discovery | passed | The gate used host PATH. Both local qualification runs verified staged Git and Make. |
| CI environment | passed | The local gate ran with CI unset. Both qualification runs verified CI=true. |

## Readers

| Reader | Result | Evidence |
|---|---|---|
| Reader: finish validator | passed | The publication tests feed the same answer text to the real validator. Noncanonical and trailing-space inputs fail, valid and bare CR inputs pass. |
| Reader: monthly report | passed | `test_fix_capture_posts_only_validated_pair_to_one_issue` feeds the posted pair into the report reader and observes MISSING become recorded. No live backfill. |
| Reader: Kyle and skillc | not run | Coordination tracked in cooneycw/kyle#2795 and cooneycw/skillc#823. Live adoption remains unverified. |
