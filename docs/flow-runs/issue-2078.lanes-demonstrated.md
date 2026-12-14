<!-- lanes-demonstrated run=5f2740ef59684d91b66754baab4e606a plan=c694e80124af4a2f90fba357d0911bc44a310c86d2d5816933a5293859c4377c -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_qwen_global_rules.py` and `controls/qwen-global-rules` |
| Run location | passed | invoked from repo root and from another directory (`tests/test_qwen_global_rules.py`, `controls/qwen-global-rules`) |
| Home and temporary paths | passed | disposable homes, root-to-leaf `O_NOFOLLOW` confinement, symlinked home/ancestor/FIFO refusal, restrictive `0400`/`0600` backup modes, umask preservation, lexical+physical deferral, and `scripts/check-host-account-paths.py --root .` |
