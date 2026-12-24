# Flow run record - issue #2209

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=6af7228d45bc46ca8338c862b06eaade -->
## Run 1

- Run-id:            6af7228d45bc46ca8338c862b06eaade
- Run-start:         1666d6941dca9ebb5b375f1e0a58aaed9fd3c5f9
- Issue:             #2209
- Base SHA:          1666d6941dca9ebb5b375f1e0a58aaed9fd3c5f9
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator, revision 68 GO-WITH-CONDITIONS
- Recorded at:       2026-12-23T20:35:29Z

### Section B evidence
Filed 2026-12-23 at 11:34 UTC. PR #2216 at 6c693792 fixed the control for #2133 only. No duplicate or superseding issue found. Sibling merges ef16a8da, 876d1ec9 and a42d4fdb contain no production fix. The real shell and fake lock at 1666d694 completed a merge at 84 bytes. At 85 and 120 bytes they returned 75 before calling the lock.

### Section C - the approved plan
1. `scripts/gh-pr-merge-coordination.py` - budget the encoded socket path at 103 bytes on macOS and 107 on Linux. Try the effective temp root, /tmp and /var/tmp with a unique TemporaryDirectory each time. Check directory type, effective ownership and mode 0700 with lstat. Clean up on exit. Name the reason for no usable private directory or bind failure before a single exit marker 75. Preserve the environment, argument format and authority refusal.
2. `tests/test_gh_pr_merge_coordination.py` - start with the 120-byte failing case. Cover 84/85 and 80/81 boundaries, multibyte names, symlinks, relative paths, wrong mode, fallback order, bind failure and cleanup after success, refusal, failure and signal. Assert the lock transcript.
3. `CHANGELOG.md` - describe the fallback and diagnostics.
4. `controls/antigravity-skill-build/codex-baseline.json` - attribute both generated helpers and checksums in a fresh clone under umask 022 after #2221 and #2148.

Scope four files plus generated evidence. An unsuitable directory could expose local callbacks. Reject it before binding. A socket pair would require changing the independent callback processes. Abstract sockets lack macOS support.

### Lanes for this change

| Lane | Plan |
|---|---|
| Checkout | will test linked worktree and temporary checkout fixtures |
| Harness | will test Claude install and Codex install through source and flow-auto and flow-merge mirrors |
| Driver | not covered live |
| Coordination | will test without Kyle and with a fake Kyle lock |
| CI provider | will test none recorded with simulated CI via fixture |
| Project state | will test a repository that has adopted a feature's file or record and one that has not through admission flags |
| Toolchain version | will test the host or container's installed versions on Linux with simulated Darwin path budget |
| Clone shape | will test a full clone with all refs |
| Run location | will test invoked from the CPP root and from another directory |
| Gate target | will test CPP itself and a consumer with its own interpreter and PATH via stubs |
| Wave role state | not applicable |
| CI shape identity | will test non-root local only |
| Source permissions | will test umasks 022, 002 and 000 |
| Home and temporary paths | will test ordinary and private temp, direct, symlink, relative and long TMPDIR |
| Tool discovery | will test host PATH and fixture stubs |
| CI environment | will test CI unset and CI=true |
| Reader: shell before and finish | will test unchanged socket argument and exit marker |
| Reader: fake lock and control | will test ordered transcript and no lock on setup refusal |
| Reader: operator | will test distinct setup diagnostics |
