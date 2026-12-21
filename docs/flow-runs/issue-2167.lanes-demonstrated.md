# Verification for #2167

<!-- lanes-demonstrated run=8f75abd23b4d44e1a751ea845ddc5686 plan=3a967a60126dc09d84ba5b53f2320ca85d035e3773d8e4edf3608c143276d0d0 -->

The first review covered `a3e89922`. Its pre-review gate passed with 17,222
tests passed and 12 skipped. After incorporating main through `22d1a143`,
`dea3b4a9` addresses the reviewer's rollover example. The updated
`test_deferred_review_medium_is_reconsidered_at_rollover` failed on the
single-precondition wording. All 167 routing tests passed with the fix.

After integrating #2171, the pre-review and finish gates each passed with
17,256 tests passed and 12 skipped. Both checked 180 registered controls.
AGY reviewed `79d6844b` at full scope. Its receipt is the only change in
`05dbde7e`. The subsequent merge from main at `19618673` changed the
shared flow-auto checksums. The parity test rejected the stale digest.
Both generators agreed on the combined output across all 492 files.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree for both checkpoints. The main checkout was outside the edit scope. |
| Harness | passed | Claude source procedures and generated Codex, Antigravity and Qwen packages passed their build checks at a3e89922. Live installs were outside scope. |
| Driver | passed | `test_referee_precedes_fix_and_receipt` covered flow, AGY, Codex, Qwen, Gemma and Copilot. At dea3b4a9, `make delegated-core-check driver-parity-check command-docs-budget-check` checked four renders, 96 pairs and 116 budgets. |
| Coordination | not run | Kyle coordination behaviour unchanged. |
| CI provider | passed | [Woodpecker PR run 4407](https://woodpecker.essent-ai.com/repos/1/pipeline/4407) passed on 05dbde7e. The refreshed PR and main each need their own result. |
| Project state | not run | No new opt-in state. |
| Toolchain version | passed | Local uv 0.12.5 and Python 3.11.16 ran the routing tests. PR run 4407 used the pinned Python 3.11 image for validation. |
| Clone shape | passed | Full local history. The a3e89922 qualification also exercised depth-1 and depth-1 with filter=tree:0. |
| Run location | passed | Repository checks from the CPP root and `make -C` for a disposable checkout at dea3b4a9. |
| Gate target | passed | CPP's own `flow-finish-gate.sh --pre-review` ran `make verify` at a3e89922, including 180 registered controls. |
| Wave role state | not run | No wave lifecycle change. |
| CI shape identity | passed | Local non-root `codex-review-run.sh --qualify-only` at a3e89922 reported GOOD on both clones, each with 330 passed and 6 skipped. Root image unexamined. |
| Source permissions | passed | Compared all 492 generated Codex files at dea3b4a9 with a fresh umask 000 checkout in a private directory. Observed 0666 and 0777 inputs, identical output bytes and passing `make codex-skills-check` on both builds. |
| Home and temporary paths | not run | No changes to path handling. |
| Tool discovery | passed | Host PATH via `make verify`, plus staged Git and Make in the a3e89922 local qualification. |
| CI environment | passed | Local verification and CI=true in both isolated qualification clones. Woodpecker run 4407 passed on 05dbde7e. |

## Readers

- The prompt parity test checks five policy blocks. Removing the ceiling
  from every copy triggers the mandatory-clause check even when all match.
  These tests measure prompt content. Model decisions can still vary.
- The three runner manifests passed `sha256sum -c` against the real modules.
  No live installation was performed.
- Generated Codex and Antigravity flow-auto instructions contain the
  referee step. The frozen and current Codex builders agreed on identical
  inputs. The Qwen build retained its supported inventory, which excludes
  native flow-auto. The delegated Qwen procedure includes the step.
- Monthly instructions were checked against the issue contract. No live
  rollover was performed. The receipt format is unchanged. The full suite
  included `tests/test_counter_model_delta_base.py`.
