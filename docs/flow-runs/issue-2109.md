# Flow run record - issue #2109

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=902ab467e5df46f4b25d4f0305f65b78 -->
## Run 1

- Run-id:            902ab467e5df46f4b25d4f0305f65b78
- Run-start:         9b0615938312450d48ef064f5b86f371d5642053
- Salvage:           9b0615938312450d48ef064f5b86f371d5642053
- Salvage-Reason:    adopted unmodified: 87b674a7 was written by an Antigravity (Gemini) session (conversation d5899fa4-fae2-471c-97f8-7206f528beb9); 9b061593 commits that session's uncommitted run-case.py PATHS edit byte-for-byte
- Issue:             #2109
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner, via the Kyle master job K1385 assignment relayed by the fleet orchestrator
- Recorded at:       2026-12-15T11:05:50Z

### Section B evidence
none - at the base, lib/antigravity_commands.py does not package flow-{auto,start,finish,merge} or codex-{ask,code_review} as AGY skills.

### Section C - the approved plan
1. `lib/antigravity_commands.py` - add flow-{auto,start,finish,merge} and codex-{ask,code_review} to the packaged AGY command set with their marker allowances
2. `antigravity/skills/README.md` - list the newly packaged commands
3. `tests/test_antigravity_command_skills.py` - the ruled set, deterministic build and README agree with the new inventory
4. `controls/antigravity-command-skill-build/run-case.py` - copy charters/ into the control's source snapshot so the packaged flow skills' CHARTER.md resolves

Scope: small. Risk: widening the control's PATHS changes what it sees; shown red before and green after, with its BAD cases still BAD. Risk: a newly packaged command carrying an unmapped Claude-only construct; the build refuses it.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree; main checkout not covered (no install path changes) |
| Harness | will test - Codex install not covered (no Codex mirror change); Claude install not covered - AGY packaging only (`make antigravity-skills-check`, strict antigravity controls) |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - packaging only |
| CI provider | not covered - local checks only until PR CI |
| Project state | not applicable - no adopted-file behaviour |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | not applicable - the control archives HEAD, no history reads |
| Run location | will test - invoked from the CPP root; from another directory not covered |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - ordinary umask; umask 000 not covered |
| Home and temporary paths | not applicable - no child env changes |
| Tool discovery | not applicable - no PATH lookups |
| CI environment | not covered - local checks only until PR CI |
