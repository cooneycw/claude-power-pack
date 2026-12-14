<!-- lanes-demonstrated run=21ce2b6121074ca39d7b2f72dc2d77aa plan=38f2f30474a129c8fa78a83f447335a8abb100464d902ab2ecc972f3cac74152 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated main-checkout fixture repos in `tests/test_qwen_skill_sync.py`, `tests/test_qwen_command_skills.py`, `tests/test_host_update_adapters.py`, and `controls/qwen-skill-install-fidelity` |
| Clone shape | passed | full clone with all refs and `depth-1` shallow clone (plus worktree shape) under 022 and 000 umasks in `tests/test_host_update_ci_shape.py::test_actual_entry_source_shapes`; `depth-1` with `filter=tree:0` not tested |
| Run location | passed | invoked from the cpp root (`pytest`, `check-negative-controls.py --strict`, `make antigravity-skills-check`) and from isolated temp directories (`tests/test_qwen_skill_sync.py`, `tests/test_host_update_ci_shape.py`) |
| Home and temporary paths | passed | disposable homes, `O_NOFOLLOW` prefix/symlink confinement, lexical + physical overlap refusal, scratch home tmpfs fallback, and `scripts/check-host-account-paths.py --root .` |
