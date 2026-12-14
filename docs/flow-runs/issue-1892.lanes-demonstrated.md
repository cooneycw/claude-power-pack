<!-- lanes-demonstrated run=dde2606c093841ab9353f2239e926374 plan=92ba8b665b89883d9e8a302c2174a9f79c9369507759add172263f7af7668918 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Regular checkout and linked worktree source fixtures both verified in `tests/test_install_drift.py::test_agy_option_b_pristine_install_passes_and_leaves_foreign_skill_untouched` and `controls/antigravity-install-drift` |
| Toolchain version | passed | Host installed Python, uv, PyYAML, bash, shellcheck, ruff, mypy, pytest, and git passed all targeted checks; CI's pinned uv and Python not covered until PR |
| Clone shape | passed | Full clone with all refs and linked worktree verified in `tests/test_install_drift.py` and `controls/antigravity-install-drift/run-case.py`; depth-1 and filter=tree:0 not covered |
| Run location | passed | Invoked both from CPP root and from external `cwd` (`ext_cwd`) in `tests/test_install_drift.py` and `controls/antigravity-install-drift/run-case.py` |
| Source permissions | passed | Altered POSIX mode (`bad-altered-mode` / `chmod 0755`) and unreadable permissions (`chmod 000` on `boot/SKILL.md` + corrupt `ownership.json`) passed in `tests/test_install_drift.py` and `controls/antigravity-install-drift` |
| Home and temporary paths | passed | Isolated `HOME=$(mktemp -d) GIT_CONFIG_NOSYSTEM=1 pytest`, `CPP_INSTALL_DRIFT_HOME`, and tmpfs `scratch_home` all passed cleanly |
