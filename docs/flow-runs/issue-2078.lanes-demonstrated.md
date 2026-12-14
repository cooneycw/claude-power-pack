<!-- lanes-demonstrated run=21ce2b6121074ca39d7b2f72dc2d77aa plan=38f2f30474a129c8fa78a83f447335a8abb100464d902ab2ecc972f3cac74152 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated main-checkout fixture repos in `tests/test_qwen_skill_sync.py`, `tests/test_qwen_command_skills.py`, `tests/test_host_update_adapters.py`, and `controls/qwen-skill-install-fidelity` |
| Clone shape | passed | full clone with all refs and `depth-1` shallow clone (plus worktree shape) under 022 and 000 umasks in `tests/test_host_update_ci_shape.py::test_actual_entry_source_shapes`; `depth-1` with `filter=tree:0` not tested |
| Run location | passed | invoked from the cpp root (`pytest`, `check-negative-controls.py --strict`, `make antigravity-skills-check`) and from isolated temp directories (`tests/test_qwen_skill_sync.py`, `tests/test_host_update_ci_shape.py`) |
| Home and temporary paths | passed | disposable homes, `O_NOFOLLOW` prefix/symlink confinement, lexical + physical overlap refusal, scratch home tmpfs fallback, and `scripts/check-host-account-paths.py --root .` |

<!-- lanes-demonstrated run=7c17c6f2f8014c88b651f0f668065cf4 plan=0fd7d62c851c46a0b0d68ab20fa2d4b3fb9c651b19753f52da6b605ddd04ef1f -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated fixture repos in `tests/test_qwen_skill_sync.py`, `tests/test_host_update_adapters.py`, and strict controls |
| Run location | passed | invoked from the cpp root and from another directory with direct/aliased `TMPDIR` inside protected packages |
| Home and temporary paths | passed | equivalent deferred paths (`~/.qwen/../.qwen/skills`, `~/shortcut/../skills`), symlinked default-output canonical-source refusal, foreign sibling symlinks preserved, and protected `TMPDIR` scratch redirection |

<!-- lanes-demonstrated run=7c9287b48ab240d4bc738f777898493b plan=5b465ff07d7297c2d2b200c909890122f55e28549779f648df70a28bd609b03a -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated fixture repos in `tests/test_qwen_skill_sync.py` and strict controls |
| Run location | passed | invoked from the cpp root and from another directory with relative `TMPDIR=scratch` and harmless `..` scratch paths |
| Home and temporary paths | passed | combined AGY+Codex+Qwen scratch isolation under protected `TMPDIR`, relative/dotdot `TMPDIR` resolution, and `chmod 000` legacy package returning `unknown` (exit 4) |

<!-- lanes-demonstrated run=5f2740ef59684d91b66754baab4e606a plan=c694e80124af4a2f90fba357d0911bc44a310c86d2d5816933a5293859c4377c -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_qwen_global_rules.py` and `controls/qwen-global-rules` |
| Run location | passed | invoked from repo root and from another directory (`tests/test_qwen_global_rules.py`, `controls/qwen-global-rules`) |
| Home and temporary paths | passed | disposable homes, root-to-leaf `O_NOFOLLOW` confinement, symlinked home/ancestor/FIFO refusal, restrictive `0400`/`0600` backup modes, umask preservation, lexical+physical deferral, and `scripts/check-host-account-paths.py --root .` |
