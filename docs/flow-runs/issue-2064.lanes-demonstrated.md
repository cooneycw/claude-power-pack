# Lanes demonstrated - issue #2064

| Lane | Demonstrated | Evidence |
|---|---|---|
| Checkout | yes | Linked worktree (`claude-power-pack-issue-2064-agy-suite`) and disposable git/non-git fixtures in `tests/test_agy_run.py` and `controls/agy-run/` |
| Driver | yes | `lib/agy_run.py` + `scripts/agy-run.py` (`status`, `exec`, `ask`, `code-review`, `validate`), `.claude/commands/agy/{status,exec,auto,help}.md`, and `tests/test_driver_capability.py` (`flow-driver-capability.sh show agy`) |
| Toolchain version | yes | Local Python/uv toolchain running `pytest`, `ruff`, `mypy .`, `shellcheck`, and strict `PYTHONOPTIMIZE=1` controls |
| Run location | yes | Invoked from repository root and external directories via `--cwd` and `--root` in `tests/test_agy_run.py` and `controls/agy-run/` |
| Source permissions | yes | Atomic `0600` sibling-temp + `os.link` outputs in `tests/test_agy_run.py`; `0444`/`0500` snapshot checks preserved; canonical `go-w` modes on `scripts/` and `lib/` |
| Home and temporary paths | yes | Isolated `HOME`, disposable `TMPDIR`, symlink output refusal, and linked-worktree git-dir `TMPDIR` refusal |
| Tool discovery | yes | Allowlisted `PATH` resolution, missing `agy`, unpinned version, `ENOEXEC`, missing paired `lib/agy_run.py`, and competing `PYTHONPATH` tests |
