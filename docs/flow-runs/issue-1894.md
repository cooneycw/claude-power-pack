# Flow run record - issue #1894

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=5bb1af5bffc64c1f9fc514689b355646 -->
## Run 1

- Run-id:            5bb1af5bffc64c1f9fc514689b355646
- Run-start:         2baad71b2765b96263de38e2c323a1b63b1db322
### Section B evidence
commits: branched from #1893 receipted HEAD 2baad71b on top of origin/main fec049c4 (dependencies #1886, #1889, #2056, #1890, #1891, #1892, #1893 landed); PRs: none open for #1894; dup/super: none.

### Section C - the approved plan
1. `docs/ANTIGRAVITY_SETUP.md` - comprehensive AGY Option B setup, ownership, opt-in/adoption, local additions, update/status/drift, verification with demonstrated failure inputs, failure recovery, uninstall, and honest parity limits reference.
2. `docs/HOST_MANAGED_ARTIFACTS.md` - add Antigravity Option B topic/command skills (`~/.gemini/config/skills/`) and global rules (`~/.gemini/config/GEMINI.md`) inventory, recovery, and uninstall sections and link `docs/ANTIGRAVITY_SETUP.md`.
3. `docs/agents/counter-model-evidence.md` - document the concrete schema-5 AGY+Codex pairing example (`--implementer-agy-conversation-id`, `--reviewer-thread-id`, `--review-tree`), committed AGY+Codex receipt evidence, and demonstrated failure inputs.
4. `README.md` - update Antigravity managed-host summary, `/cpp:init` independent capability list, host setup bullet, and project structure entry with link to `docs/ANTIGRAVITY_SETUP.md` and honest parity limits.
5. `docs/measurements/antigravity-walkthrough-1894.md` - bounded live walkthrough executed in a disposable `$HOME` and unrelated temporary repository covering skill install/load, foreign skill preservation across stale refresh, global rules, global MCP, install/counter-model receipts, demonstrated failure inputs, and explicit deferred/unexercised lanes.
6. `tests/test_antigravity_docs_1894.py` - verify all documented scripts and control directories exist and execute the documented walkthrough commands end-to-end in `tmp_path` with positive and negative inputs.
7. `docs/flow-runs/issue-1894.md` - approved flow plan record.
8. `docs/flow-runs/issue-1894.lanes-demonstrated.md` - run-anchored lane demonstration table.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree exercised during implementation; bounded walkthrough and test build clean committed git snapshots exercising main-checkout behavior |
| Harness | will test | Claude install and Codex install parity gates (`make codex-skills-check`, `make antigravity-skills-check`, `make qwen-skills-check`, `make codex-skill-links-check`) plus disposable-HOME Antigravity Option B walkthrough exercised; live AGY/Codex model invocations not covered in CI |
| Driver | not applicable | documentation, bounded walkthrough, and doc-verification test only; driver command surfaces untouched |
| Coordination | not applicable | without Kyle only; Kyle Stage 3 container dispatch remains an explicit deferred item in docs |
| CI provider | not covered | offline docs checks, walkthrough, and pytest run locally; Woodpecker PR CI runs full verification |
| Project state | will test | both a repository that has adopted a feature's file or record (temp repo with `.claude/cpp-install.json` selecting `antigravity` and adopted disposable `$HOME/.gemini/config`) and one that has not (unrelated temp repository with no CPP receipt) tested |
| Toolchain version | not covered | the host or container's installed versions exercised in `.venv`; CI's pinned uv and Python run in Woodpecker |
| Clone shape | will test | a full clone with all refs exercised locally; depth-1 and depth-1 with filter=tree:0 not covered here |
| Run location | will test | invoked from the CPP root (`make` doc gates) and from another directory (unrelated temp repository loading installed AGY skills and verifying receipts) both tested |
| Gate target | will test | CPP itself (`make` doc/link/budget/security gates) and a consumer with its own interpreter and PATH (unrelated temp repository + isolated disposable `$HOME`) both tested |
| Wave role state | not applicable | wave registry untouched |
| CI shape identity | not covered | non-root local exercised here; real uid 0 pinned image runs in CI |
| Source permissions | will test | ordinary umask (`umask 022`) exercised; umask 000 not covered here |
| Home and temporary paths | will test | private HOME and direct TMPDIR under `tmp_path` exercised in bounded walkthrough and tests without touching operator `$HOME`; symlink TMPDIR not covered here |
| Tool discovery | will test | host PATH with `shutil.which` guards exercised; minimal runtime PATH with staged Git and Make not covered here |
| CI environment | will test | CI unset exercised locally; CI=true runs in Woodpecker |
