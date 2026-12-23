<!-- lanes-demonstrated run=fb99c9d4bdcd449d9ad2da2f441bc97e plan=afe2855257cfa5f51f12ee29858d63940a35d7061fbdfa7c9f0b3013ed2c2bb2 -->

Rewritten by the finishing session (claude-complete-worker-03) after Codex pass 1, which found several rows claimed more than their evidence showed. Run 1's approved section changed by one character (a U+2014 in its Section B evidence became "-", ratified by the orchestrator at mailbox rev 40), so the plan-record tool cannot check these rows against that plan; they are kept anyway as the record of what was demonstrated.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree `../claude-power-pack-issue-2205-fix-claude-run-native-claude-reviews-refused-rate` (slotted pre-review gate, `tests/test_claude_run.py` 164 passed) plus disposable linked-worktree repositories built by `controls/claude-run` (`linked_worktree: true`) |
| Harness | passed | Claude install: `scripts/claude-run.py code-review` run live on Claude Code 2.1.356 against this branch, plus the `lib/claude_run.MANIFEST.sha256` integrity tests (`tests/test_claude_run.py`, `tests/test_flow_helpers_install.py` in the gate). Codex install: `make codex-skills` regenerated the `flow-doctor` and `flow-repair` mirrors of `lib/claude_run.py` and its manifest, `attribute-input-delta.py` re-derived their 4 baseline rows, and `tests/test_antigravity_codex_parity.py` passed (37). The Codex mirror's bytes are checked; it was not executed as a runner |
| Project state | passed | Adopted: this CPP checkout carrying `lib/claude_run.MANIFEST.sha256` (live run and manifest tests). Not adopted: the disposable fake-Claude repositories `controls/claude-run` builds, with no CPP files |
| Toolchain version | passed | Host Python 3.11 with uv, and live Claude Code 2.1.356 (`written_at` and `usageScopes.others.<hex>`); the 2.1.322 shape stays covered by `test_rate_limit_info_accepts_the_live_2_1_322_shape`. CI's pinned uv and Python: PR CI pipeline, recorded in the PR body |
| Run location | passed | From the CPP worktree root with `--root` naming a different repository (every `controls/claude-run` case). Not demonstrated: launching the runner from a working directory outside the CPP checkout |
| Gate target | passed | CPP itself (slotted `flow-finish-gate.sh`) and the disposable fake-Claude repositories in `controls/claude-run` (`check-negative-controls.py --strict --control controls/claude-run`: PASS) |
| CI shape identity | passed | Non-root local: `codex-review-run.sh` qualification before Codex pass 1 (`CI_SHAPE: GOOD`). The uid 0 image runs only in PR CI, recorded in the PR body |
| Source permissions | passed | Every baseline derivation and test run under `umask 022`, after `git ls-files -z \| xargs -0 chmod g-w` and a clean mirror rebuild |
| Home and temporary paths | passed | Default `HOME` (not isolated) for the live run and the controls. `TMPDIR` pointed into git metadata refuses before launch (`test_bad_timeout_and_tmpdir_in_linked_git_metadata_refuse_before_launch`); otherwise pytest `tmp_path` |
| Tool discovery | passed | Host `PATH` resolving the live `claude` 2.1.356, and the controls' `PATH` with a fake `claude` shim prepended. Not demonstrated: a minimal `PATH` |

### Readers of changed outputs

| Reader | Verification |
|---|---|
| `scripts/claude-run.py` | Loads `lib/claude_run.py`, verifies `lib/claude_run.MANIFEST.sha256`, prints `CLAUDE_RUN: refused (<msg>)` with the drift names; `tests/test_claude_run.py`, `controls/claude-run`, and the live run |
| `scripts/flow-helpers-install.sh` | Installs and `--check`s `claude_run.py` against its manifest; `tests/test_flow_helpers_install.py` |
| `controls/claude-run/run-case.py` and `scripts/check-negative-controls.py` | Read the updated `good-rate-limit-event` and `bad-unexpected-rate-limit-key` fixtures; strict check PASS |
| `tests/test_claude_run.py::test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames` | Reads and mutates `good-rate-limit-event/case.fixture`; green |
| `scripts/codex-skill-sync.py` and `tests/test_antigravity_codex_parity.py` | Mirror `claude_run.py` and its manifest into `codex/skills/flow-{doctor,repair}/lib/`; baseline re-derived, parity 37 passed |
| Claude, through the code-review prompt | Receives the literal-brackets instruction; `test_code_review_prompt_requires_literal_brackets_the_receipt_parser_reads` feeds the real `build_prompt` output |
| `scripts/counter-model-receipt.py parse` | Reads the review that prompt asks for: `### [MEDIUM]` is a finding, `### MEDIUM` a format-mismatch (same test) |
