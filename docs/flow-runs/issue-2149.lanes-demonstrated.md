# Lanes demonstrated - issue #2149

<!-- lanes-demonstrated run=7baa1d76ea5c43c8b6b5e70ddf147e7f plan=0571e949b47f4ca40ba47abbaf8781bc0bbbb3a4908c2bca16b01db8ed69a6a4 -->

| Lane | Result | What was demonstrated |
|---|---|---|
| Checkout | passed | `tests/test_cicd_verify.py` (89 passed) executed in the `#2149` linked worktree against isolated `tmp_path` project roots; main checkout not separately exercised (`verify.py` baseline I/O does not read `.git`). |
| Project state | passed | `tests/test_cicd_verify.py::TestBaselinePersistence` exercised both adopted states (existing baseline roundtrip, atomic overwrite, corrupt JSON fail-open, live/dangling leaf symlink, symlinked parent dir, FIFO refusal) and unadopted states (`test_load_missing_returns_none`, fresh save creating `.claude/`). |
| Run location | passed | `tests/test_cicd_verify.py::TestBaselinePersistence` exercised explicit external `project_root=str(tmp_path)` from the CPP worktree root (`test_roundtrip`, escape/symlink tests) and cwd-relative `project_root=None` via `monkeypatch.chdir` (`test_default_cwd_project_root_none`). |
| Source permissions | passed | `tests/test_cicd_verify.py::TestBaselinePersistence::test_save_baseline_mode_0600_under_umask_000` verified `save_baseline` creates mode `0o600` under `os.umask(0)`; ordinary umask exercised by `test_roundtrip` and `test_atomic_overwrite_leaves_no_temp_files`. |
| Home and temporary paths | passed | `tests/test_cicd_verify.py::TestBaselinePersistence::test_symlinked_project_root_tmpdir_compatibility` exercised symlinked-parent `project_root` (symlink `TMPDIR`) roundtrip plus in-checkout symlink refusal; direct `TMPDIR` exercised by all other `tmp_path` tests (`HOME` is not read by `verify.py`). |

## Changed-output readers

| Reader | Disposition / Coverage |
|---|---|
| `lib/cicd/verify.py` (`verify_deployment`) | Tested against real output - `tests/test_cicd_verify.py::TestBaselinePersistence::test_rejects_leaf_symlink_to_external_file` and `TestVerifyDeploymentIntegration` invoke real `verify_deployment` against real `save_baseline`/`load_baseline`. |
| `lib/cicd/cli.py` (`cmd_verify` / `main`) | Tested against real output - `tests/test_cicd_verify.py::TestVerifyCLI` (`test_baseline_capture_and_verify`, `test_verify_cli_rejects_escaping_baseline_file`, `test_verify_cli_rejects_symlink_baseline_file`) invokes real `main(["verify", ...])` and verifies exit 0 on valid baselines and exit 2 + `cicd:` stderr on rejected baselines. |
| `lib/antigravity_commands.py` & `.claude/commands/flow/{deploy,auto}.md` (`-m lib.cicd verify`) | Reader unchanged - valid JSON output and exit 0 preserved; rejected unsafe config exits 2 with empty stdout which existing `BASELINE_OK`/`VERIFY_EXIT` checks already treat as failure. |
| `lib/security/modules/secrets.py` (`DEPLOY_BASELINE_FILE`) | Reader unchanged - default relative path `.claude/deploy-baseline.json` is unchanged. |
