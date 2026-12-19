<!-- flow-run n=1 id=902ab467e5df46f4b25d4f0305f65b78 -->
## Run 1 - issue #2109 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2109
- Read at:      2026-12-15T11:05:00Z
- updatedAt:    2026-12-15T09:40:14Z   (context only - moves on comments and labels)
- Body digest:  af09400cae1871a4380c685ba5d8d5fed92cc829cf6ebae4608acd44ca1cf01d   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1209 of 1209 (cap 16384)

### Body as read
### Problem
`lib/antigravity_commands.py` still lists `flow/auto`, `flow/start`, `flow/finish`, and `flow/merge` under `UNAVAILABLE` citing `#1886` (AGY counter-model receipt evidence) and `#2057` (AGY lifecycle/wave support), and lists the `codex` family under `FAMILY_UNAVAILABLE`.

Both `#1886` (PR #2085) and `#2057` (PR #2092) have now landed in `v16.0.0`, so native Antigravity sessions can run the full `/flow-auto` issue lifecycle and invoke Codex peer review directly.

### Scope (`v16.0.1`)
1. Promote `flow/auto`, `flow/start`, `flow/finish`, `flow/merge`, `codex/ask`, and `codex/code_review` into `PACKAGED` in `lib/antigravity_commands.py` (with explicit, measured cross-harness construct notes where Claude-only sections exist, matching the pattern used by `cpp/init` and `cpp/update`).
2. Update `antigravity/skills/README.md`, `tests/test_antigravity_command_skills.py`, and `controls/antigravity-command-skill-build` (and `codex-baseline.json` if needed).
3. Verify `make antigravity-skills && make antigravity-skills-check`, `controls/antigravity-command-skill-build`, `controls/antigravity-skill-build`, and `test_antigravity_docs_1894.py` all pass.

Follow-up to #2056, #1886, and #2057.

<!-- end of body -->

<!-- flow-run n=2 id=4d9b975799d04ef0ab43460b30b3a223 -->
## Run 2 - issue #2109 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2109
- Read at:      2026-12-17T22:15:14Z
- updatedAt:    2026-12-17T03:35:12Z   (context only - moves on comments and labels)
- Body digest:  af09400cae1871a4380c685ba5d8d5fed92cc829cf6ebae4608acd44ca1cf01d   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1209 of 1209 (cap 16384)

### Body as read
### Problem
`lib/antigravity_commands.py` still lists `flow/auto`, `flow/start`, `flow/finish`, and `flow/merge` under `UNAVAILABLE` citing `#1886` (AGY counter-model receipt evidence) and `#2057` (AGY lifecycle/wave support), and lists the `codex` family under `FAMILY_UNAVAILABLE`.

Both `#1886` (PR #2085) and `#2057` (PR #2092) have now landed in `v16.0.0`, so native Antigravity sessions can run the full `/flow-auto` issue lifecycle and invoke Codex peer review directly.

### Scope (`v16.0.1`)
1. Promote `flow/auto`, `flow/start`, `flow/finish`, `flow/merge`, `codex/ask`, and `codex/code_review` into `PACKAGED` in `lib/antigravity_commands.py` (with explicit, measured cross-harness construct notes where Claude-only sections exist, matching the pattern used by `cpp/init` and `cpp/update`).
2. Update `antigravity/skills/README.md`, `tests/test_antigravity_command_skills.py`, and `controls/antigravity-command-skill-build` (and `codex-baseline.json` if needed).
3. Verify `make antigravity-skills && make antigravity-skills-check`, `controls/antigravity-command-skill-build`, `controls/antigravity-skill-build`, and `test_antigravity_docs_1894.py` all pass.

Follow-up to #2056, #1886, and #2057.

<!-- end of body -->
