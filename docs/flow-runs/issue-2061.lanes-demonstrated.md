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

<!-- lanes-demonstrated run=465f883b9c484213981a3b85d706c247 plan=055f5b61d1e26319f7a898cc1b9e4a19d5538e3b2fa09c7dc348abe1b29f201b -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 2 `tests/test_claude_run.py` (including 2,500-file snapshot, >185 KB stdin diff, file/dir/untracked/`.git/description` observation, and linked worktree) + `PYTHONOPTIMIZE=1` strict `controls/claude-run` (11/11) passed. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, `tests/test_flow_helpers_install.py`, and `tests/test_permissions_template_link_parity.py` passed; claude install and live smoke stay deferred until post-reset. |
| Project state | passed | `test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer` verified receipt rendering (`--scope diff-only --reviewer-session-id`), transcript persistence verification, and shared findings schema enforcement. |
| Toolchain version | passed | Demonstrated on the host's installed Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict controls); CI's pinned uv and Python are covered on PR CI. |
| Run location | passed | `test_code_review_schema_and_counter_model_receipt_with_claude_as_reviewer` passed from both repo root and an outside directory. |
| Source permissions | passed | `test_source_observation_catches_mode_dir_untracked_and_git_metadata_writes`, `test_snapshot_modes_alone_stop_workspace_write`, and `bad-tmpdir-linked-git-dir` passed. |
| Home and temporary paths | passed | Verified allowlisted env across version/auth/model phases, isolated `flow-helpers-install.sh` checkout and bundle installs, and self-cleaning disposable `TMPDIR` pytest execution. |

<!-- lanes-demonstrated run=743ebb0070b94b1b8917a7f084047f1a plan=59c376748bd6ac46bd1a88f5258c063f0694c75e508194af49c215b4c9d5a671 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 3 `tests/test_claude_run.py` verified clean reviews, deterministic cat-file interleaving, incomplete stdin refusal, mode-0200 unreadable fail-closed, empty non-ignored dir mode changes, `.git/objects/info/alternates` content hashing, linked worktree `.git` pointer changes, and strict `controls/claude-run` (11/11). |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, `tests/test_flow_helpers_install.py`, and `tests/test_permissions_template_link_parity.py` passed; isolated helper bundle install, `lib/claude_run.MANIFEST.sha256` tamper refusal, and installed-bundle `ask` + `code-review` execution all verified. |
| Project state | passed | Verified both clean (`None - no defects found.`) and findings reviews through `parse_review()`, canonical `<cpp-review-patch>` + persisted report agreement, and `counter-model-receipt.py write --scope diff-only --reviewer-session-id`. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `shellcheck`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR CI. |
| Run location | passed | Verified CLI execution from repo root, outside directory, and isolated installed `~/.claude/scripts/claude-run.py` bundle. |
| Source permissions | passed | Verified read-only snapshot bits, unreadable mode-0200 fail-closed, empty dir mode changes, and zero-write git metadata checks. |
| Home and temporary paths | passed | Verified isolated HOME/XDG, isolated helper bundle installs, and self-cleaning disposable `TMPDIR` pytest execution. |

<!-- lanes-demonstrated run=bf612138150648f1bde6d1f346e3ca6c plan=cdefd1e196fd972405d7b65fa5fbcfc78fcc63c3f55909565555347f80b810af -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 4 verified main checkout and linked worktree fixtures, ignored unreadable dir + initialized submodule pruning (`test_source_fingerprint_prunes_unreadable_ignored_dir_and_initialized_submodule`), and empty-dir mode check under `umask 077`. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, `tests/test_flow_helpers_install.py`, and `tests/test_permissions_template_link_parity.py` passed. |
| Project state | passed | Verified persisted code-review transcript 128-level depth limit and unpaired surrogate handling (`test_persisted_transcript_rejects_130_level_nesting_and_unpaired_surrogate`), `input_text` user blocks, and incomplete-stdin web egress disclosure. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified CLI execution from repo root and separate temp directories. |
| Source permissions | passed | Verified `umask 077` empty-dir chmod and ignored unreadable dir pruning. |
| Home and temporary paths | passed | Verified isolated HOME/XDG and self-cleaning disposable `TMPDIR` pytest execution. |

<!-- lanes-demonstrated run=007bc29ad1c343d7a904cbf120cfe948 plan=7d6fb29d13c623690f08195a9b6535965bd62b2a944eeed9516711a3715c1546 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 5 verified main checkout and linked worktree fixtures, arbitrary `.git` fixture file / bogus `gitdir:` / `.git` symlink non-pruning alongside verified nested `.git/HEAD` and real `gitdir:` boundary pruning (`test_dot_git_fixture_file_does_not_hide_subdir_mode_change`), and `umask 077` empty-dir mode detection. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, `tests/test_flow_helpers_install.py`, and `tests/test_permissions_template_link_parity.py` passed. |
| Project state | passed | Verified complete valid persisted code-review transcript accepted at exact 128-level nesting depth and refused at 129-level depth (`test_persisted_transcript_enforces_exact_128_depth_limit_and_rejects_surrogate`) alongside unpaired surrogate refusal and `/claude:ask`. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict `controls/claude-run`); CI pinned versions covered on PR. |
| Run location | passed | Verified CLI execution from repo root and separate temp directories. |
| Source permissions | passed | Verified `umask 077` empty-dir mode check with `.git` fixture file and ignored unreadable dir pruning. |
| Home and temporary paths | passed | Verified isolated HOME/XDG and self-cleaning disposable TMPDIR pytest execution. |

<!-- lanes-demonstrated run=57dfe65ea8754d238c1791bcbceb3e7c plan=65ca5513810f38aa7acd1bc372c9a3fb1f268435d52923cfe1064235f0df3150 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 6 verified invalid Git boundary non-pruning (missing space in `gitdir:...`, trailing space in `gitdir: ... `, dummy `.git/HEAD`-only dir) via `git rev-parse --resolve-git-dir` and verified unreadable `.git/HEAD` / pointer target fail-closed refusal (`test_invalid_git_boundaries_do_not_prune_and_unreadable_metadata_fails_closed`). |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, `tests/test_flow_helpers_install.py`, and `tests/test_permissions_template_link_parity.py` passed. |
| Project state | passed | Verified persisted code-review transcripts (exact 128 accepted vs 129 refused depth) and `/claude:ask`. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `test_bandit_audit.py`, `ruff`, `mypy`, `PYTHONOPTIMIZE=1` strict `controls/claude-run`); CI pinned versions covered on PR. |
| Run location | passed | Verified CLI execution from repo root and separate temp directories. |
| Source permissions | passed | Verified `umask 077` empty-dir mode check and mode-0000 `.git/HEAD` / pointer-target fail-closed refusal. |
| Home and temporary paths | passed | Verified isolated HOME/XDG and self-cleaning disposable TMPDIR pytest execution. |
