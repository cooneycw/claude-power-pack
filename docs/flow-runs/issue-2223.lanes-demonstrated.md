<!-- lanes-demonstrated run=1ed3669df8f447c5bead6d3221ddfb85 plan=7cbacaa3772a787a5aab2976b58112f1a42f6783ca7cff619e66fae1eee74b54 -->

## Revision agreed after approval

The approved plan (run 1) isolated each launch inline and raised 28 word caps. The owner then ruled that command word budgets are not raised. The agreed revision, on the orchestrator's gate (wave mailbox rev 27, under the gen3 assignment) and ratified again when this record was written:

- every launch goes through one audited launcher, `scripts/cpp-python.sh` (#2233), in place of the inline form; `.claude/command-word-budgets.tsv` is not touched (plan line 37 is withdrawn)
- the ten secrets and security documents of plan lines 15 to 23 and 26 were converted by #2233; the scan they were to extend moved from `tests/test_flow_command_import_isolation.py` to `tests/test_command_launcher_doc_scan.py` (plan line 31)
- five blind spots from #2208's last review pass are fixed here: an unquoted escaped checkout path credited as the launcher; the launcher named with nothing to launch counted as a launch, and a preceding assignment read as its options; an escaped backtick pairing code spans; no positive control for the deploy decoy; the allowed-tools check matching by substring
- thirteen launches written as inline code in prose, found by the prose rule #2208 added, are converted with the 38 fenced ones
- `scripts/cpp-memory` was fixed here on the orchestrator's ruling and then taken out again: the wrapper starts `lib.cpp_memory` from the caller's working directory (reproduced), and each review pass found another route into it (a discovered or activated consumer environment, the consumer's uv configuration). It is a different component with its own design question, now #2246; this change leaves the wrapper byte-identical to main. `self-improvement/memory.md` points at the wrapper instead of spelling its uv line, so the scan is clean
- the last review pass also found a third class, outside this change and true of main: inline `python3 -c` in command documents imports the standard library from the working directory, so a consumer `json.py` runs (reproduced; 22 lines in 7 documents). It is #2247
- a census of `scripts/` for the same shape produced #2245 (the CI status reader, the PR watcher and the merge helper import `lib.cicd.flow` from the caller's working directory); not changed here

The plan record itself is unchanged: its helper appends one approved section per session, and this session already owns run 1.

## Lanes

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | linked worktree (this run) and temporary consumer repositories in main-checkout layout (`tests/test_command_import_isolation_consumer.py`) |
| Harness | passed | Claude install: the documents' own blocks run through the launcher. Codex install: real generation of every mirrored family, scanned (`test_codex_mirrors_keep_the_launcher_line_and_bundle_the_launcher`). AGY and Qwen: real builds (`tests/test_command_launcher_doc_scan.py`) |
| Driver | not applicable | no driver parity verb changed |
| Coordination | not applicable | no coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | passed | a repository that has adopted a feature's file or record (the clean consumer) and one that has not (the consumer with decoy `lib/creds.py` and `lib/security.py`) |
| Toolchain version | not covered | host and CI pinned Python 3.11 and uv only; no version matrix |
| Clone shape | not applicable | no history inspection |
| Run location | passed | invoked from the CPP root (the scan, inventory and checker) and from another directory (document blocks run with their working directory in a consumer repository) |
| Gate target | passed | CPP itself (the finish gate on pretest50) and a consumer with its own interpreter and PATH (`tests/test_flow_command_import_isolation.py` deploy runner, with the positive control added here) |
| Wave role state | not applicable | no registry or role code touched |
| CI shape identity | not applicable | no CI-shape harness change; the PR pipeline demonstrates it, recorded in the PR body |
| Source permissions | passed | `codex-baseline.json` re-derived by `attribute-input-delta.py` in a fresh clone under umask 022; `tests/test_antigravity_codex_parity.py` compares hashes and modes on pretest50 |
| Home and temporary paths | passed | throwaway HOME under `tmp_path` in every runtime test |
| Tool discovery | passed | real uv through `uv_child_env`, and a stand-in uv beside the project (never inside the working tree, which the launcher refuses) |
| CI environment | not applicable | no `CI=true` branching |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | the scan runs real generation for every family |
| Reader: `lib/antigravity_commands.py` | tested against real output | real AGY build scanned; no anchor quoted a converted line, so the adapter is unchanged |
| Reader: `lib/qwen_commands.py` | tested against real output | real Qwen builds of cpp-init (all five launches, scanned) and security-quick (scanned and its block run); the adapter is unchanged |
| Reader: `scripts/check-cpp-init-cicd-args.py` | tested against real output | run on the real `cpp/init.md`; `controls/cpp-init-cicd-args` `--strict` PASS |
| Reader: `tests/test_pythonpath_lib_depth.py` | tested against real output | scans the real command documents |
| Reader: `tests/test_security_secrets_docs.py` | tested against real output | reads the real documents against `claims.json` |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | `make command-docs-budget-check` |
| Reader: `tests/test_cicd_launch_handoff.py`, `tests/test_cicd_verify_invocation.py`, `tests/test_cpp_init_preflight.py`, `tests/test_cpp_init_host_ci.py`, `tests/test_cpp_init_verdicts.py`, `tests/test_project_init_makefile.py` (readers of the changed launch lines; added after the plan) | tested against real output | each reads or runs the real documents |
| Reader: `scripts/check-host-surface.py` and `scripts/host-surface-observe.py` (the launcher became reachable from `/cpp:init`; added after the plan) | tested against real output | `make host-surface-check`; the observer classifies the launcher as escaping its sandbox, so it is never run there |
| Reader: `tests/test_command_launcher_doc_scan.py`, `tests/test_command_import_isolation_consumer.py`, `tests/test_cpp_init_cicd_args.py`, `tests/test_driver_parity.py`, `tests/test_antigravity_codex_parity.py` (readers of the changed command text, checker verdicts and generated hashes; added after the plan) | tested against real output | each reads the real documents, the real checker or the real generated output |
| Reader: `controls/cpp-init-cicd-args/run-case.py`, `tests/test_cpp_python_launcher.py` (checker verdicts, checkout selection; added after the plan) | tested against real output | each runs the real checker or launcher |
| Reader: harness allowed-tools matcher | not covered | seventeen commands gained the launcher entry; how the harness matches it is unmeasured. The owner verifies them (named in the PR body) |
