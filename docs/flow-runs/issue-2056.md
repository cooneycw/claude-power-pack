# Flow run record - issue #2056

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=f5df9fe3c7244a9fa89f998bca072bf2 -->
## Run 1

- Run-id:            f5df9fe3c7244a9fa89f998bca072bf2
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue:             #2056
- Base SHA:          da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Necessity verdict: Partially addressed
- Approval:          granted
- Approver:          owner (cooneycw), interactive AskUserQuestion answer in this session: "Staged set (Recommended)" and "Cap 8 (Recommended)"
- Recorded at:       2026-12-13T00:14:41Z

### Section B evidence
- commits: 841b6388 (#2058 /agy:ask and /agy:code_review, Claude-side wrappers, not AGY skills); none touching lib/antigravity_skills.py or scripts/antigravity-skill-sync.py
- PRs: #2058, #2069, #2044, #2054, #2059; none packages commands as AGY skills
- dup/super: #2057 (AGY flow-wave workers owns register/wave/lifecycle), #2064, #2061, #1893, #1894, #1892, #1889: none duplicates
- siblings: #1889 worktree clean; #2052 worktree dirty in lib/host_update/links.py, scope.py, store.py (adjacent, not planned files)
- The shared updater (lib/host_update/host.py) already installs AntigravityAdapter output, which is lib/antigravity_skills.build; #1892 drift and #1886 runtime identity remain open, so the PR is Refs #2056.

### Section C - the approved plan
Owner-ruled command set (staged): package flow:check, flow:status, flow:sync, flow:cleanup, flow:eli5, flow:help, github:issue-view, github:issue-list, github:issue-create, github:issue-update, github:issue-close, project:next, security:quick. Every other command is declared unavailable on AGY with a recorded reason (flow:auto/finish need #1886 receipt identity; flow:start/merge/register/wave belong to #2057; cpp:update uses AskUserQuestion with no measured mapping; cpp:status inspects Claude hooks; other families not packaged in this stage). The measured-mapping table starts empty.

1. `lib/antigravity_commands.py` - new command-skill builder over the committed snapshot: declared inventory covering every command, Claude-only construct detector with per-command acknowledgements, AGY frontmatter with metadata.source and GENERATED marker, slash-ref rewrite, host-helper preamble
2. `lib/antigravity_skills.py` - build() returns topic plus command packages in one manifest; topic/command name collision refused
3. `lib/host_update/antigravity.py` - ownership recognition accepts the commands source prefix
4. `scripts/antigravity-skill-sync.py` - coverage label covers topics and commands
5. `tests/test_antigravity_command_skills.py` - determinism, inventory coverage, unavailable reasons, slash-ref rewrite, adapter ownership round-trip
6. `controls/antigravity-command-skill-build/run-case.py` - negative control: unmapped Claude-only construct fails, clean command passes, unreadable source unknown; with a blind anchor
7. `controls/census.md` - census row for the new control
8. `Makefile` - new test in AGY_SKILL_TESTS, new control in antigravity-skills-controls
9. `antigravity/skills/README.md` - which commands work in AGY and why the rest do not
10. `docs/scripts/antigravity-skill-sync.md` - per-script history for the command build

Scope: ~10 files, ~700-900 lines; Tier 3.
Live acceptance: cap 8 live agy calls (1 skill-list read-back plus one trivial read-only invocation per packaged family) on a disposable HOME/fixture, each counted in the PR live log.
Risks: regex detector can miss paraphrased Claude tools (mitigated by acknowledgement list and BAD control); AGY loader may reject long bodies or descriptions (only live read-back shows it); merge friction with the #2052 sibling in lib/host_update/; drift (#1892) and receipt identity (#1886) remain owed.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (the flow run's build and tests); main checkout not covered here (the snapshot build reads tracked blobs of one commit, so layout does not enter it) |
| Harness | not covered - the change adds an AGY build, which is not a listed value; Claude install and Codex install are untouched (codex-skill-sync.py unchanged); AGY is exercised by tests plus capped live read-back |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable |
| CI provider | not applicable |
| Project state | not applicable - no consumer-adopted file or record is read |
| Toolchain version | not covered - host uv/Python only |
| Clone shape | not applicable - build uses git ls-tree of one commit |
| Run location | not applicable - make target from the CPP root as today |
| Gate target | not applicable |
| Wave role state | not applicable |
| CI shape identity | not applicable |
| Source permissions | not applicable |
| Home and temporary paths | will test - private HOME (installer round-trip into a temporary HOME); ordinary HOME and symlink TMPDIR not covered |
| Tool discovery | not applicable |
| CI environment | not applicable |

### Readers
- Reader: AGY sessions reading installed command skills - live read-back feeds them the real output.
- Reader: shared updater AntigravityAdapter - adapter test feeds it the real build.
- Reader: #1892 drift (future) - not fed here.
