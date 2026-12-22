# Lanes demonstrated - issue #2176

<!-- lanes-demonstrated run=95db4be98f144ddfa98671f364af546a plan=e074b7c3f4d3c7e77d82fea12c529fa3000ea29c9c5e7c36a53427fdfa4d86de -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_antigravity_command_skills.py`, `tests/test_agy_wave_worker.py`, `tests/test_flow_wave_mailbox.py`, `tests/test_flow_wave_registry.py`, `tests/test_codex_skill_sync.py`, and `tests/test_antigravity_codex_parity.py` (909 passed) executed in the `#2176` linked worktree (main checkout not run directly) |
| Harness | passed | Canonical `.claude/commands/flow/{register,wave}.md` and `scripts/flow-wave-{mailbox,registry}.sh` (Claude install) plus `make codex-skills`, `tests/test_codex_skill_sync.py`, `tests/test_antigravity_codex_parity.py` (37 passed), and `tests/test_antigravity_command_skills.py` (Codex/AGY skill builds) |
| Toolchain version | passed | Host bash, jq, flock, uv, and Python 3.11 via `make lint`, `make typecheck` (673 files), pinned `shellcheck`, and 909 focused tests; CI's pinned uv and Python exercised on Woodpecker PR CI |
| Wave role state | passed | `tests/test_agy_wave_worker.py::test_agy_cross_process_spoof_host_and_non_agy_callers_never_get_send_message_hint`, `test_agy_real_ancestry_same_pid_mixed_wave_and_returning_role` (fresh real-`agy` `measured` registrations, PID-spoof `declared` + legacy `resolved` rejection, pre-mailbox & in-use non-AGY listing, released-role `not-live`/`unknown`/`live` 5-field `send` tuple reader coverage, and returning-role release + cross-PID re-register withdrawal) |
| Tool discovery | passed | `tests/test_agy_wave_worker.py` and `tests/test_antigravity_command_skills.py` on host PATH (`bash`, `jq`, `flock`, `python3`, plus double-forked orphan ancestry test); minimal runtime PATH covered by `ci-shape-check` |
| CI environment | passed | Both `CI` unset (909 passed across all 6 focused suites) and `CI=true` (909 passed across all 6 focused suites); Woodpecker PR CI also runs with `CI=true` |
