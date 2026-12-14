<!-- lanes-demonstrated run=acd3495c65ad40159e89fb3f0e0cf457 plan=81396018e3b0f1f8a186fbdc8e09d77f3c064044c6f1158c5b467836e46d886c -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | linked worktree and isolated disposable homes in `tests/test_antigravity_mcp.py` and `controls/antigravity-mcp` |
| Run location | passed | invoked from the cpp root and from another directory (`tests/test_antigravity_mcp.py`, `controls/antigravity-mcp`) |
| Home and temporary paths | passed | disposable homes, `O_NOFOLLOW` confinement, FIFO/symlink/corrupt refusal, restrictive `0600` modes, lexical+physical deferral, and `scripts/check-host-account-paths.py --root .` |
