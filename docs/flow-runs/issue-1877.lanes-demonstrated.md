# Evidence for issue #1877, run 1

<!-- lanes-demonstrated run=c799cb6e95da4838876b844475ee8755 plan=e0d76f9cdf13ebf856b5bc29a76d298baf750faa05f588e8ced6e76f20a1b715 -->

The local pre-review gate at `e125666b` passed 17,229 tests with 12 skips
on rerun. An earlier private Git checkout failure passed in isolation first.
Local CI qualification ran 330 tests and skipped six in each clone.
[Woodpecker build 4400](https://woodpecker.essent-ai.com/repos/1/pipeline/4400)
passed for the first head of PR #2171, `0234f27a`. The provider results below
refer to that commit. The merge checks run separately on the final head.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | The gate ran in the linked issue worktree. A fresh main checkout of `e125666b` passed all 16 selected capture and packaged-helper tests under CI=true. |
| Harness | passed | `make codex-skills delegated-core-check` checked the Claude sources and generated Codex packages. AGY compared all five bundled contract copies. No live install. |
| Driver | passed | `test_fix_capture_at_pr_creation` exercised all seven command documents. Removing the pointer from each breaks routing. No live delegation. |
| Coordination | passed | `test_fix_capture_posts_only_validated_pair_to_one_issue` ran locally without Kyle using an offline gh fixture. |
| CI provider | passed | The strict pull_request lookup for `0234f27a` returned Woodpecker success on build 4400. |
| Project state | passed | The publication fixture exercised missing evidence, an existing paginated pair, conflicting evidence and an ambiguous issue link. Only the first permits a new comment. |
| Toolchain version | passed | Local uv 0.12.5 and Python 3.11.16 passed. Build 4400 ran validate in the digest-pinned uv Python 3.11 image with the frozen lockfile. |
| Clone shape | passed | The worktree has full history. `codex-review-run.sh --qualify-only` also passed depth-1 and filtered local clones. |
| Run location | passed | The gate ran from CPP. `test_generated_flow_auto_package_runs_optional_finish` exercised a temporary consumer. Both qualification clones verified external cwd. |
| Gate target | passed | The pre-review gate tested CPP. The packaged helper fixture ran finish against a consumer with its own PATH. |
| CI shape identity | passed | Local qualification was GOOD at uid 1000. Build 4400 ran `ci-shape-ci`, which requires actual uid and euid 0 and verifies the image receipt against the commit. |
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
