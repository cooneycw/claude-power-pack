# Lanes demonstrated - issue #1894

<!-- lanes-demonstrated run=5bb1af5bffc64c1f9fc514689b355646 plan=8f89a5f248197936ec4aa13d48768353dfc8382b9146303f1cf7f4f8e5eacc1e -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Implemented and verified in linked worktree; bounded walkthrough (`docs/measurements/antigravity-walkthrough-1894.md`) and `tests/test_antigravity_docs_1894.py` execute against clean committed git snapshots. |
| Harness | passed | Claude/Codex/Antigravity/Qwen skill checks (`make codex-skills-check`, `make antigravity-skills-check`, `make qwen-skills-check`, `make codex-skill-links-check`) and disposable-HOME Antigravity Option B walkthrough passed. Live paid AGY/Codex model sessions are explicitly not exercised in CI. |
| Project state | passed | Both adopted (temp repo with `.claude/cpp-install.json` selecting `antigravity` and disposable `$HOME/.gemini/config`) and unadopted (unrelated temp repo before receipt write) states exercised in `tests/test_antigravity_docs_1894.py`. |
| Clone shape | passed | Full clone verified locally (`git diff --check`, `make md-relative-links-check`, `make claude-md-links-check`). |
| Run location | passed | CPP root `make` doc/security/lint gates and external unrelated temp repository cwd loading installed Option B skills and checking receipts both passed. |
| Gate target | passed | CPP repo gates (`ruff`, `mypy`, `md-relative-links-check`, `claude-md-links-check`, `claude-md-budget-check`, `unicode-dashes-check`, `command-docs-budget-check`, `verify-coverage-check`, `lib.security gate flow_finish`) and isolated consumer temp repo + disposable `$HOME` both passed. |
| Source permissions | passed | Executed under `umask 022` with `chmod -R go-w .claude/ docs/ scripts/ lib/`. |
| Home and temporary paths | passed | Bounded walkthrough and `tests/test_antigravity_docs_1894.py` redirect `HOME` and `TMPDIR` into per-run disposable directories; operator `$HOME` untouched. |
| Tool discovery | passed | Real subprocess tests guarded with `shutil.which` and explicit `sys.executable` paths (`make binary-guards-check` green). |
| CI environment | passed | Local verification (`CI` unset) passed; `CI=true` full verification runs in Woodpecker PR CI. |
