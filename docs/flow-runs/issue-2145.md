# Flow run record - issue #2145

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=72596123494b49d0a22ea80e345def93 -->
## Run 1

- Run-id:            72596123494b49d0a22ea80e345def93
- Run-start:         b91bd70a3e574621d361c7542427170b34d23bdd
- Issue:             #2145
- Base SHA:          b91bd70a3e574621d361c7542427170b34d23bdd
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          user (approved Section C in this session)
- Recorded at:       2026-12-20T12:05:56Z

### Section B evidence
Since filing, b91bd70a (PR #2152) explicitly left both wave skills unavailable. eb3809ea (PR #2147) concerned review evidence. Closed prerequisites #2056, #2057 and #2109, epic #1876 and related #2072 do not supersede this issue. On this host #2146 (a0a683f5, 9742341a, d9fc9029, a4054db1) touches flow-auto and the generator for pre-review checks.

### Section C - the approved plan
1. `lib/antigravity_commands.py` - Promote both commands, add narrowly bounded construct approvals and deterministic Antigravity adaptations, implement both execution modes, and correct flow-auto cross-references.
2. `tests/test_antigravity_command_skills.py` - Update inventory, installation, package counts and upgrade expectations. Execute generated shell instructions against the real registry, mailbox and transition validator.
3. `controls/antigravity-command-skill-build/control.json` - Register a negative control for an unexpected Claude-only instruction in a promoted wave command.
4. `controls/antigravity-command-skill-build/run-case.py` - Inject that unsupported instruction into a disposable source checkout and verify rejection.
5. `controls/antigravity-command-skill-build/cases/bad-unmapped-wave/case.json` - Commit the known-bad input.
6. `antigravity/skills/README.md` - Update the packaged command inventory and explain both coordination modes.
7. `docs/ANTIGRAVITY_SETUP.md` - Update installation counts, upgrade expectations and wave availability.

Scope: Seven tracked files, approximately 1,000-1,600 changed lines. The generated skills remain ignored build output. Expected inventory is 43 packages, 25 command skills and 57 members, subject to verification.

Use watch --peek, read --peek, explicit revision-specific ack and immediate re-arm, including when multiple workers report simultaneously.

Risks: Broad approvals could permit new Claude-only instructions. Bound and test each approved occurrence. Preserve distinct worker identities, worktrees and approval authority. Reconcile concurrent #2146 if needed.

### Lanes for this change

| Lane | Planned coverage |
|---|---|
| Checkout | will test - main checkout / linked worktree. Main-style temporary repositories and linked worktrees |
| Harness | will test - AGY (Claude install / Codex install not covered live). Generated Antigravity skills, Claude source and Codex mirror compatibility |
| Driver | will test - /flow:auto. Direct flow-auto with agy registration. Delegated drivers unchanged |
| Coordination | will test - without Kyle. Local mailbox without Kyle. Live Kyle coordination outside scope |
| CI provider | will test - Woodpecker. Woodpecker through the normal lifecycle. Other providers unchanged |
| Project state | will test - a repository that has adopted a feature's file or record / one that has not. Fresh installation and existing installation upgrade |
| Toolchain version | will test - CI's pinned uv and Python / the host or container's installed versions. Installed host Python and uv, plus pinned CI environment |
| Clone shape | will test - a full clone with all refs. Full checkout and disposable committed repositories. Shallow variants outside focused coverage |
| Run location | will test - invoked from the CPP root / from another directory. CPP root and separate consumer working directories |
| Gate target | will test - CPP itself. CPP verification and generated instructions executed in consumer repositories |
| Wave role state | will test - a fresh role / a released role returning to work. Fresh registration, re-registration and released roles |
| CI shape identity | will test - non-root local. Local qualification. Root image coverage only where independently exercised |
| Source permissions | will test - ordinary umask. Ordinary permissions and existing CI shape qualification |
| Home and temporary paths | will test - private HOME / direct TMPDIR. Isolated temporary home and mailbox directories |
| Tool discovery | will test - host PATH. Host tools and existing staged-tool qualification |
| CI environment | will test - CI unset / CI=true. Local execution and CI execution |
| Reader: Antigravity skill builder | Real generated packages and construct rejection tests |
| Reader: Host updater | Real package installation, upgrade and synchronization checks |
| Reader: Registry, mailbox and lexicon | Execute generated shell blocks against the actual helpers |
| Reader: Native AGY runtime | Verify generated tool instructions against the documented contract. Live native subagent execution remains unverified unless separately exercised |

Readers traced through the command builder, Antigravity skill builder, host-update adapter and existing integration tests.
