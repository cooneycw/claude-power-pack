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
