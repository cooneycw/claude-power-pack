# Flow run record - issue #1893

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=8b51071e6fb8456e859e89221aaffc71 -->
## Run 1

- Run-id:            8b51071e6fb8456e859e89221aaffc71
- Run-start:         3c289aec9660a26b71979df02a83efb4f099b7cb
### Section B evidence
commits: based on #1891 HEAD 3c289aec on top of origin/main 885eb84a (dependencies #1889, #1890, #1891, #1892 landed); PRs: none open for #1893; dup/super: none.

### Section C - the approved plan
1. `scripts/cpp-install-receipt.py` - add `antigravity` to `CAPABILITY_ORDER` (before `extras`), `CAPABILITY_DEPENDENCIES` (`("commands",)`), `CAPABILITY_REQUIRED` (`("agy-skills", "agy-global-rules")`), `CAPABILITY_OPTIONAL` (`("agy-second-opinion", "agy-playwright")`), `REFERENCES`, `STEP_REFS`, and derive `STEPS` from `CAPABILITY_REQUIRED.values()` while keeping presets 1..7 unchanged.
2. `scripts/antigravity-skill-sync.py` - add `#: HOST-SURFACE:` declaration (`none - builds into explicit --output-root or checks host read-only; host writes go through scripts/cpp-host-update.py`).
3. `scripts/host-surface-observe.py` - register `antigravity-global-rules.py` in `INVOCATIONS` (`[["--check", "--home", "{HOME}"]]`) so invoking it from `cpp/init.md` stays classified and observed.
4. `.claude/commands/cpp/init.md` - add `antigravity` to Step 3 capability selection, Step 4 write/credential inventory (single-line declaration + paths), Step 5 receipt IDs table, and a new `### Antigravity Execution` section guarded by `CPP_SECTION=antigravity` calling `scripts/cpp-host-update.py refresh --select antigravity`, `scripts/antigravity-global-rules.py --write --selected yes`, and optional `cpp_register_agy_mcp` (keeping `cpp-host-write.sh` invocation count at 14); update Step 7 `CPP_MCP_RECEIPT_MERGE` so `agy-second-opinion`/`agy-playwright` merge when either `mcp` or `antigravity` is selected; offset all added words via audited prose trims (`<= 19,467`, zero cap bump).
5. `.claude/commands/cpp/update.md` - explicitly state in Step 5a / Step 7.9a that shared `scripts/cpp-host-update.py refresh` (#1889) already refreshes adopted Antigravity Option B skills, global rules, and MCP checks with no separate per-CLI update block (keeping `cpp-host-write.sh` count at 4); offset added words (`<= 14,666`, zero cap bump).
6. `.claude/commands/cpp/status.md` - extend Step 8b to check Antigravity global rules via `scripts/antigravity-global-rules.py --check` (`--selected yes` when `.claude/cpp-install.json` selects `antigravity`, else `--selected auto`) and `/agy:*` commands, reporting `not-applicable` cleanly when unadopted and never collapsing `UNKNOWN`/drift into clean; offset added words (`<= 3,817`, zero cap bump).
7. `.claude/commands/cpp/help.md` - include Antigravity in the independent capability list within its existing word budget (`<= 1,148`).
8. `controls/antigravity-skill-build/codex-baseline.json` - re-attribute codex skill baseline after `cpp/help.md` edit.
9. `controls/cpp-capability-selection/control.json` - register 6 new AGY selection/round-trip cases and update `anchors/all-components.py` sha256.
10. `controls/cpp-capability-selection/run-case.py` - support real `plan -> write -> status` round-trip and custom receipt payloads (`PYTHONOPTIMIZE=1` safe).
11. `controls/cpp-capability-selection/anchors/all-components.py` - regenerate blind selection anchor from updated `scripts/cpp-install-receipt.py`.
12. `controls/cpp-capability-selection/cases/good-antigravity/case.json` - admitted `antigravity` section case.
13. `controls/cpp-capability-selection/cases/good-antigravity-required-commands/case.json` - admitted `commands` prerequisite for `antigravity`.
14. `controls/cpp-capability-selection/cases/good-antigravity-receipt/case.json` - valid `antigravity` real `plan -> write -> status` round-trip case.
15. `controls/cpp-capability-selection/cases/bad-unselected-antigravity/case.json` - refused unselected `antigravity` section case.
16. `controls/cpp-capability-selection/cases/bad-antigravity-unselected-cicd/case.json` - refused unselected `cicd` section under `antigravity`.
17. `controls/cpp-capability-selection/cases/bad-unselected-antigravity-receipt/case.json` - refused unselected `agy-skills` receipt step under `commands`.
18. `controls/cpp-install-receipt/control.json` - register 5 new AGY receipt round-trip cases.
19. `controls/cpp-install-receipt/run-case.py` - exercise real `plan -> init.md write/summary -> status` AGY round-trips including incomplete, missing dependency, missing step, missing reference, and repaired complete cases (`PYTHONOPTIMIZE=1` safe).
20. `controls/cpp-install-receipt/cases/bad-antigravity-incomplete/case.json` - selected AGY with omitted required `agy-global-rules` reads incomplete.
21. `controls/cpp-install-receipt/cases/bad-antigravity-missing-dependency/case.json` - AGY receipt missing required `commands` capability fails validation.
22. `controls/cpp-install-receipt/cases/bad-antigravity-missing-step/case.json` - AGY receipt missing required `agy-global-rules` step fails validation.
23. `controls/cpp-install-receipt/cases/bad-antigravity-missing-reference/case.json` - AGY receipt missing required `agy-skills` user-scope reference fails validation.
24. `controls/cpp-install-receipt/cases/good-repaired-antigravity/case.json` - repaired complete AGY `plan -> write -> summary -> status` round-trip.
25. `controls/cpp-host-install-receipt/anchors/assume-host-written.py` - regenerate host anchor from updated `scripts/cpp-install-receipt.py` keeping only the `host_ci_results` blinding.
26. `controls/cpp-host-install-receipt/control.json` - update regenerated `assume-host-written.py` sha256.
27. `tests/test_cpp_capability_plan.py` - add `Antigravity` execution guard heading, `antigravity` plan/dependency/optional-step tests.
28. `tests/test_cpp_install_receipt.py` - update pinned control cases list and add AGY receipt validation/incomplete tests.
29. `tests/test_antigravity_capability_integration.py` - end-to-end producer-to-consumer round-trip tests across adopted/unadopted, selected/unselected, incomplete AGY setup, `cpp/update.md` delegation, `HOST-SURFACE` checks, and preserved existing harnesses.
30. `docs/flow-runs/issue-1893.md` - approved flow plan record.
31. `docs/flow-runs/issue-1893.lanes-demonstrated.md` - run-anchored lane demonstration.

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | will test | linked worktree exercised in implementation and tests; main checkout path exercised via clean temp git clone snapshots in integration tests |
| Harness | will test | Claude install exercised via `cpp/{init,update,status}.md` and sandbox `$HOME`; Codex install parity verified via `make codex-skills-check`, `make antigravity-skills-check`, `make qwen-skills-check`, and `tests/test_antigravity_codex_parity.py`; live Codex/AGY CLI runs are not covered in CI |
| Driver | not applicable | capability planning, receipt, and `/cpp:{init,update,status,help}` docs only; delegated driver command surfaces untouched |
| Coordination | not applicable | without Kyle only; no Kyle coordination surfaces modified |
| CI provider | not covered | offline tests and controls exercise receipt/selection without live CI provider runs; host-CI contract preserved via `controls/cpp-host-install-receipt` |
| Project state | will test | both a repository that has adopted a feature's file or record (`.claude/cpp-install.json` selecting `antigravity` and adopted `~/.gemini/config`) and one that has not (no receipt / no `~/.gemini/config`) tested |
| Toolchain version | not covered | the host or container's installed versions exercised in `.venv`; CI's pinned uv and Python run the same suite in Woodpecker |
| Clone shape | will test | a full clone with all refs exercised locally including `--verify-provenance`; depth-1 and depth-1 with filter=tree:0 not covered beyond existing provenance tests |
| Run location | will test | invoked from the CPP root and from another directory (external `tmp_path` project directories using `CPP_DIR`) both tested |
| Gate target | will test | CPP itself (`make` gates) and a consumer with its own interpreter and PATH (isolated `tmp_path` project + `HOME`) both tested |
| Wave role state | not applicable | wave registry untouched |
| CI shape identity | not covered | non-root local verified here; real uid 0 pinned image runs in CI (tests avoid uid-dependent `chmod` traps) |
| Source permissions | will test | ordinary umask (`umask 022` with `chmod -R go-w`) verified; umask 000 not covered here |
| Home and temporary paths | will test | private HOME and direct TMPDIR under `tmp_path` exercised without touching operator `$HOME`; symlink TMPDIR not covered here |
| Tool discovery | will test | host PATH with `shutil.which` guards exercised; minimal runtime PATH with staged Git and Make not covered here |
| CI environment | will test | CI unset exercised locally plus `PYTHONOPTIMIZE=1` strict control runs; CI=true runs in Woodpecker |
