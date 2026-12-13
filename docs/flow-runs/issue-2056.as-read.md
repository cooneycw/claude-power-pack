<!-- flow-run n=1 id=f5df9fe3c7244a9fa89f998bca072bf2 -->
## Run 1 - issue #2056 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2056
- Read at:      2026-12-13T00:10:18Z
- updatedAt:    2026-12-12T10:57:59Z   (context only - moves on comments and labels)
- Body digest:  8ac9022ae591599e1e32427b5d818a6c7fe63db32fd4817ee1228d9e4258ce96   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2770 of 2770 (cap 16384)

### Body as read
## Problem

CPP's Antigravity (AGY) packaging ships **topic skills only**. #1888 (AGY 1.2, closed) delivered the topic-only bundler and recorded that, if topic-only scope was chosen, "the follow-up item for command-derived skills" must be named. That follow-up was never filed. #1893 (AGY 3.2) notes that "actual AGY command invocation additionally depends on the selected command-skill scope/follow-up from 1.2", and this is that follow-up.

Consequence: an AGY session on a CPP host has **none** of CPP's commands (`/flow:*`, `/cpp:*`, `/github:*`, `/project:*`, `/security:*`, `/secrets:*`, `/cicd:*`, `/self-improvement:*`, ...). `antigravity/skills/` on main holds only its README, and the user-scope AGY skills directory is empty. "CPP inside AGY" today means topic knowledge, not workflows.

## Scope

1. **Decide the command set** (owner ruling): all command families, or a staged first set. Suggested first set: `/flow:*` (the lifecycle and wave tools), `/cpp:status`, `/cpp:update`, `/github:issue-*`, `/project:next`, `/security:quick`.
2. **Command-to-skill generation** in the existing Option B generator (managed copies, no symlinks, `metadata.source` provenance), from the canonical `.claude/commands/**` sources. No hand-maintained AGY copies.
3. **Harness-specific rewriting, declared, not guessed**: Claude-only constructs in command text (Claude tool names, `SendMessage`, `run_in_background`, `AskUserQuestion`, `/clear`, hooks) are either mapped to an AGY equivalent that has been MEASURED, or the command is marked unavailable on AGY with the reason. A command that silently assumes a Claude tool is a defect.
4. **Installation and refresh** through the shared updater (#1889) and drift (#1892); no per-harness update workflow.
5. **Read-back and live acceptance**: for each packaged command, a check that AGY lists it, plus at least one live AGY invocation per family against a disposable fixture (same live-call budget discipline as #2023).

## Acceptance

- [ ] Owner-ruled command set recorded.
- [ ] Generator emits command-derived skills deterministically; `make antigravity-skills-check` covers them.
- [ ] Every packaged command either runs on AGY (live evidence) or is declared unavailable with its reason; a negative control proves a command referencing an unmapped Claude-only tool fails the build.
- [ ] Installed and refreshed by `/cpp:update` (#1889) and drift-checked (#1892).
- [ ] Docs (#1894) list which commands work in AGY.

## Dependencies

#1889 (shared updater/installation adapter), #1892 (drift). Feeds #1893 (command integration) and the AGY wave-worker issue filed alongside this one. Epic: #1876.

Found while orchestrating the 2026-12-12 cicd wave: the owner asked whether AGY sessions could use `/flow:register` yet.


<!-- end of body -->
