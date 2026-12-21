# Lanes demonstrated - issue #2064

<!-- lanes-demonstrated run=8d0df7a44da64b86b02a298476d70b1d plan=aee1ab5d88f9d24057e52e96b18f544638823cdb0d10d49b4d3b7d26465ed9b5 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree (`issue-2064-agy-suite`) and disposable git/non-git fixtures in `tests/test_agy_run.py` and `controls/agy-run/` |
| Driver | passed | `lib/agy_run.py` + `scripts/agy-run.py` (`status`, `exec`, `ask`, `code-review`, `validate`), `.claude/commands/agy/{status,exec,auto,help}.md`, and `tests/test_driver_capability.py` |
| Toolchain version | passed | Local Python/uv toolchain running `pytest`, `ruff`, `mypy .`, `shellcheck`, and strict `PYTHONOPTIMIZE=1` controls |
| Run location | passed | Invoked from repository root and external directories via `--cwd` and `--root` in `tests/test_agy_run.py` and `controls/agy-run/` |
| Source permissions | passed | Atomic `0600` sibling-temp + `os.link` outputs in `tests/test_agy_run.py`; `0444`/`0500` snapshot checks preserved; canonical `go-w` modes on `scripts/` and `lib/` |
| Home and temporary paths | passed | Isolated `HOME`, disposable `TMPDIR`, symlink output refusal, and linked-worktree git-dir `TMPDIR` refusal |
| Tool discovery | passed | Allowlisted `PATH` resolution, missing `agy`, unpinned version, `ENOEXEC`, missing paired `lib/agy_run.py`, and competing `PYTHONPATH` tests |
