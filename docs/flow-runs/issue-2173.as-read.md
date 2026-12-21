<!-- flow-run n=1 id=9fa8d815825a465a9a757302331b46a8 -->
## Run 1 - issue #2173 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2173
- Read at:      2026-12-21T13:50:31Z
- updatedAt:    2026-12-21T13:04:04Z   (context only - moves on comments and labels)
- Body digest:  dd2cfb19abbf0d120df260e64064d86164fd56e31114051d3d86106eb88930d1   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5022 of 5022 (cap 16384)

### Body as read
Origin: #2085

## What broke (and desired outcome)

Running `/cpp:update` at `v16.1.0` (`f962c04f04c960a2e69ef44ad8487bc4cc35c1f2`) fails Step 5a (`scripts/cpp-host-update.py refresh`) for `codex` with exit `1` and freezes refreshes of `~/.codex/skills/flow-auto`:

```text
codex: unmanaged; refreshed; exit 1; packages=80; members=492/492
  safe packages refreshed; package conflicts preserved: flow-auto
  resolve preserved package conflicts separately
  ...
  flow-auto: unmanaged; unexpected unowned member preserved   (x5)
  flow-auto: unmanaged; unexpected directory preserved        (x1)
```

Inspecting `~/.codex/skills/flow-auto/` shows the 5 unexpected unowned members and 1 unexpected directory are Python bytecode cache files created at runtime inside the installed skill bundle:

```text
~/.codex/skills/flow-auto/lib/counter_model/__pycache__/
  __init__.cpython-312.pyc
  adapter.cpython-312.pyc
  agy.cpython-312.pyc
  claude.cpython-312.pyc
  codex.cpython-312.pyc
```

Why this happens:
1. `#2085` (`dc886e7b`) introduced `lib/counter_model/` and bundled it into `~/.codex/skills/flow-auto/lib/counter_model/`.
2. Bundled Python helpers (e.g. `scripts/counter-model-receipt.py`, whose shebang is `#!/usr/bin/env python3` without `-B`) import `lib/counter_model` at runtime without disabling bytecode writing, so Python creates `lib/counter_model/__pycache__/*.pyc` inside the managed skill directory.
3. `lib/host_update/store.py:183-194` (from `#1908` / `#1912`) treats any file or directory not in the package's ownership manifest as `State.UNMANAGED` (`unexpected unowned member preserved` / `unexpected directory preserved`) and refuses to update that package.

Outcome: Executing bundled Python scripts from an installed managed skill package does not wedge future `cpp-host-update.py refresh` runs for `flow-auto` (or any other managed skill package that bundles Python modules), while genuine user-added unowned files/directories inside a managed package remain preserved as `State.UNMANAGED`.

## Steps to reproduce

1. Have a managed Codex skill installation at `~/.codex/skills/flow-auto` refreshed by `scripts/cpp-host-update.py refresh`.
2. Run a Python helper from `~/.codex/skills/flow-auto/scripts/` that imports `lib.counter_model` (for example, `counter-model-receipt.py`) without `PYTHONDONTWRITEBYTECODE=1` / `-B`. Confirm `~/.codex/skills/flow-auto/lib/counter_model/__pycache__/*.pyc` is created.
3. Pull a newer commit that modifies `flow-auto` (or run `python3 -I -B scripts/cpp-host-update.py refresh --source-root "$CPP_DIR" --home "$HOME" --revision "$(git -C "$CPP_DIR" rev-parse --verify HEAD)" --json`).
4. Observe `codex` exits `1` and leaves `flow-auto` stale due to the `__pycache__` directory and `.pyc` files.

## Constraints

- **Preserve real user files**: Do not weaken `State.UNMANAGED` protection for arbitrary user-authored files or directories inside managed skill packages. Any bytecode exemption/cleanup must remain strictly bounded to Python bytecode cache artifacts (`__pycache__/` containing only `.pyc` files, or preventing their creation altogether).
- **Idempotency across existing hosts**: Hosts that already have `lib/counter_model/__pycache__/*.pyc` on disk should be able to recover cleanly (not only prevent future creation).
- **Negative control (ADR 0008)**: Include a regression test that fails on `f962c04f` when `__pycache__/*.pyc` is present in a managed package, AND verifies that a non-bytecode unexpected file inside `__pycache__/` or alongside `lib/counter_model/` still triggers `State.UNMANAGED` and is preserved untouched.

## Acceptance

- Running bundled Python helpers from `~/.codex/skills/flow-auto/scripts/` followed by `cpp-host-update.py refresh` updates `flow-auto` cleanly and exits `0` (for `codex`).
- A host that already has `lib/counter_model/__pycache__/*.pyc` in `~/.codex/skills/flow-auto` refreshes cleanly without manual deletion (or with explicit bounded cleanup).
- A genuine unowned file (e.g. `lib/counter_model/notes.txt` or `lib/counter_model/__pycache__/notes.txt`) still triggers `State.UNMANAGED` and is preserved untouched.

## Proposed approach (revisable)

Consider combining both layers so existing hosts recover and future runs stay clean:
- **Prevention**: Set `sys.dont_write_bytecode = True` before local imports in bundled Python entrypoints (or invoke them with `-B` / `PYTHONDONTWRITEBYTECODE=1`) so installed skill directories stay read-only at runtime.
- **Recovery / tolerance in `lib/host_update/`**: In `store.py` (or `scope.inventory`), recognize pure Python bytecode caches (`__pycache__/` directories whose immediate regular-file children are exclusively `*.pyc` matching owned `.py` modules) as non-user runtime cache artifacts rather than `State.UNMANAGED` conflicts, while keeping any other file/symlink/subdir inside `__pycache__/` as `State.UNMANAGED`.

## Environment

- CPP `v16.1.0` (`f962c04f04c960a2e69ef44ad8487bc4cc35c1f2`) on Linux (Python 3.12, `cpp-update` via Antigravity).

<!-- end of body -->
