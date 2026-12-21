<!-- lanes-demonstrated run=9fa8d815825a465a9a757302331b46a8 plan=7c89ea2e494fee6f6e80b68fc7228e5e6d7dff59a667edbdf0c0e1c64d84af31 -->

| Lane | Result | Evidence |
|---|---|---|
| Harness | passed | `tests/test_host_update_adapters.py::test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged` (Codex install exercised end-to-end via real `CodexAdapter` and `scripts/cpp-host-update.py`; Claude install covered by existing `test_real_adapters_and_claude_checker`) |
| Toolchain version | passed | `tests/test_host_update_core.py::test_pure_pycache_for_owned_python_modules_tolerated_and_cleaned_on_refresh` and `tests/test_host_update_adapters.py::test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged` (the host or container's installed versions via `sys.executable` running `counter-model-receipt.py` and `py_compile`; CI's pinned uv and Python runs in PR CI) |
| CI shape identity | passed | `CI_SHAPE: GOOD: tier=local` on `447c391e` (`depth-1` and `depth-1-tree-0` clone lanes), focused pytest (`71 passed` under `umask 0022`), and solo `flow-finish-gate.sh` `make verify` (non-root local; real uid 0 pinned image runs in PR CI) |
| Home and temporary paths | passed | `tests/test_host_update_core.py::test_impure_or_unowned_pycache_triggers_unmanaged_and_preserves_tree` and `tests/test_host_update_adapters.py::test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged` (private HOME via `install_home` and direct TMPDIR via `tmp_path`; ordinary HOME and symlink TMPDIR not separately exercised) |
