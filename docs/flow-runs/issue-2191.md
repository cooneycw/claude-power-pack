# Flow run record - issue #2191

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=39343b0a7ab343ac8d631733de02dc62 -->
## Run 1

- Run-id:            39343b0a7ab343ac8d631733de02dc62
- Run-start:         545c074c83adfdd417b835bc8f5c5b2eebaba5f8
- Issue:             #2191
- Base SHA:          545c074c83adfdd417b835bc8f5c5b2eebaba5f8
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator, mailbox rev 37 (GO-WITH-CONDITIONS)
- Recorded at:       2026-12-23T11:33:33Z

### Section B evidence
On 545c074c under umask 0002, 10 finish-gate tests and 15 gate-tmp tests failed. No fix in 06bc70a9 #2193, c76d91ec #2177, f507fa78 #2201, bd2acab2 #2203 or 545c074c #2207. No duplicate or superseding issue among #1972 #1957 #1917 #2039 #1958 #1924 #1725 #1889 #864.

### Section C - the approved plan
1. `tests/test_flow_finish_gate.py` - Create six named gate parents with mode 0700 and exercise affected paths in a subprocess under umask 0002.
2. `tests/test_gate_tmp.py` - Create the default parent with mode 0700, retain deliberate 0775 refusal and cover the gate in a subprocess under umask 0002.
3. `.claude/lanes.md` - Add umask 0002 to Source permissions.

Scope: three files, approximately 45 lines. Risk: changing the pytest worker umask would leak between tests. Set it only in subprocesses. Keep CI configuration unchanged. Show red before fixing, green under 0002 and 0022, and run the full suite once through the rev-5 slot at the final gate.

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test linked worktree and main checkout fixtures |
| Harness | not applicable |
| Driver | not applicable |
| Coordination | will test without Kyle and with Kyle stubs |
| CI provider | will test Woodpecker pytest coverage locally, hosted run not covered here |
| Project state | not applicable |
| Toolchain version | will test the host or container's installed versions |
| Clone shape | will test a full clone with all refs |
| Run location | will test invoked from the CPP root |
| Gate target | will test CPP itself and a consumer with its own interpreter and PATH |
| Wave role state | not applicable |
| CI shape identity | will test non-root local, real uid 0 pinned image not covered |
| Source permissions | will test ordinary umask 0022, umask 000 and umask 0002 |
| Home and temporary paths | will test ordinary HOME and direct TMPDIR |
| Tool discovery | will test host PATH |
| CI environment | will test CI unset and CI=true |
| Reader: gate-tmp.sh | will test private parent admission and non-sticky 0775 refusal |
| Reader: lane-file.py | will test updated Source permissions row |
