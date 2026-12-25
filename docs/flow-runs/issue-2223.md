# Flow run record - issue #2223

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=1ed3669df8f447c5bead6d3221ddfb85 -->
## Run 1

- Run-id:            1ed3669df8f447c5bead6d3221ddfb85
- Run-start:         7d91b89ba7ded85efea05ba6a59e2e710b2e1128
- Issue:             #2223
- Base SHA:          7d91b89ba7ded85efea05ba6a59e2e710b2e1128
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, outbox-worker-new-01.md rev 2, GATE: GO-WITH-CONDITIONS #2223)
- Recorded at:       2026-12-24T13:10:00Z

### Section B evidence
Commits on origin/main since 2026-12-24T00:28:13Z: 7d91b89b (#2229/#2124), c457c88e (#2226/#2211), 4bd8aafa (#2225/#2212), 9cc99f55 (#2224/#2189); 7d91b89b and 9cc99f55 touch the issue's paths, neither changes a lib.* launch line.
Merged PRs since 2026-12-24: #2229, #2226, #2225, #2224, #2221.
Duplicate/superseding issues: none. #2208 (OPEN prerequisite, unmerged), #2148 (merged, sets the shape), #1957 (Nit Store).
Host sibling worktrees: #2208 worktree unpushed c29a9faa, 636226da, 8cbd5c11 (flow/ docs and tests/test_flow_command_import_isolation.py); #2192 worktree c8e2f62e touches no launch line; no other sibling touches these paths.
Detector evidence at 7d91b89b: 54 unsafe invocations in 30 non-flow files (150 violations); the issue body says 40 in 26.

### Section C - the approved plan
Gate conditions: scope is the 30 non-flow files and 54 invocations, zero exemptions. The invocation shape (inline #2148/#2208 shape with raised caps, or one audited launcher) waits for the owner's word-budget ruling; until then only shape-independent work is built (widened detector and inventories, the two shadowing reproductions, the check-cpp-init-cicd-args.py change with a new BAD control case for a launcher lacking -P). Doc lines start after #2208 merges and the ruling. Pinned readers move in the same commit as the doc lines they pin. Line 37 below applies only if the ruling is raised caps. Codex review --required plus a native Claude second review after #2220.

1. `.claude/commands/cicd/check.md` - isolate 1 `lib.cicd check` launch, keep CPP_RUNNER_TARGET_PATH handoff
2. `.claude/commands/cicd/container.md` - isolate 3 launches, drop `$PWD:` from PYTHONPATH
3. `.claude/commands/cicd/health.md` - isolate 1 launch
4. `.claude/commands/cicd/infra-discover.md` - isolate 1 launch
5. `.claude/commands/cicd/infra-init.md` - isolate 2 launches
6. `.claude/commands/cicd/infra-pipeline.md` - isolate 1 launch
7. `.claude/commands/cicd/init.md` - isolate 3 launches
8. `.claude/commands/cicd/pipeline.md` - isolate 3 launches, drop `$PWD:`
9. `.claude/commands/cicd/smoke.md` - isolate 1 launch
10. `.claude/commands/cicd/verify.md` - isolate 3 launches (the literal test_pythonpath_lib_depth pins)
11. `.claude/commands/cicd/woodpecker.md` - isolate 3 launches, drop `$PWD:`
12. `.claude/commands/cpp/init.md` - isolate the host-ci launch and the 4 `-c` blocks importing lib.*
13. `.claude/commands/cpp/status.md` - isolate 1 `lib.cicd detect` launch
14. `.claude/commands/project/init.md` - isolate 2 launches
15. `.claude/commands/secrets/delete.md` - isolate 2 `lib.creds` launches
16. `.claude/commands/secrets/get.md` - isolate 1 launch
17. `.claude/commands/secrets/help.md` - isolate the usage block
18. `.claude/commands/secrets/list.md` - isolate 2 launches
19. `.claude/commands/secrets/rotate.md` - isolate 2 launches
20. `.claude/commands/secrets/run.md` - isolate 2 launches
21. `.claude/commands/secrets/set.md` - isolate 2 launches
22. `.claude/commands/secrets/ui.md` - isolate 2 launches
23. `.claude/commands/secrets/validate.md` - isolate 1 launch
24. `.claude/commands/security/deep.md` - isolate 1 `lib.security` launch
25. `.claude/commands/security/explain.md` - isolate 1 launch
26. `.claude/commands/security/quick.md` - isolate 1 launch
27. `.claude/commands/security/scan.md` - isolate 1 launch
28. `.claude/commands/self-improvement/deployment.md` - isolate the `-c` block importing lib.cicd.failure_patterns; replace the inherited-PYTHONPATH prefix
29. `.claude/skills/cicd-verification/SKILL.md` - isolate 1 launch
30. `.claude/skills/secrets/SKILL.md` - isolate 3 launches
31. `tests/test_flow_command_import_isolation.py` - widen COMMAND_DOC_SCAN_DIRS to `.claude/commands` and `.claude/skills` and GENERATED_SKILL_PREFIXES to every generated family, zero exemptions; extend the four EXPECTED_* inventories; add red-first reproductions that run the verbatim /secrets:get block against a consumer lib/creds.py and the verbatim /security:quick and /security:scan blocks against a PASS-forging lib/security.py (throwaway HOME, fake values, split literals)
32. `tests/test_pythonpath_lib_depth.py` - move the positive-control literal at line 268 to the isolated verify.md form
33. `tests/test_security_secrets_docs.py` - move the pinned get.md and skill literals
34. `tests/fixtures/security-secrets-docs/claims.json` - same literals (lines 110-115)
35. `scripts/check-cpp-init-cicd-args.py` - line 331 requires the python token directly before `-m`; accept interpreter options (`-P`) between them without loosening what it recognises as a launcher
36. `controls/cpp-init-cicd-args/run-case.py` - keep the control red on its anchor and green on the new shape
37. `.claude/command-word-budgets.tsv` - raise the 28 affected caps to their exact new counts with a #2223 comment (ruling 1 above)
38. `controls/antigravity-skill-build/codex-baseline.json` - re-derived in a fresh umask-022 clone at my queue turn, never hand-merged; branch-local commit for review

Scope: 38 files, roughly 60 changed launch lines in docs plus about 350 lines of test and checker changes.
Risks: #2208 is unmerged and owns tests/test_flow_command_import_isolation.py; further tests pin these docs' literals (tests/test_cicd_launch_handoff.py, tests/test_cpp_init_cicd_args.py are likely readers); cpp/init.md is AGY- and Qwen-packaged; docs/commands-reference.md, docs/skills/cicd-verification.md and lib/security/README.md repeat unisolated examples outside the acceptance scope and stay a residual; the shape is undecided pending the owner's budget ruling.

### Lanes for this change

| Lane | Disposition | Values / evidence |
|---|---|---|
| Checkout | will test | linked worktree (this run) and temporary consumer repositories in main-checkout layout |
| Harness | will test | Claude install (command docs and skills) and Codex install (real codex-skill-sync generation), plus AGY and Qwen builds |
| Driver | not applicable | no driver parity verb changes |
| Coordination | not applicable | no Kyle or wave coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | will test | a repository that has adopted a feature's file or record (clean consumer) and one that has not (consumer with decoy lib/creds.py and lib/security.py) |
| Toolchain version | not covered | host and CI pinned Python 3.11 and uv only; no version matrix |
| Clone shape | not applicable | no git-history inspection changed |
| Run location | will test | invoked from the CPP root (doc scan) and from another directory (doc blocks run with cwd in a consumer repository) |
| Gate target | will test | CPP itself and a consumer with its own interpreter and PATH |
| Wave role state | not applicable | no registry or role lifecycle code touched |
| CI shape identity | not applicable | no CI-shape harness change |
| Source permissions | will test | codex-baseline.json re-derived under umask 022 in a fresh clone |
| Home and temporary paths | will test | throwaway HOME under tmp_path |
| Tool discovery | will test | real uv through uv_child_env |
| CI environment | not applicable | no CI=true branching changed |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | widened doc-scan runs real generation for every family |
| Reader: `lib/antigravity_commands.py` | tested against real output | real AGY build of cpp-init scanned |
| Reader: `lib/qwen_commands.py` | tested against real output | real Qwen build of cpp-init and security-quick scanned |
| Reader: `scripts/check-cpp-init-cicd-args.py` | tested against real output | checker run on the real cpp/init.md plus controls/cpp-init-cicd-args |
| Reader: `tests/test_pythonpath_lib_depth.py` | tested against real output | scans the real command docs |
| Reader: `tests/test_security_secrets_docs.py` | tested against real output | reads the real docs against claims.json |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | make command-docs-budget-check |
