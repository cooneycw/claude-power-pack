<!-- lanes-demonstrated run=d6683b4465bb40d6a392a77895c7ec74 plan=056d8b0c673a8109a0bbd72a473607a303f820e22c1f35b680471cbb9ca8acf8 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree and disposable committed git repos verified in `tests/test_qwen_run.py`, `controls/qwen-run`, and live probe calls |
| Driver | passed | Delegated read-only runner `lib/qwen_run.py` / `scripts/qwen-run.py` verified across all 5 layers, 10 negative-control cases, and 3 bounded live calls against local `qwen 0.15.10` + Ollama `0.40.21`; `/flow:auto` not covered |
| Toolchain version | passed | Host installed Python, uv, git, ruff, mypy, pytest, and `qwen 0.15.10` passed all targeted and live checks; CI's pinned uv and Python not covered until PR |
| Run location | passed | Invoked from CPP worktree root and from external temporary directories via `--root` in `tests/test_qwen_run.py` and `controls/qwen-run/run-case.py` |
| Source permissions | passed | `0444`/`0500` committed snapshot, `0600` `O_NOFOLLOW`/`O_EXCL` packet writer, and symlink containment verified in `tests/test_qwen_run.py` |
| Home and temporary paths | passed | Physical-first + lexical scratch guard (`alias/..`), isolated `HOME`, and `GIT_CONFIG_NOSYSTEM=1` verified in `tests/test_qwen_run.py` |
| Tool discovery | passed | Allowlisted `PATH` resolution and missing-`qwen` refusal (with `shutil.which` precondition assert) verified in `tests/test_qwen_run.py::test_missing_qwen_binary_and_receipt_and_bad_timeout_refused` |
