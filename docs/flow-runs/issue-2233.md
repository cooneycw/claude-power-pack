# Flow run record - issue #2233

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=a463cad51f0a472da572cdcbb0519d00 -->
## Run 1

- Run-id:            a463cad51f0a472da572cdcbb0519d00
- Run-start:         7d91b89ba7ded85efea05ba6a59e2e710b2e1128
- Issue:             #2233
- Base SHA:          7d91b89ba7ded85efea05ba6a59e2e710b2e1128
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, outbox-worker-new-01.md rev 11, GATE: GO-WITH-CONDITIONS #2233)
- Recorded at:       2026-12-24T15:05:00Z

### Section B evidence
Commits on origin/main since 2026-12-24T14:54:11Z: none (tip 7d91b89b). Merged PRs since filing: none.
Duplicate/superseding issues: none; read #2148 (CLOSED), #1803 (CLOSED), #2208 and #2223 (OPEN, blocked by this).
Host: no launcher script exists in scripts/; #2208's unpushed commits touch flow/ docs only; this worker's #2223 branch (b82d16dc, e7e2dd7a) holds the reproduction module reused here.
Generator measurement: a stub launcher referenced from secrets/get.md was kept verbatim by make codex-skills and bundled automatically; scripts/codex-skill-sync.py needs no change.

### Section C - the approved plan
Gate conditions: interface scripts/cpp-python.sh with -m lib.<module>, -c, --system, --uv-python, --uv-env; exec; refusals exit 64. Root from its own resolved location through a bounded readlink loop (refuse on a cycle), fixed-list fallback only when that location is not a CPP root, with one content check a decoy tree cannot satisfy by accident; never reads CPP_DIR, FLOW_GATE_CPP_DIR, PYTHONPATH or cwd. uv and python3 by absolute path skipping PATH entries that are empty, relative or inside the working tree. --system refuses python3 below 3.11. The four CPP_RUNNER_TARGET_* handoffs always pass; readers listed in the PR body. allowed-tools gains the launcher pattern, old two kept, never a wildcard; owner-to-verify line tops the PR body. Doc-scan scope is the secrets family plus security/quick.md with zero exemptions. The budget table is untouched; before and after word counts go in the PR body. The launcher is not installed into ~/.claude/scripts. Codex review --required plus a native Claude second review after #2220.

1. `scripts/cpp-python.sh` - new: the launcher as specified above
2. `.claude/commands/secrets/delete.md` - 2 lines call the launcher (111 words -> 99)
3. `.claude/commands/secrets/get.md` - 1 line; allowed-tools gains the launcher pattern (ruling 2)
4. `.claude/commands/secrets/help.md` - 2-line usage block becomes 1 launcher line
5. `.claude/commands/secrets/list.md` - 2 lines
6. `.claude/commands/secrets/rotate.md` - 2 lines
7. `.claude/commands/secrets/run.md` - 2 lines
8. `.claude/commands/secrets/set.md` - 2 lines
9. `.claude/commands/secrets/ui.md` - 2 lines
10. `.claude/commands/secrets/validate.md` - 1 line; allowed-tools as in 3
11. `.claude/commands/security/quick.md` - 1 line calls the launcher (really Qwen-packaged; gate ruling 3)
12. `tests/test_cpp_python_launcher.py` - new: every launch form; exit status passthrough; each refusal; root via symlinked path, via a copy outside a checkout, and via a bundled copy; hijack cases (consumer CPP_DIR, consumer PYTHONPATH, fake uv and fake python first on PATH inside the consumer, relative PATH entry) each with a sentinel-absent and a CPP-ran assertion plus a positive control that the fake would run unguarded; handoff values reach the child; the seven scrubs; a consumer lib/security.py forging PASS through the launcher
13. `tests/test_command_launcher_doc_scan.py` - new: fails on any direct `-m lib.` or `-c` import of lib.* in the scoped docs that does not go through the launcher; scope constant set to the secrets family for #2208 and #2223 to widen; per-document launcher inventory; Codex mirror test with the real generator; AGY and Qwen tests with the real builders (ruling 3); synthetic controls proving the detector catches line continuations, $( ), env prefixes and attached flags
14. `tests/test_command_import_isolation_consumer.py` - brought from my #2223 branch, limited here to /secrets:get (red on main, green after); #2223 re-adds the security documents
15. `tests/test_security_secrets_docs.py` - Codex secrets skill member set now includes the bundled launcher
16. `tests/fixtures/security-secrets-docs/claims.json` - pinned get.md and help.md runtime lines and the allowed-tools line
17. `docs/scripts/cpp-python.md` - new script reference
18. `docs/scripts.md` - one inventory line
19. `.claude/verify-coverage.json` - account for the new script (covered by file 11)
20. `controls/antigravity-skill-build/codex-baseline.json` - re-derived at my queue turn in a fresh umask-022 clone (secrets-* rows gain members)

Scope: 20 files, about 200 lines of launcher, about 600 of tests, 16 doc lines.
Risks: --system requires python3 3.11 or newer; always passing the four handoffs changes behaviour for lines that pass none today; the PATH filter means uv must exist outside the working tree; allowed-tools matching is unmeasured; the reproduction module exists on two branches until #2223 rebases.

### Lanes for this change

| Lane | Disposition | Values / evidence |
|---|---|---|
| Checkout | will test | linked worktree (this run) and a consumer repository in main-checkout layout |
| Harness | will test | Claude install (command docs) and Codex install (real codex-skill-sync generation), plus real AGY and Qwen builds |
| Driver | not applicable | no driver parity verb changes |
| Coordination | not applicable | no Kyle or wave coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | will test | a repository that has adopted a feature's file or record (consumer carrying its own lib/ modules and launcher copy) and one that has not |
| Toolchain version | not covered | host and CI pinned uv and Python only; a python3 below 3.11 is refused, tested with a stub interpreter |
| Clone shape | not applicable | no git-history inspection |
| Run location | will test | invoked from the CPP root and from another directory (a consumer repository) |
| Gate target | will test | CPP itself and a consumer with its own interpreter and PATH |
| Wave role state | not applicable | no registry or role code touched |
| CI shape identity | not applicable | no CI-shape harness change |
| Source permissions | will test | codex-baseline.json re-derived under umask 022 in a fresh clone |
| Home and temporary paths | will test | throwaway HOME; launcher reached through a symlink |
| Tool discovery | will test | host PATH and a PATH led by fake uv and python |
| CI environment | not applicable | no CI=true branching |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | real generation of the secrets and security-quick mirrors |
| Reader: `lib/antigravity_commands.py` | tested against real output | real AGY build on a working-tree snapshot with a test-only override |
| Reader: `lib/qwen_commands.py` | tested against real output | real Qwen build of security-quick |
| Reader: `tests/test_security_secrets_docs.py` | tested against real output | reads the real docs against claims.json |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | make command-docs-budget-check |
| Reader: harness allowed-tools matcher | not covered | matching of a quoted launcher path is unmeasured; owner verifies /secrets:get and /secrets:validate run without a new prompt |
