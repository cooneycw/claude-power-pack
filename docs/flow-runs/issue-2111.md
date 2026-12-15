# Flow run record - issue #2111

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=0ec9e40c2d14496b9b08a14bc6977058 -->
## Run 1

- Run-id:            0ec9e40c2d14496b9b08a14bc6977058
- Run-start:         2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Issue:             #2111
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          pr-steward via the Kyle master (rev 2 plan, issue comment 7731775244), relayed by the fleet orchestrator
- Recorded at:       2026-12-15T10:32:16Z

### Section B evidence
none - at the base, cpp/init.md has no agy-cli step and no Copilot capability; codex-cli/qwen-cli/gemma-cli are required and an absent CLI leaves the receipt incomplete.

### Section C - the approved plan
1. `scripts/cpp-harness-probe.py` - new: detect <codex|qwen|gemma|agy|copilot> prints HARNESS_PROBE present/absent plus install guidance (agy: named placeholder constant, never runs an installer); copilot-endpoint classifies ANTHROPIC_BASE_URL as https/loopback/other without DNS, printing only the host
2. `scripts/cpp-install-receipt.py` - closed ABSENT_ELIGIBLE list; writer probes absent claims itself under its own PATH and stores the probe line; complete()/validate() accept absent only with the probe line naming that step's harness; capability copilot; steps agy-cli, agy-status, copilot-gateway, copilot-status, qwen-status, gemma-status; presets 8 Antigravity and 9 Copilot
3. `.claude/commands/cpp/init.md` - capability option, presets 8/9, disclosure rows (probe uses the writer's PATH), receipt ID rows, agy-cli/agy-status in Antigravity Execution, new Copilot Execution section, absent recording for the codex/qwen/gemma CLI steps
4. `.claude/commands/cpp/status.md` - Copilot line
5. `.claude/command-word-budgets.tsv` - init.md cap raised only as far as the new sections need
6. `tests/test_cpp_harness_probe.py` - new: hermetic absent and fake-binary present per harness, copilot canary, endpoint classification including localhost.example.invalid and 127.0.0.1.example.invalid
7. `tests/test_cpp_install_receipt.py` - R1 claimed-absent with a fake CLI on PATH, absent on a non-eligible step, mismatched harness line; G1; R2/G2 per harness with a mutant run
8. `tests/test_cpp_capability_plan.py` - copilot capability, presets 8/9, new section guards
9. `tests/test_antigravity_capability_integration.py` - capability option set and the agy-cli block
10. `controls/cpp-install-receipt/control.json` - new good and bad absent cases
11. `docs/scripts.md` - inventory line for the new probe
12. `docs/scripts/cpp-harness-probe.md` - per-script record
13. `.claude/verify-coverage.json` - account for the new script
14. `controls/census.md` - census row for the new probe

Scope: medium. Risks: an absent claim that is self-asserted (closed by the writer-side probe); a relaxation that leaks to skipped steps while the CLI is present (closed by the R2 mutant run); a Copilot credential value reaching output (closed by the canary test); the agy install text is a placeholder and blocks merge until the owner supplies it.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree; main checkout not covered (no install path changes) |
| Harness | will test - Claude install (init.md blocks extracted and run); Codex install not covered beyond make codex-skills-check packaging |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - no Kyle reader of receipt outcomes (cleared by the steward) |
| CI provider | not covered - local checks only until PR CI |
| Project state | will test - a repository that has adopted a feature's file or record (an existing receipt re-validated) and one that has not (no receipt) |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | not applicable - no history reads |
| Run location | will test - invoked from the CPP root; from another directory not covered |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | not applicable - no mode handling |
| Home and temporary paths | will test - private HOME; direct TMPDIR only |
| Tool discovery | will test - minimal runtime PATH with staged Git and Make (hermetic PATH with only fake harness binaries); host PATH not covered by design |
| CI environment | not covered - local checks only until PR CI |
