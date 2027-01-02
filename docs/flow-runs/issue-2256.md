# Flow run record - issue #2256

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=73c690cb2eb14b6ead156e8ea3cc44e3 -->
## Run 1

- Run-id:            73c690cb2eb14b6ead156e8ea3cc44e3
- Run-start:         e9d9e6a4f1e95133308bbf3fea7c2e54969f0720
- Issue:             #2256
- Base SHA:          e9d9e6a4
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          user (interactive session approval, 2027-01-01T16:51:23-05:00)
- Recorded at:       2027-01-01T21:52:00Z

### Section B evidence
Commits since filing (2026-12-31T23:05:38Z): f9faf469 (#2254 harness qualification), e9d9e6a4 (#2255 read-only /glimmer:ask and /glimmer:code_review with glimmer-run.py; scoped to Glimmer paths: e9d9e6a4 only). Merged PRs: #2263, #2264. Duplicate or superseding issues inspected: #2253, #2254, #2255, #2257, #2258, #2259, #2260, #2261, #2262, #2063 - none supersede. Sibling worktrees: claude-power-pack-issue-2255-glimmer-add-read-only-glimmer-ask-and-glimmer-code holds only pre-squash local commits already squash-merged in #2264; no other sibling worktree has unpushed commits on Glimmer paths.

### Section C - the approved plan
1. `lib/glimmer_run.py` - add status (glimmer-run-status/1, closed STATUS_REASONS, unknown vs missing model state, tunnel-down vs server-loading distinction, zero URL or body echo) and exec (glimmer-exec/1, 1800s default timeout, requested/observed permission modes defaulting to acceptEdits, empty non-git cwd support plus git worktree binding and endpoint digest for #2258, process-group cleanup, redacted stream output, validate_exec_packet separate from validate_packet), plus #2255 carry-over hardenings inside lib/glimmer_run.py
2. `scripts/glimmer-run.py` - add status [--json], exec, and validate-exec subcommands with pre-argparse timeout validation matching copilot-run.py exec
3. `.claude/commands/glimmer/status.md` - /glimmer:status command document
4. `.claude/commands/glimmer/exec.md` - /glimmer:exec command document
5. `.claude/commands/glimmer/help.md` - /glimmer:help family overview document
6. `.claude/command-word-budgets.tsv` - add word budgets for glimmer/exec.md, glimmer/help.md, and glimmer/status.md
7. `.claude/verify-coverage.json` - update glimmer-run.py description for status, exec, and validate-exec
8. `docs/scripts.md` - update glimmer-run inventory line for /glimmer:status and /glimmer:exec (#2256)
9. `docs/scripts/glimmer-run.md` - document status, exec, validate-exec, permission modes, redacted stream artifact, unsandboxed Bash network posture, and #2255 fence note
10. `controls/census.md` - update row 161 (glimmer-run.py) for status, exec, and validate-exec refusal boundaries
11. `controls/glimmer-run/control.json` - register status and exec GOOD/BAD control cases and update limits and blind anchor sha256
12. `controls/glimmer-run/run-case.py` - extend control runner for status and exec cases (empty non-git cwd, redacted stream, cross-validator rejection, process-group timeout kill)
13. `controls/glimmer-run/fake-claude.py.tmpl` - support exec argv without --tools Read,Grep,Glob, --permission-mode echo, cwd writes, and SIGTERM-ignoring grandchild for timeout tests
14. `controls/glimmer-run/anchors/blind.py` - extend constructed blind anchor so status and exec BAD cases answer exit 0 when guards are removed
15. `controls/glimmer-run/cases/good-status/case.fixture` - GOOD status --json control case
16. `controls/glimmer-run/cases/status-tunnel-down/case.fixture` - BAD status --json control case for unreachable tunnel with model.state unknown
17. `controls/glimmer-run/cases/status-server-loading/case.fixture` - BAD status --json control case for HTTP 503 not-ready with model.state unknown
18. `controls/glimmer-run/cases/status-model-missing/case.fixture` - BAD status --json control case for model-not-served with model.state missing
19. `controls/glimmer-run/cases/status-non-loopback/case.fixture` - BAD status --json control case for non-loopback endpoint with no URL echoed
20. `controls/glimmer-run/cases/good-exec-empty-dir/case.fixture` - GOOD exec control case in an empty non-git directory writing 0600 glimmer-exec/1 packet and redacted stream
21. `controls/glimmer-run/cases/exec-web-tool-used/case.fixture` - BAD exec control case refusing disallowed web tool usage
22. `controls/glimmer-run/cases/exec-permission-mode-mismatch/case.fixture` - BAD exec control case refusing requested vs observed permission-mode mismatch
23. `controls/glimmer-run/cases/exec-timeout-kills-group/case.fixture` - BAD exec control case refusing timeout and reaping the entire process group
24. `controls/glimmer-run/cases/exec-invalid-timeout/case.fixture` - BAD exec control case refusing invalid --timeout with exit 3 timeout-invalid
25. `tests/test_glimmer_run.py` - offline unit and CLI tests for status reasons, exec in git/worktree/empty-dir layouts, process-group timeout kill, cross-validator rejection, redacted stream, 5-of-6 verb inventory, and #2255 carry-overs
26. `docs/measurements/glimmer/2027-01-01-status-exec-live.md` - bounded live evidence for status and exec (<= 6 runs, <= 15 minutes, isolated scratch dir, no execution of model-written code)
27. `tests/fixtures/delegated-streams/glimmer-status-exec-live-request-log.jsonl` - scrubbed per-run metadata log for the #2256 live batch

Scope: 27 files (16 new files including 10 case.fixture files, 11 modified files; ~650 lines library/CLI, ~350 lines docs/commands, ~750 lines tests/control).
Risks: live exec runs an unsandboxed Claude Code child against model outputs (mitigated by running live exec only in an empty 0700 scratch directory outside every checkout under acceptEdits, inspecting files as text without executing model-written code, and closing the SSH forward immediately after the <= 6-run batch); public repository leak hazard (mitigated by withholding GLIMMER_BASE_URL and raw bodies everywhere and running the #2254 scrub grep suite before staging).

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test - main checkout and linked worktree (plus empty non-git directory for exec; tests build all three layouts) |
| Harness | not covered - Claude install only; glimmer remains in UNPACKAGED_FAMILIES / FAMILY_UNAVAILABLE for Codex, AGY, and Qwen |
| Driver | not applicable - no lifecycle driver surface yet (/glimmer:auto is #2257) |
| Coordination | not applicable - standalone local-endpoint runner with no Kyle coordination path |
| CI provider | not applicable - nothing in glimmer-run.py reads CI provider state |
| Project state | not applicable - no adopted project file or install receipt changed here (#2259) |
| Toolchain version | will test - the host or container's installed versions (fake claude in offline tests and Claude Code 2.1.358 live; CI's pinned uv and Python run offline tests on PR) |
| Clone shape | not applicable - status and exec do not traverse git history depth |
| Run location | will test - invoked from the CPP root and from another directory (via --cwd and --root, including an empty non-git directory) |
| Gate target | not applicable - no CI/CD runner or finish-gate target logic changed |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not covered - non-root local only |
| Source permissions | will test - ordinary umask and umask 0002 (0600 atomic packet and redacted stream outputs verified under permissive umask; umask 000 not tested) |
| Home and temporary paths | will test - private HOME and direct TMPDIR plus symlink TMPDIR (child always receives a fresh 0700 private HOME; ordinary HOME is never passed to child) |
| Tool discovery | will test - minimal runtime PATH with staged Git and Make (plus staged fake claude, empty non-git PATH without git for status/exec, and refusal when claude is absent; host PATH not required) |
| CI environment | not covered - CI unset locally until PR pipeline |
| Reader: `scripts/glimmer-run.py validate` and `validate-exec` | tested against real output - tests/test_glimmer_run.py and controls/glimmer-run/run-case.py feed real ask/code-review (glimmer-run/1) and exec (glimmer-exec/1) packets produced by glimmer-run.py to both validators and assert cross-rejection |
| Reader: `.claude/commands/glimmer/ask.md` and `code_review.md` | reader unchanged - ask, code-review, and glimmer-run/1 flags, exit codes, and refusal format remain backward-compatible; verified by existing tests in tests/test_glimmer_run.py |
| Reader: `.claude/commands/glimmer/status.md` and `exec.md` | tested against real output - tests/test_glimmer_run.py exercises the exact CLI flags, glimmer-run-status/1 JSON fields, glimmer-exec/1 packet fields, and GLIMMER_RUN: refusal lines documented in both command files |
| Reader: `#2258` `counter-model-receipt.py` Glimmer adapter (upcoming) | not covered - consumer lands in #2258; glimmer-exec/1 records endpoint.base_url_sha256, model, session_id, and git worktree source binding now so #2258 can consume real packets directly |
