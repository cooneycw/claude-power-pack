# Lanes demonstrated - issue #1893

<!-- lanes-demonstrated run=8b51071e6fb8456e859e89221aaffc71 plan=49d28464853f60406e61a41a32a1d40f148c3c39d9af9bd1a8eb6bfdc219425f -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Implemented and tested in linked worktree; `tests/test_antigravity_capability_integration.py` builds clean committed git clones exercising main-checkout snapshot behavior. |
| Harness | passed | Claude `/cpp:{init,update,status,help}` tested via real block extraction against sandbox `$HOME`; Codex/AGY/Qwen skill parity verified via `make codex-skills-check`, `make antigravity-skills-check`, `make qwen-skills-check`, and `tests/test_antigravity_codex_parity.py`. Live AGY/Codex CLI runs not executed in CI. |
| Project state | passed | Both adopted (`.claude/cpp-install.json` selecting `antigravity` and adopted `~/.gemini/config`) and unadopted (commands-only receipt / absent `~/.gemini/config`) tested in `tests/test_antigravity_capability_integration.py` and `controls/cpp-install-receipt`. |
| Clone shape | passed | Full clone verified locally with `PYTHONOPTIMIZE=1 python3 scripts/check-negative-controls.py --strict --verify-provenance`. |
| Run location | passed | CPP root `make` gates plus external `tmp_path` project directories invoking `$CPP_DIR/scripts/cpp-install-receipt.py`, `init.md`, and `status.md` blocks. |
| Gate target | passed | CPP repo gates (`ruff`, `mypy`, `shellcheck`, `host-surface-check`, `command-docs-budget-check`, `cpp-host-writes-check`, `cpp-init-promises-check`) and isolated consumer `tmp_path` projects with dedicated `HOME`/`TMPDIR`. |
| Source permissions | passed | All builds, skill checks, baseline re-attribution, and pytest runs executed under `umask 022` with `chmod -R go-w .claude/ docs/ scripts/ lib/`. |
| Home and temporary paths | passed | Every test and control redirects `HOME` and `TMPDIR` into per-test disposable directories; operator `$HOME` untouched. |
| Tool discovery | passed | Real subprocess tests guarded with `shutil.which` and explicit `sys.executable` / `CPP_DIR` bindings. |
| CI environment | passed | Local test suite plus `PYTHONOPTIMIZE=1` strict negative controls executed with explicit non-`assert` preconditions. |
