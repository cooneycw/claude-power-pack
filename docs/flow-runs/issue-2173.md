# Flow run record - issue #2173

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=9fa8d815825a465a9a757302331b46a8 -->
## Run 1

- Run-id:            9fa8d815825a465a9a757302331b46a8
- Run-start:         f962c04f04c960a2e69ef44ad8487bc4cc35c1f2
- Issue:             #2173
- Base SHA:          f962c04f04c960a2e69ef44ad8487bc4cc35c1f2
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave claude-finish, outbox-agy-worker-03.md rev 3, GATE: GO-WITH-CONDITIONS #2173)
- Recorded at:       2026-12-21T13:56:10Z

### Section B evidence
- Commits since 2026-12-21T13:04:04Z: none (global and touching lib/host_update/, tests/test_host_update_core.py, tests/test_host_update_adapters.py, scripts/counter-model-receipt.py).
- Merged PRs: #2171 (merged 2026-12-21T04:33:20Z, pre-filing, unrelated fix provenance); external PR #2172 (issue #2166, scripts/counter-model-receipt.py and controls/antigravity-skill-build/codex-baseline.json, merged at 13:54Z, unrelated to bytecode tolerance).
- Duplicate/superseding issues: none (inspected #2173, #2154, #2155, #2052, #2113, #2123, #2159, #2108, #2080).
- Sibling worktrees: none (checked all worktrees from `git worktree list --porcelain` for unpushed commits touching lib/host_update/, tests/test_host_update_core.py, tests/test_host_update_adapters.py, scripts/counter-model-receipt.py; all readable, 0 matches).

### Section C - the approved plan
1. `lib/host_update/store.py` - Add `_pure_bytecode_caches(files, dirs, owned_members, owned_dirs)` called in `snapshot()` (only when `record is not None`, using `previous` as the owned member set) so pure `__pycache__/` directories (parent owns at least one `.py` module in `previous`, no subdirectories, no non-regular/symlink entries, and all immediate regular children match PEP 3147/488 `^<stem>\.[A-Za-z0-9_-]+(?:\.opt-[0-9]+)?\.pyc\Z` for an owned `<stem>.py` in that parent; empty `__pycache__/` inside a parent owning `.py` modules is tolerated, while empty `__pycache__/` without owned `.py` modules stays `State.UNMANAGED`) are excluded from `State.UNMANAGED` conflict checks; keep `Scope.inventory()` and `exact = files == wanted and dirs == _directories(wanted)` raw so `record_only` stays False whenever `__pycache__` exists and refresh atomically swaps in a clean staged copy passing post-copy fidelity at `store.py:330`.
2. `tests/test_host_update_core.py` - Add core regression and negative-control tests (failing on f962c04f for pure `__pycache__/*.pyc`) covering standard and `.opt-1.pyc` caches in nested and root dirs, empty `__pycache__/` in owned-`.py` parent, zero reads of unowned `.pyc` files via `Scope.read` guard, clean refresh + atomic cleanup on newer revision (content change and revision-only bump), orphan pruning with pure `__pycache__/*.pyc`, and parametrized `State.UNMANAGED` preservation with explicit negative-fixture preconditions for `notes.txt` alongside `.py`, `notes.txt` inside `__pycache__/`, unowned-module `.pyc`, `.pyc` outside `__pycache__/`, subdirectory inside `__pycache__/`, `__pycache__` without owned `.py` (both populated and empty), symlinked `.pyc`, and symlinked `__pycache__`.
3. `tests/test_host_update_adapters.py` - Add end-to-end Codex adapter regression test invoking real `scripts/cpp-host-update.py` CLI and `CodexAdapter`, running real installed `~/.codex/skills/flow-auto/scripts/counter-model-receipt.py --help` without `-B`/`PYTHONDONTWRITEBYTECODE` to generate real `lib/counter_model/__pycache__/*.pyc`, asserting `verify` exits 0 (`State.CURRENT`), `refresh` onto a newer commit exits 0 and atomically removes `__pycache__`, and genuine unowned files (`lib/counter_model/__pycache__/notes.txt`, `lib/counter_model/notes.txt`) still exit 1 as `State.UNMANAGED` and remain preserved byte-for-byte untouched.

Scope: 3 files, ~190 lines
Risks:
- PEP 3147/488 tag regex (`[A-Za-z0-9_-]+`) assumes standard cache tags without dots (matches CPython/PyPy tags while rejecting stray files like `.pyc.bak`).
- A host with both a hand-edit matching v2 and `__pycache__/` will not take `record_only` reconciliation (fails safe as `HAND_EDITED` rather than failing post-copy fidelity).
- Pre-ledger legacy `CopyAdapter.bootstrap` (`lib/host_update/host.py:260`) stays raw-strict (outside lane; `#2085` post-dates ledger adoption).
- Residual recorded in wave residuals (pre-existing-oos): entrypoint `sys.dont_write_bytecode = True` across bundled scripts deferred as follow-up.

### Lanes for this change

Readers searched via `grep -rn "from \.store import\|from lib\.host_update\.store import\|snapshot(" lib/ scripts/ tests/ controls/` (confirmed finding `lib/host_update/driver.py`, `lib/host_update/host.py`, `lib/host_update/fixture.py`, `lib/host_update/pi_adapter.py`) and `grep -rn "cpp-host-update.py" .claude/ scripts/ lib/ tests/` (confirmed finding `.claude/commands/cpp/update.md`, `scripts/install-drift.sh`).

| Lane | Answer | Details |
|---|---|---|
| Checkout | not applicable | `lib/host_update/store.py` inspects installed skill trees under `install_root` against the built manifest, independent of main checkout vs linked worktree. |
| Harness | will test | Codex install tested end-to-end via real `CodexAdapter` and `scripts/cpp-host-update.py` in `tests/test_host_update_adapters.py`; Claude install is not run in the new tests (Claude topics bundle markdown only, covered by existing `test_real_adapters_and_claude_checker`). |
| Driver | not applicable | Change is in `lib/host_update/store.py` (host skill updater), not in `/flow:auto` or delegated driver command orchestration. |
| Coordination | not applicable | Host-update package inspection has no Kyle coordination branch. |
| CI provider | not applicable | Host-update package inspection has no CI-provider branch. |
| Project state | not applicable | Operates on CPP host skill installations, not per-repo adopted feature files. |
| Toolchain version | will test | the host or container's installed versions exercised by running real `python3` (`sys.executable`) against installed `counter-model-receipt.py` and `py_compile` in `tests/test_host_update_core.py` and `tests/test_host_update_adapters.py`; CI's pinned uv and Python is exercised in PR CI, not locally. |
| Clone shape | not applicable | `store.py` inspects installed package directories under `install_root` and does not read git refs or clone depth. |
| Run location | not applicable | `store.py` resolves all paths from `Policy.install_root` via `Scope`, independent of caller cwd. |
| Gate target | not applicable | `store.py` does not invoke target-repo CI/CD gate runners. |
| Wave role state | not applicable | `store.py` does not read or mutate wave registry state. |
| CI shape identity | will test | non-root local exercised via focused pytest and serialized `make verify`; real uid 0 pinned image is not run locally (covered by CI). |
| Source permissions | not applicable | Bytecode cache detection checks regular file type and PEP 3147/488 filename matching inside `__pycache__/`, independent of source umask. |
| Home and temporary paths | will test | private HOME and direct TMPDIR exercised via pytest `install_home` and `tmp_path` in `tests/test_host_update_core.py` and `tests/test_host_update_adapters.py`; ordinary HOME and symlink TMPDIR are not separately exercised by the new tests. |
| Tool discovery | not applicable | `store.py` uses Python stdlib descriptor/filesystem APIs directly, not PATH-discovered tools. |
| CI environment | not applicable | `store.py` bytecode cache handling has no `CI` environment branch. |
| Reader: `lib/host_update/driver.py` (`inspect`, `refresh`, `publish`) | tested against real output | `tests/test_host_update_core.py::test_pure_pycache_for_owned_python_modules_tolerated_and_cleaned_on_refresh` and `test_impure_or_unowned_pycache_triggers_unmanaged_and_preserves_tree` call real `inspect()`/`refresh()`. |
| Reader: `scripts/cpp-host-update.py` and `lib/host_update/host.py` (`run_host`, `document`) | tested against real output | `tests/test_host_update_adapters.py::test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged` invokes the real CLI and asserts real JSON report state and exit codes. |
| Reader: `.claude/commands/cpp/update.md` and `scripts/install-drift.sh` | reader unchanged | JSON schema 2 fields, `State` enum values, and exit codes (0/1/4/5) are unchanged; pure bytecode caches simply stop emitting spurious `State.UNMANAGED` conflicts. |
