# Lanes demonstrated - issue #2065

<!-- lanes-demonstrated run=d35784eb629b42b987861183bee125f9 plan=238048d42792130979abfebc3662ed12995b469cd55c9b8ecbc7ae88a4ea7040 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | `tests/test_copilot.py` and `controls/copilot-run` (28/28 strict under `PYTHONOPTIMIZE=1`) passed across standalone temp repos, non-repo greenfield cwd (`test_exec_runs_in_greenfield_cwd_with_large_stdin_and_scrubbed_env`), and linked worktrees. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and `make antigravity-skills-check` passed; claude install and live Kyle `#3009` gateway capture remain deferred until owner-enabled gateway access. |
| Driver | passed | `scripts/flow-driver-capability.sh`, `tests/test_driver_capability.py`, and `PYTHONOPTIMIZE=1` strict `controls/flow-driver-capability` passed covering `/flow:auto` and all delegated drivers (`codex:auto`, `qwen:auto`, `gemma:auto`, `copilot:auto`). |
| Project state | passed | Verified both a repository adopting Copilot/receipt fixtures (`tests/test_copilot.py` receipt/gateway controls) and a non-repo greenfield directory (`test_exec_runs_in_greenfield_cwd_with_large_stdin_and_scrubbed_env`). |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI's pinned uv and Python are covered on PR CI. |
| Run location | passed | Verified CLI invocations from the repo root and from separate temp working directories. |
| Wave role state | passed | `test_roster_annotates_copilot_auto_fence` verified a fresh role registered with `--driver copilot:auto` renders `driver=copilot:auto[impl-only,no-web,no-container,no-meta]`. |
| Source permissions | passed | Verified private 0700 temp home (`test_private_temporary_is_0700_and_removed`) and read-only snapshot controls remain intact. |
| Home and temporary paths | passed | Verified env-scrubbed private temp home, `TMPDIR` inside git worktree refusal, and self-cleaning disposable `TMPDIR` pytest execution. |
| Tool discovery | passed | Verified fake `claude` on `PATH` and missing `claude` refusal (`test_status_refuses_missing_env_and_missing_cli`). |

<!-- lanes-demonstrated run=c2523f996157484782c7738a0d0b4739 plan=c8f6d0b5a203aef11febba79f19a1374caa6c52786852768fcce5882906de3fe -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 2 verified zero-probe `TMPDIR` `st_mtime_ns` preservation inside checkouts and `.git/objects` (`test_private_temporary_never_probes_or_mutates_protected_git_tmpdir`) plus all `controls/copilot-run` cases (28/28 strict). |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and `make antigravity-skills-check` passed; claude install and live Kyle `#3009` capture stay deferred. |
| Driver | passed | Enrolled `copilot` in `delegated-core-vendor.py` (4/4 canonical), `check-driver-parity.py` (96/96 canonical pairs), `controls/delegated-core-vendor`, `controls/driver-parity`, `controls/flow-driver-capability`, `tests/test_driver_capability.py`, `tests/test_driver_parity.py`, and `tests/test_delegated_core_vendor.py`. |
| Project state | passed | Verified executable `/copilot:auto` plan-approval lifecycle (`reconcile` -> `begin-run` -> plan write -> `approve`) and greenfield non-repo cwd `exec`. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified invocations from repo root and separate temp working directories. |
| Wave role state | passed | `test_roster_annotates_copilot_auto_fence` verified fresh role `--driver copilot:auto` roster annotation. |
| Source permissions | passed | Verified private 0700 temp home and zero-probe git metadata mtime preservation. |
| Home and temporary paths | passed | Verified lexical + physical `TMPDIR` refusal before probing and self-cleaning disposable `TMPDIR` pytest execution. |
| Tool discovery | passed | Verified fake `claude` on `PATH` and missing `claude` refusal. |

<!-- lanes-demonstrated run=dab7528e116d4147af0fd70e066cc0b9 plan=c0e9d30ca8beb352d2886e39484877dbfcdcee079b8b08a83e97d62a5ba91907 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 3 verified physical-before-lexical `<symlink>/../scratch` `TMPDIR` refusal, looping symlink `TMPDIR` refusal, and zero-probe fallback selection (`test_private_temporary_physical_before_lexical_and_symlink_loop_refuses`). |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and `make antigravity-skills-check` passed. |
| Driver | passed | `delegated-core-vendor.py check` (4/4), `check-driver-parity.py` (96/96), and strict `controls/delegated-core-vendor` + `controls/driver-parity` passed after Step 5 `--implementer-gateway-log` update. |
| Project state | passed | Verified end-to-end Step 5 `copilot-run.py exec` -> `counter-model-receipt.py write --implementer-gateway-log ... --reviewer-session-id ...` -> `validate`, plus executable `flow-plan-record.py compliance` agreement and divergence. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `shellcheck`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified CLI invocations from repo root and temp working directories. |
| Source permissions | passed | Verified private 0700 temp home and zero-probe temp directory selection. |
| Home and temporary paths | passed | Verified physical-before-lexical `TMPDIR` resolution, symlink-loop refusal, zero-probe fallbacks, and self-cleaning disposable `TMPDIR` pytest execution. |
| Tool discovery | passed | Verified fake `claude` on `PATH`. |

<!-- lanes-demonstrated run=c280463b8b544a358819d305e45081f8 plan=7fc7449c8bac56d06412b604be2efb045297f0179c864c631b7d01d2c138bfdb -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 4 verified unconditional physical+lexical TMPDIR containment (refusing checkout-local `alias/../scratch` as well as external `<symlink>/..`), cross-checkout exec packet refusal, and unrelated-HEAD refusal. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and post-commit `make antigravity-skills-check` passed. |
| Driver | passed | `scripts/delegated-core-vendor.py`, `scripts/check-driver-parity.py`, and strict `controls/flow-driver-capability`, `controls/driver-parity`, and `controls/delegated-core-vendor` passed. |
| Project state | passed | Extracted and executed the actual documented `/copilot:auto` Step 5 bash block verbatim through `counter-model-receipt.py write` and `validate --required`, plus strict refusal of duplicate `verb` keys, 1500-level nesting, and malformed `image`/`document` sources. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified execution from repo root and separate temp directories. |
| Source permissions | passed | Verified private 0700 temp home and zero-probe temp selection. |
| Home and temporary paths | passed | Verified physical+lexical `TMPDIR` containment, symlink-loop refusal, and self-cleaning disposable `TMPDIR` pytest execution. |
| Tool discovery | passed | Verified fake `claude` on PATH and missing `claude` refusal. |

<!-- lanes-demonstrated run=89a111c82a40429f9eb7af2611283670 plan=67ed4bab105fae631283edef5ea70bcbb434574a7d1631202c744e35eac01cae -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 5 verified branch-switch unrelated-commit refusal (`tree_after`), invalid `cwd` (regular file, nonexistent dir, `.git`/`.git/hooks`) refusal, and Windows-path `cwd_rel` refusal. |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and post-commit `make antigravity-skills-check` passed. |
| Driver | passed | `scripts/delegated-core-vendor.py`, `scripts/check-driver-parity.py`, and strict `controls/flow-driver-capability`, `controls/driver-parity`, and `controls/delegated-core-vendor` passed. |
| Project state | passed | Executed documented Step 4, Step 5 pre-review (`review-tree --output`), and Step 5 post-review (`write --required` + `validate --file --required` + `validate --dir`) in three separate fresh shells in a repo carrying pre-existing historical receipts, plus closed-key validation on outer/nested `image`/`document`/`text` blocks. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified execution from repo root and separate temp directories. |
| Source permissions | passed | Verified private 0700 state dir and disposable `GIT_INDEX_FILE` tree snapshot. |
| Home and temporary paths | passed | Verified separate-shell external state dir handoff (`latest-exec.path`), physical+lexical TMPDIR containment, and self-cleaning disposable TMPDIR pytest execution. |
| Tool discovery | passed | Verified fake `claude` on PATH and missing `claude` refusal. |

<!-- lanes-demonstrated run=8cde72fc59d14e5fb0a99bae0ae4f282 plan=44abcb8abcc4f349acc248c3594cada8833de7dd6777ece244136622dc457769 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 6 verified `run_exec` refuses failed post-exec git tree snapshot (uninitialized nested repo) in an established Git checkout with exit 3 and no packet written while preserving greenfield non-repo `exec` (`test_exec_refuses_failed_git_tree_snapshot_while_preserving_greenfield_non_repo`). |
| Harness | passed | `make codex-skills-check`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_command_skills.py`, and post-commit `make antigravity-skills-check` passed. |
| Driver | passed | `scripts/delegated-core-vendor.py`, `scripts/check-driver-parity.py`, and strict `controls/flow-driver-capability`, `controls/driver-parity`, and `controls/delegated-core-vendor` passed. |
| Project state | passed | Verified tampered unrelated 40-hex `implementer_evidence.tree_after` fails `validate --file --required` against `tree_observation`, and both Step 5 bash blocks exit nonzero when an enrolled repo lacks `counter-model-receipt.py`. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `test_bandit_audit.py`, `PYTHONOPTIMIZE=1` strict controls); CI pinned versions covered on PR. |
| Run location | passed | Verified execution from repo root and separate temp directories. |
| Source permissions | passed | Verified private 0700 state dir and disposable `GIT_INDEX_FILE` tree snapshot. |
| Home and temporary paths | passed | Verified separate-shell external state dir handoff and self-cleaning disposable TMPDIR pytest execution. |
| Tool discovery | passed | Verified fake `claude` on PATH and missing `claude` refusal. |

<!-- lanes-demonstrated run=258fe014a0d94a0aba2294084e323eb8 plan=48c7c08ebdcf5972b7b29d315efdee852215c9a5525e44882414bf8fd7453b25 -->

| Lane | Result | Observation |
|---|---|---|
| Checkout | passed | Pass 7 verified ordinary `validate --file` (without `--required`) refuses a gateway implementer receipt with stripped `tree_observation` and tampered `tree_after`. |
| Harness | passed | `make codex-skills-check`, `tests/test_antigravity_codex_parity.py`, and post-commit `make antigravity-skills-check` passed. |
| Project state | passed | Verified `counter-model-receipt.py validate --dir docs/measurements/counter-model` passes across all committed historical receipts while rejecting stripped `tree_observation` on gateway implementer receipts. |
| Toolchain version | passed | Demonstrated on host Python 3.11.16 and uv (`pytest`, `ruff`, `mypy`, `validate --dir`); CI pinned versions covered on PR. |
| Run location | passed | Verified execution from repo root and temp directories. |
| Home and temporary paths | passed | Verified self-cleaning disposable TMPDIR pytest execution. |
| Tool discovery | passed | Verified fake `claude` on PATH. |
