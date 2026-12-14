<!-- lanes-demonstrated run=42cd20396f0f423eb0040f0279cdfb7f plan=1e266549390da5801d5a2c0fa103afcb7213aafbb491d094bb3096fbdfddd739 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Linked worktree and disposable sandboxed homes verified in `tests/test_antigravity_global_rules.py` and `controls/antigravity-global-rules` |
| Toolchain version | passed | Host installed Python, uv, ruff, mypy, pytest, make, and `agy 1.5.30` passed targeted and live isolated-HOME checks; CI's pinned uv and Python not covered until PR |
| Run location | passed | Invoked from CPP root and from an external working directory (`external-cwd`) in `tests/test_antigravity_global_rules.py::test_json_output_external_cwd_and_antigravity_adapter_integration` |
| Source permissions | passed | Unreadable `chmod 000` source/target, invalid UTF-8 bytes, advisory lock contention, and symlink refusal verified in `tests/test_antigravity_global_rules.py` and `controls/antigravity-global-rules` |
| Home and temporary paths | passed | Isolated `HOME=$(mktemp -d) GIT_CONFIG_NOSYSTEM=1 pytest`, `--home`, `--agy-config`, and isolated-HOME live `agy 1.5.30` two-repo verification all passed cleanly |
