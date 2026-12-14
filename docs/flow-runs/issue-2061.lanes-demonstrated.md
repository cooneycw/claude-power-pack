# Lanes demonstrated - issue #2061

<!-- lanes-demonstrated run=dad47726ca1c4f33bd0820cc35b40634 plan=1ddce99371a39ca55f5f3e0fc4475e75d62128986adec6cd6c2fb13c500a8f86 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | `tests/test_claude_run.py` and `controls/claude-run` (11/11 strict under `PYTHONOPTIMIZE=1`) passed on standalone temp repos and linked worktrees (`test_bad_timeout_and_tmpdir_in_linked_git_metadata_refuse_before_launch`, `bad-tmpdir-linked-git-dir`). |
| Harness | passed | `make codex-skills-check` verified generated Codex skills `claude-ask` and `claude-code_review`; `tests/test_antigravity_command_skills.py` and `make antigravity-skills-check` verified AGY command skill packaging; claude install and live non-Claude harness smoke run remain deferred until post-reset. |
| Project state | passed | `test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer` proved both a repository adopting a counter-model receipt (`counter-model-receipt.py write --scope diff-only --reviewer-session-id` + `render` with `codex/gpt-5.4` implementer and `claude/claude-sonnet-4-6` reviewer) and one without (`/claude:ask`). |
| Toolchain version | passed | Demonstrated on the host's installed Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict `controls/claude-run`, `make codex-skills-check`); CI's pinned uv and Python are covered on PR CI. |
| Run location | passed | `test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer` passed from both repo root (`repo`) and an outside working directory (`elsewhere`). |
| Source permissions | passed | `test_snapshot_modes_alone_stop_workspace_write`, `bad-planted-write`, and `bad-tmpdir-linked-git-dir` passed with 0444/0500 read-only snapshot bits and zero-write git metadata checks. |
| Home and temporary paths | passed | Verified allowlisted child env across version/auth/model phases (`test_child_env_is_an_allowlist_across_version_auth_and_model_phases`), isolated empty `HOME`/`XDG_*` `claude auth status --json` check, and disposable self-cleaning `TMPDIR` pytest execution. |
