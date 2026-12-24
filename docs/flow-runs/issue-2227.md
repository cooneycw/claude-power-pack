# Flow run record - issue #2227

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=efc06882675e4cf1a1a0ed4d8f1251ca -->
## Run 1

- Run-id:            efc06882675e4cf1a1a0ed4d8f1251ca
- Run-start:         b05ddbe96e2fca38570b973d4cc38247733909ac
- Issue:             #2227
- Base SHA:          75a689cbabb41275431ee9d9eb69ad9af3b48760
- Necessity verdict: Needs reframing
- Approval:          granted
- Approver:          claude-complete wave orchestrator (mailbox rev 93, GATE: GO-WITH-CONDITIONS #2227, part 1 only; assignment w03-gen16-2227-part1-path-safety)
- Recorded at:       2026-12-24T16:39:33Z

### Section B evidence
Commits since filing touching lib/claude_run.py and lib/agy_run.py: 75a689cb (#2220), c457c88e (#2211). Merged PRs: 2234, 2232, 2229, 2226, 2225, 2224, 2221. Duplicate or superseding: #2196 (open, unpushed agy port; sibling worktree commits 16e170a9, 2727d7b7, ee9e40c5, 03061508), #2211 (closed origin). Red on 75a689cb: b05ddbe9 (3 failed).

### Section C - the approved plan
Part 1 of #2227 only (Refs #2227, does not close it): path-safety fixes in lib/claude_run.py, with the #2211 bind/release enumeration unchanged except what the safe walker implies.

1. `lib/claude_run.py` - add frame, read_regular_beneath and hash_entry_beneath (dirfd walk with O_NOFOLLOW on every component and O_DIRECTORY on intermediates, fstat S_ISREG before reading, O_NONBLOCK, length-prefixed framing); route every tracked, untracked and directory entry and the root-ref and git-dir file reads through them; a symlinked or non-directory ancestor is recorded by kind and never traversed; a dir-to-file replacement is hashed as the replacement entry instead of raising
2. `lib/claude_run.MANIFEST.sha256` - recompute the claude_run.py digest
3. `tests/test_claude_run_path_safety.py` - the three red cases go green; add the dir-to-file and directory-symlink cases and the helper unit tests
4. `docs/scripts/claude-run.md` - the observation section says that ancestors are never followed, special files are never opened, and fields are framed

Scope: 4 files, about +350/-60 lines. Tier 2.
Risks: (1) the fingerprint format changes (length framing); verified that no fingerprint is persisted or compared across versions (only before/after within one run). (2) An over-strict walker could falsely refuse a legitimate tracked symlink or special file; tracked symlinks are hashed as links, special files by type and mode. (3) codex-baseline parity: the Codex mirrors of claude_run.py change, so the baseline is re-derived under the codex-baseline serialization.
### Lanes for this change

| Lane | Answer |
|---|---|
| Checkout | will test: main checkout fixtures (the dirfd walker is layout-independent; linked-worktree runs stay covered by the existing tests/test_claude_run.py cases) |
| Harness | not applicable: no command or skill document changes |
| Driver | not applicable: a runner library change |
| Coordination | not applicable |
| CI provider | not applicable |
| Project state | not applicable |
| Toolchain version | not covered beyond CI's pinned image and this host's Python 3.11 and git |
| Clone shape | not applicable: the fingerprint reads the working tree and git-dir files, not history |
| Run location | not applicable: the root is resolved before fingerprinting |
| Gate target | not applicable |
| Wave role state | not applicable |

Readers: claude_run.run (the observation comparison in the same process); docs/scripts/claude-run.md.
