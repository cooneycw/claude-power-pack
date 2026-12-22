<!-- flow-run n=1 id=61f6f9382aa6438ba4e09977281a3bf4 -->
## Run 1 - issue #2113 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2113
- Read at:      2026-12-21T20:01:22Z
- updatedAt:    2026-12-15T23:03:50Z   (context only - moves on comments and labels)
- Body digest:  33949fd64a3ee8ec7d8852fe92c9bc0e6a80c1237a35888db75345710b4abda7   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5197 of 5197 (cap 16384)

### Body as read
Tier: 1
Origin: #2031

## What broke (and desired outcome)

Running `/cpp:update` at `v16.0.0` (`2079b9ebd99632ddf4a48e74673fdd626c794bbc`) on a host where `scripts/flow-helpers-install.sh` has run fails Step 5a (`scripts/cpp-host-update.py refresh`) with exit `1` (`HOST_UPDATE: failure`) because `claude-links` classifies CPP's own `~/.claude/scripts/counter-model-codex-projection.json` symlink as an unproven orphan:

```text
claude-links: unmanaged; unchanged; exit 1; packages=153; members=246/246
  links: tracked source membership, bytes and executable modes verified
  resolve preserved conflicts separately
  scripts/counter-model-codex-projection.json: unmanaged; orphan ownership unproven; preserve and review
```

Why this matters — the two installers/checkers enforce mutually contradictory invariants on `~/.claude/scripts/`:
1. `scripts/flow-helpers-install.sh:166-167` (added in #2028 / PR #2031) symlinks `~/.claude/scripts/counter-model-codex-projection.json -> <CPP_DIR>/scripts/counter-model-codex-projection.json`, and `scripts/install-drift.sh:796-812` (`flow-helpers-install.sh --check`) fails with `MISSING counter-model-codex-projection.json` if that symlink is removed.
2. `lib/host_update/links.py:147-148` (`ClaudeLinks.manifest()`, from #1919) only admits `scripts/*` blobs with Git mode `100755` (and `retired()` at line 192 does the same). Because `scripts/counter-model-codex-projection.json` is tracked with mode `100644`, `manifest["scripts"]` omits it, so `inspect_links()` (`lib/host_update/links.py:300-305`) flags the valid symlink pointing into `<CPP_DIR>/scripts/counter-model-codex-projection.json` as `State.UNMANAGED` (`orphan ownership unproven; preserve and review`) and exits `1`. Additionally, on a host that runs `/cpp:init` or `/cpp:update` without `flow-helpers-install.sh`, `ClaudeLinks` never creates the symlink.

**Outcome:** `cpp-host-update.py` (`claude-links`), `flow-helpers-install.sh`, `/cpp:init`, `install-drift.sh`, and `counter-model-receipt.py` agree on the managed population of `~/.claude/scripts/` so a valid CPP installation passes both `cpp-host-update.py refresh` (`exit 0`) and `install-drift.sh` (`exit 0`), while `counter-model-receipt.py` remains able to load its pinned projection data across checkout and installed helper invocations.

## Steps to reproduce

1. At `2079b9ebd99632ddf4a48e74673fdd626c794bbc` (`v16.0.0`), run `bash scripts/flow-helpers-install.sh` so `~/.claude/scripts/counter-model-codex-projection.json` links to `<CPP_DIR>/scripts/counter-model-codex-projection.json`.
2. Run:
   ```bash
   python3 -I -B scripts/cpp-host-update.py refresh \
     --source-root "$CPP_DIR" \
     --home "$HOME" \
     --revision "$(git -C "$CPP_DIR" rev-parse --verify HEAD)" \
     --json
   ```
3. Observe `claude-links` exits `1` (`state: "unmanaged"`) on `scripts/counter-model-codex-projection.json`.
4. Conversely, unlink `~/.claude/scripts/counter-model-codex-projection.json` and run `bash scripts/flow-helpers-install.sh --check` (or `scripts/install-drift.sh`): it reports `MISSING counter-model-codex-projection.json`.

## Constraints

- **Preserve foreign/unproven orphan safety (`#1919`):** Unproven or non-CPP files and arbitrary non-executable library files under `scripts/` (e.g. `100644` `.py` helpers not intended for `~/.claude/scripts/`) must not all be blanket-linked into `~/.claude/scripts/`, and genuinely unproven symlinks in `~/.claude/scripts/` must still report `UNMANAGED` and be preserved rather than deleted.
- **Data file mode:** `scripts/counter-model-codex-projection.json` is JSON data (`100644`), not an executable script (`100755`); do not mark JSON data executable (`chmod +x`) just to satisfy an executable-mode filter.
- **Negative control (ADR 0008):** Include a regression test that fails on `2079b9eb` and proves `claude-links` still rejects an unlisted `100644` `scripts/*` symlink while passing on the agreed installed population.

## Acceptance

- On a host populated by `flow-helpers-install.sh` (or `/cpp:init` + `cpp-host-update.py refresh`), both `cpp-host-update.py refresh` (`claude-links`) and `install-drift.sh` (`flow-helpers-install.sh --check`) exit `0` with zero conflicts and zero missing helpers.
- A symlink in `~/.claude/scripts/` pointing to a non-installed `100644` file in `<CPP_DIR>/scripts/` (negative control) still reports `State.UNMANAGED` (`exit 1`) and is preserved untouched.

## Proposed approach (revisable)

Either:
- Admit an explicit allowlist of managed non-executable companion data files in `scripts/` (currently `counter-model-codex-projection.json`) in `ClaudeLinks.manifest()` / `retired()` (and `/cpp:init` / `install-drift.sh` if applicable), validating `100644` mode + Git blob SHA just like `100755` members; **or**
- Relocate/resolve `counter-model-codex-projection.json` outside `~/.claude/scripts/` (e.g. alongside `lib/counter_model/` for non-checkout bundles) and retire the `~/.claude/scripts/counter-model-codex-projection.json` link cleanly if `~/.claude/scripts/` is strictly for executables.

## Environment

- CPP `v16.0.0` (`2079b9ebd99632ddf4a48e74673fdd626c794bbc`) on Linux (`agy 1.5.31` running `cpp-update`).

<!-- end of body -->
