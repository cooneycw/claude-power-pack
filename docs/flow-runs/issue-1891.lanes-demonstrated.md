<!-- lanes-demonstrated run=acd3495c65ad40159e89fb3f0e0cf457 plan=81396018e3b0f1f8a186fbdc8e09d77f3c064044c6f1158c5b467836e46d886c -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_antigravity_mcp.py` and `controls/antigravity-mcp` |
| Run location | passed | invoked from the cpp root and from another directory (`tests/test_antigravity_mcp.py`, `controls/antigravity-mcp`) |
| Home and temporary paths | passed | disposable homes, `O_NOFOLLOW` confinement, FIFO/symlink/corrupt refusal, restrictive `0600` modes, lexical+physical deferral, and `scripts/check-host-account-paths.py --root .` |

<!-- lanes-demonstrated run=3e8c0937a4684fcf8cf648383a7a755a plan=4fc946c783bdbaa489a59fc7777de70bf05e58899b3b09cb56a6a15ebb44038a -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_antigravity_mcp.py` and `controls/antigravity-mcp` |
| Harness | passed | `claude install` exercised via real `cpp-mcp-state.py begin --document .claude/commands/cpp/init.md` (`cpp_register_agy_mcp`) and real `.claude/commands/cpp/status.md` AGY MCP drift block in `tests/test_antigravity_mcp.py`; `codex install` verified via `tests/test_cpp_init_mcp_registration.py` |
| Run location | passed | invoked from the cpp root and from another directory (`tests/test_antigravity_mcp.py`, `controls/antigravity-mcp`) |
| Home and temporary paths | passed | root-to-config `O_NOFOLLOW`, symlinked home and ancestor refusal, unwritable `.cpp-managed`/`config` atomic rollback, FIFO spec/config/lock refusal, restrictive `0400`/`0600` backup modes, and `scripts/check-host-account-paths.py --root .` |

<!-- lanes-demonstrated run=6b9ff34cc71049dbbc91bb9c2f91e54f plan=94a15629cc33fa0c66ffd66469df2163afbec29f93a1f35313a7701ba1980213 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_antigravity_mcp.py`, `tests/test_mcp_json_override.py`, and `controls/antigravity-mcp` |
| Harness | passed | `claude install` verified via real `init.md` 3c + Step 7 `scripts/cpp-install-receipt.py` + `tests/test_mcp_json_override.py` with `agy` on PATH; `codex install` verified via `tests/test_cpp_init_mcp_registration.py` |
| Project state | passed | both `a repository that has adopted a feature's file or record` (installed/skipped AGY MCP rows in `.claude/cpp-install.json`) and `one that has not` (absent AGY MCP rows in `.claude/cpp-install.json`) tested in `tests/test_antigravity_mcp.py` |
| Run location | passed | invoked from the cpp root and from another directory (`tests/test_antigravity_mcp.py`, `controls/antigravity-mcp`) |
| Home and temporary paths | passed | end-to-end `scripts/cpp-host-update.py` verify/refresh with corrupt `mcp_config.json` and `--defer-surface`, lock-present unlocked snapshot retry, dual ledger+rollback failure reporting, full stdio arg redaction, and `scripts/check-host-account-paths.py --root .` |
