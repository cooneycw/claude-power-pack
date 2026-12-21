# Flow run record - issue #2149

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=7baa1d76ea5c43c8b6b5e70ddf147e7f -->
## Run 1

- Run-id:            7baa1d76ea5c43c8b6b5e70ddf147e7f
- Run-start:         f962c04f04c960a2e69ef44ad8487bc4cc35c1f2
- Issue:             #2149
- Base SHA:          f962c04f
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (agy:f4f6c0cc-a366-4c2d-8897-0c2a0e4c666b, GATE: GO-WITH-CONDITIONS #2149, outbox rev 5)
- Recorded at:       2026-12-21T13:11:30Z

### Section B evidence
Since 2026-12-19T15:56:31Z:
- commits: none touching lib/cicd/verify.py, tests/test_cicd_verify.py, lib/cicd/cli.py, or lib/cicd/config.py (6 global commits landed: f962c04f, 22d1a143, df8e075c, 071a1331, 8e88d625, b91bd70a; none touch baseline persistence)
- PRs: #2171, #2169, #2168, #2164, #2162, #2152, #2147 inspected; none address baseline_file containment or symlink handling
- dup/super: none (#1479, #1497, #1476 are older closed deploy-verify issues unrelated to path containment)
- siblings: none (all 3 host worktrees inspected via git worktree list --porcelain; zero unpushed commits touching lib/cicd/verify.py, tests/test_cicd_verify.py, or lib/cicd/cli.py)

### Section C - the approved plan
1. `lib/cicd/verify.py` - Enforce canonical project_root containment, dir_fd + O_NOFOLLOW directory descent, symlink/non-regular (FIFO) rejection, and atomic O_CREAT|O_EXCL|O_NOFOLLOW temp-and-replace (0o600) in _baseline_path, save_baseline, and load_baseline, keeping all security validation outside load_baseline's fail-open JSON except block.
2. `lib/cicd/cli.py` - Add "verify" to main()'s (ValueError, OSError) handler tuple so rejected baseline_file paths emit a clean stderr diagnostic and exit 2 instead of an unhandled traceback exit 1 colliding with Verdict.ROLLBACK.
3. `tests/test_cicd_verify.py` - Add negative-fixture-precondition regression tests for escaping absolute and ../ baseline_file paths, live/dangling leaf symlinks, symlinked parent directories, FIFOs, umask 000 mode 0o600, symlinked TMPDIR project_root compatibility, CLI exit 2 refusal, and preserved normal roundtrips.

Scope: 3 files, ~230 lines.
Risks: Consumers intentionally configuring baseline_file outside project_root or via symlinks will now be refused (intended security boundary); POSIX dir_fd/O_NOFOLLOW semantics match existing CPP helpers; 0o600 mode restricts baseline file to owning user even under umask 000.
Plan challenge: No material concern found.
Conditions from GATE: GO-WITH-CONDITIONS #2149: keep all containment/symlink/non-regular validation outside load_baseline's fail-open except block; assert negative-fixture preconditions before exercising save_baseline/load_baseline/main(["verify", ...]) and assert external bytes unchanged and no leftover temp files; preserve existing roundtrip tests and verify symlinked-parent project_root (TMPDIR) compatibility.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - tests/test_cicd_verify.py runs in the #2149 linked worktree against isolated tmp_path project roots; main checkout not separately exercised (verify.py baseline I/O does not inspect .git) |
| Harness | not applicable - Python library/CLI module, not a harness command skill |
| Driver | not applicable - verify.py does not branch on driver |
| Coordination | not applicable - no Kyle coordination code paths |
| CI provider | not applicable - baseline persistence is independent of CI provider |
| Project state | will test - tests/test_cicd_verify.py tests both a repository that has adopted a feature's file or record (existing baseline, corrupt JSON, symlink/FIFO) and one that has not (missing .claude/ dir / missing baseline file) |
| Toolchain version | not covered - local run uses host Python 3.11+ uv environment; Woodpecker CI exercises pinned image on PR |
| Clone shape | not applicable - baseline persistence does not touch git refs/history |
| Run location | will test - tests/test_cicd_verify.py tests both invoked from the CPP root (passing explicit project_root=str(tmp_path) from another directory) and cwd-relative project_root=None via monkeypatch.chdir |
| Gate target | not applicable - stdlib-only file I/O, no target-project interpreter/PATH invocation |
| Wave role state | not applicable - does not touch wave registry |
| CI shape identity | not covered - local run is non-root; Woodpecker CI runs pinned container image |
| Source permissions | will test - tests/test_cicd_verify.py asserts save_baseline creates 0o600 file under os.umask(0) (ordinary umask tested by normal roundtrip) |
| Home and temporary paths | will test - tests/test_cicd_verify.py exercises both direct TMPDIR (normal tmp_path) and symlink TMPDIR (project_root reached via symlinked parent dir); ordinary HOME / private HOME not exercised because verify.py does not read HOME |
| Tool discovery | not applicable - baseline persistence invokes no external binaries |
| CI environment | not applicable - baseline persistence does not read CI |
| Reader: lib/cicd/verify.py (verify_deployment) | tested against real output - tests/test_cicd_verify.py runs real verify_deployment against real save_baseline/load_baseline outputs (valid and rejected paths) |
| Reader: lib/cicd/cli.py (cmd_verify / main) | tested against real output - tests/test_cicd_verify.py::TestVerifyCLI invokes real main(["verify", ...]) for valid and unsafe baseline_file configs |
| Reader: lib/antigravity_commands.py and .claude/commands/flow/{deploy,auto}.md (-m lib.cicd verify) | reader unchanged - searched lib/, scripts/, tests/, .claude/ with grep; valid JSON output and exit 0 unchanged, rejected unsafe config exits 2 with empty stdout which callers already fail closed on |
| Reader: lib/security/modules/secrets.py (DEPLOY_BASELINE_FILE) | reader unchanged - default relative path .claude/deploy-baseline.json is unchanged |
