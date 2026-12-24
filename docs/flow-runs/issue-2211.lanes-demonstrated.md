<!-- lanes-demonstrated run=c530be69434d40df939b333908476795 plan=bd42b020272c7b12be3a79c138dbb149dc3c4c03f16f156262277389a7012c51 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_claude_run.py` #2211 section (234 passed): T3 reviews the main checkout while a linked sibling works and the reverse, with real `push -u` and fetch in both layouts; live native reviews ran from the linked worktree (sessions `c8c20053-1ab8-4636-af23-02495f92e1a0`, `7b4c02c2-1439-4c9a-be7a-47df3c2b7744`, `95d1b6b2-0189-47b3-af72-275b9e7ed013`, `455bea21-f79b-4f58-9ed0-2940ddab75ee`) |
| Harness | passed | Real native `claude-run code-review` (claude/claude-opus-5-5, CLI 2.1.356, provenance session-persisted) answered while a real main-checkout fetch moved the shared refs and `FETCH_HEAD` mid-run (session `455bea21-f79b-4f58-9ed0-2940ddab75ee` on `f4f096f3`); Codex install not covered |
| CI shape identity | passed | Woodpecker pipeline 4506 on `03890dc0`: `ci-shape` GOOD at tier=image (depth-1 and depth-1-tree-0 lanes, root in the pinned image). Its `validate` step exposed a fixture that assumed git's init template creates `hooks/`; CI's staged git ships no templates. Fixed red-first (simulated templateless git: `claude exited 1` before, passed after) and re-run on the final head |
