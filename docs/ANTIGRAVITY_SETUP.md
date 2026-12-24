# Antigravity (AGY) Setup, Verification, and Recovery

This guide documents CPP's **Option B** integration for Antigravity ([ADR 0014](decisions/0014-antigravity-capability.md); trusted CLI versions live in `lib/agy_run.py`, see `agy-run.py status`): measured host paths, managed-copy packaging, ownership and explicit opt-in/adoption, host-local rule additions, `/cpp:init` / `/cpp:update` / `/cpp:status` workflows, verification with demonstrated failure inputs, failure recovery, uninstall, and honest parity limits.

## 1. Measured Option B Paths and Packaging

ADR 0014 selects **Option B: self-contained managed loose copies with no symlinks** (Option A native plugins are rejected for initial delivery). Standalone build output writes to gitignored `antigravity/skills/` via `scripts/antigravity-skill-sync.py` (ADR 0013). Host installation copies the built tree into `~/.gemini/config/` without touching AGY credentials or creating symlinks:

| Surface | Measured Host Path | Owner / Seam | Notes |
|---|---|---|---|
| Topic and command skills | `~/.gemini/config/skills/<skill>/` | `scripts/cpp-host-update.py` (`AntigravityAdapter`) | 43 packages (18 topic skills + 25 command-derived skills, 57 members). External guides bundled inside `references/`; packaged to work from any unrelated repository without checkout links. |
| Skills ledger and transactions | `~/.gemini/config/skills/.cpp-managed/` | `scripts/cpp-host-update.py` | `ownership.json`, transaction work dirs, and pre-adoption backups under `work/transaction-*/backup`. |
| Global rules | `~/.gemini/config/GEMINI.md` | `scripts/cpp-host-update.py` / `scripts/antigravity-global-rules.py` | Built from `~/.claude/CLAUDE.md` plus optional `~/.gemini/config/GEMINI.local.md`. Enforces a hard **23,800-byte** ceiling below AGY's documented 24,000-byte per-file limit (B2 observed 23,800 bytes loading completely and 26,000 bytes truncating silently; the exact upstream cutoff is unmeasured). |
| Host-local rule additions | `~/.gemini/config/GEMINI.local.md` | User-owned (read-only input to CPP) | Optional AGY-only rules appended under `## Antigravity-only additions`. Never created or modified by CPP. |
| Global rules adoption backup | `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>` | `scripts/antigravity-global-rules.py --write --adopt` / `cpp-host-update.py --adopt antigravity:GEMINI.md` | Non-clobbering backup created before replacing an unmanaged or hand-edited `GEMINI.md`. |
| Global MCP config | `~/.gemini/config/mcp_config.json` | `scripts/mcp-drift.py --antigravity --agy-merge` (`lib/antigravity_mcp.py`) | Key-scoped merge for CPP-owned `second-opinion` (Streamable HTTP `serverUrl`) and `playwright` (`stdio`). Preserves foreign top-level keys and foreign `mcpServers` entries. |
| MCP ownership ledger and backups | `~/.gemini/config/.cpp-managed/` | `scripts/mcp-drift.py --antigravity` | `mcp-ownership.json` digests and pre-adoption backups (`existing_mode & 0600`, e.g. `0400` preserved) under `.cpp-managed/backups/mcp_config.<timestamp>.<suffix>.json`. |
| Coordination advisory lock | `~/.gemini/config/.cpp-skill-install.lock` | Shared across AGY skills, rules, and MCP | Serializes cooperating CPP mutations under `LOCK_EX` (read-only checks use `LOCK_SH` / consistent snapshots). |
| Project install receipt | `<project>/.claude/cpp-install.json` | `scripts/cpp-install-receipt.py` | Schema-2 project receipt recording `antigravity` selection (`commands` and `scripts` prerequisites; `scripts` installs the `agy-run.py` the `/agy:*` commands call), `agy-cli`, `agy-skills`, `agy-global-rules`, optional `agy-status`/`agy-second-opinion`/`agy-playwright`, and fixed user-scope reference IDs (no secrets or settings values). |

## 2. Ownership, Opt-In, and Explicit Adoption

- **Opt-in only:** Presence of an `agy` binary alone never enrolls a host. Select `antigravity` explicitly in `/cpp:init` (custom capability picker) or pass `--select antigravity --only-selected` to `scripts/cpp-host-update.py`.
- **Isolated selection:** `--only-selected` ensures an Antigravity-only install operates exclusively on `antigravity` and never discovers, mutates, or fails on unrelated harnesses (Claude, Codex, Qwen). Cross-harness `--adopt` targets outside `--select` are refused before mutation.
- **Preservation by default:** Foreign sibling skills under `~/.gemini/config/skills/`, foreign `mcpServers` entries in `~/.gemini/config/mcp_config.json`, and user-authored `~/.gemini/config/GEMINI.md` or companion `AGENTS.md` files are preserved untouched.
- **Explicit reviewed adoption:** Replacing an unmanaged or hand-edited artifact requires an explicit adoption flag:
  - Skill package: `python3 -B scripts/cpp-host-update.py refresh --source-root <CPP_DIR> --select antigravity --only-selected --adopt antigravity:<package>` (retains backup under `~/.gemini/config/skills/.cpp-managed/work/transaction-*/backup`).
  - Global rules: `--adopt antigravity:GEMINI.md` (or `scripts/antigravity-global-rules.py --write --selected yes --adopt`; retains `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>`).
  - Global MCP key collision: `python3 -B scripts/mcp-drift.py --antigravity --agy-merge --agy-adopt <server>` (retains backup with mode `existing_mode & 0600` under `~/.gemini/config/.cpp-managed/backups/mcp_config.<timestamp>.<suffix>.json`).
- **Host-surface deferrals (`CPP_DEFER_SURFACES`):**
  - Enforced by `scripts/cpp-host-update.py` (for `~/.gemini/config/skills`, `~/.gemini/config/GEMINI.md`, and `~/.gemini/config/mcp_config.json` via `AntigravityAdapter`) and by `scripts/mcp-drift.py --antigravity` (`--agy-defer-surface` / `CPP_DEFER_SURFACES`).
  - Standalone `scripts/antigravity-global-rules.py --write` does **not** read `CPP_DEFER_SURFACES`; route global-rules updates through `scripts/cpp-host-update.py` (or `/cpp:init` / `/cpp:update`) when deferral enforcement is required.
  - Observed conditional outcomes when `CPP_DEFER_SURFACES` defers an AGY sub-surface during `scripts/cpp-host-update.py refresh --select antigravity`:
    - **Fresh install with `GEMINI.md` deferred:** exits **1**, `action=refreshed`, **57** skill members examined, and `GEMINI.md` left untouched.
    - **Existing install with `mcp_config.json` deferred:** exits **1**, `action=refused`, `expected_members=57`, and **57** skill members examined on an already-current 43-package install (or the prior installed member count before an upgrade refresh runs).
    - **Preflight-blocked deferral on skills:** exits **1**, `action=refused`, `examined_members=0`.
    - **Already-current install with `mcp_config.json` or `GEMINI.md` deferred:** `/cpp:init` can still report `receipt complete` when all required receipt observations (`commands`, `stash-guard`, `scripts`, `permission-profile`, `agy-cli`, `agy-skills`, `agy-global-rules`) verify current (an `agy-cli` recorded `absent` and confirmed by the writer's own probe completes the capability without its skills and rules); missing or failed required observations record `receipt incomplete` or `receipt says failed`.

## 3. Install, Update, Status, and Local Additions

### First-time installation (`/cpp:init`)

1. Run `/cpp:init` in the target repository and select `antigravity` in the capability chooser. `scripts/cpp-install-receipt.py plan --capabilities '["antigravity"]'` resolves the `commands` and `scripts` prerequisites and required steps (`commands`, `stash-guard`, `scripts`, `permission-profile`, `agy-cli`, `agy-skills`, `agy-global-rules`), plus optional `agy-status`, `agy-second-opinion` and `agy-playwright`.
2. Direct CLI equivalent for the Option B host surfaces alone (clean committed CPP checkout at `<CPP_DIR>`):

```bash
REV=$(git -C "$CPP_DIR" rev-parse --verify HEAD)

# 1. Install/refresh Option B skills and global rules (antigravity only)
python3 -B "$CPP_DIR/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_DIR" --home "$HOME" --revision "$REV" \
  --select antigravity --only-selected --json

# 2. Optional: key-scoped merge of CPP MCP servers into ~/.gemini/config/mcp_config.json
python3 -B "$CPP_DIR/scripts/mcp-drift.py" --antigravity --agy-merge --json
```

> **Prerequisites and scope:** The direct CLI commands above manage only `~/.gemini/config/` Option B surfaces. They do **not** replace `/cpp:init`'s prerequisite steps: linking command families (`scripts/cpp-commands-link.sh`), configuring the project stash guard (`scripts/stash-worktree-guard.sh`), or writing `<project>/.claude/cpp-install.json` (`scripts/cpp-install-receipt.py`).
>
> **Pre-existing `mcp_config.json`:** `cpp-host-update.py` preflight checks an existing `~/.gemini/config/mcp_config.json` for missing, drifted, or deferred CPP MCP entries and fails closed (exit 1, `action=refused`; `examined_members=0` when preflight blocks a fresh install, or `examined_members=57` against `expected_members=57` on an already-current 43-package install with MCP deferred, or the prior installed member count when preflight refuses an upgrade before refresh runs). If `~/.gemini/config/mcp_config.json` already exists with content but without CPP's MCP keys, and the preflight reports drift, run `scripts/mcp-drift.py --antigravity --agy-merge` first. An empty file, or one holding only JSON whitespace (space, tab, CR, LF) within the 4 MiB read limit, with no CPP-owned entries needs nothing. It means "no MCP configured" (#2112), a skills-only install proceeds over it, and merging would register servers you may not have selected.

### Host-local rule additions

Create `~/.gemini/config/GEMINI.local.md` for machine- or AGY-specific instructions. Re-run `cpp-host-update.py refresh` or `scripts/antigravity-global-rules.py --write --selected yes` to merge it beneath `## Antigravity-only additions`. Keep the combined built output at or below **23,800 bytes**; oversize inputs fail closed (`--check` reports `oversize`, `--write` reports `refused-oversize`, both exit 3) without truncating.

### Shared update (`/cpp:update`)

`/cpp:update` delegates adopted harnesses to the single Step 5a `scripts/cpp-host-update.py refresh` entry point (#1889), which refreshes adopted Antigravity Option B skills and global rules (`GEMINI.md`) and runs a read-only AGY MCP drift check (without merging MCP). There is **no separate per-CLI Antigravity update block**. Unadopted hosts remain `not-applicable` (exit 5).

### Read-only status and drift checks (`/cpp:status`)

```bash
# Project receipt verdict (historical outcomes, not live health)
python3 "$CPP_DIR/scripts/cpp-install-receipt.py" status --project-dir "$PWD" --cpp-dir "$CPP_DIR"

# Managed install drift: standalone install-drift.sh does NOT read .claude/cpp-install.json,
# so pass --agy-selected yes when AGY is selected on a host where skills may be absent.
# (/cpp:status Step 8b reads .claude/cpp-install.json and adds --agy-selected yes automatically.)
"$CPP_DIR/scripts/install-drift.sh" --agy-selected yes

# Standalone read-only Option B checks
python3 -B "$CPP_DIR/scripts/antigravity-skill-sync.py" --host-check --source-root "$CPP_DIR" --selected yes --json
python3 -B "$CPP_DIR/scripts/antigravity-global-rules.py" --check --selected yes --json
python3 -B "$CPP_DIR/scripts/mcp-drift.py" --antigravity --agy-select --json
```

## 4. Verification Instructions and Demonstrated Failure Inputs

CPP reuses its registered positive/negative controls rather than a separate always-green readiness script. Every check below pairs a positive state with the exact failure input its instrument actually detects:

| Surface | Verification Command | Demonstrated Failure Input (Detected by This Instrument) |
|---|---|---|
| Topic & command skill build | `make antigravity-skills && make antigravity-skills-check` | Dirty source snapshot, missing topic, broken reference link, or unexpected file (`controls/antigravity-skill-build`, `controls/antigravity-command-skill-build`). |
| Installed skills fidelity & drift | `python3 -B scripts/antigravity-skill-sync.py --host-check --selected yes --json` / `scripts/install-drift.sh --agy-selected yes` | Deleted or byte-tampered managed `SKILL.md`, symlinked install root, or foreign skill collision (`controls/antigravity-skill-install-fidelity`, `controls/antigravity-install-drift`). |
| Global rules (`GEMINI.md`) | `python3 -B scripts/antigravity-global-rules.py --check --selected yes --json` (`--write` for install check) | Combined payload >23,800 bytes (`--check` returns `oversize`, `--write` returns `refused-oversize`, exit 3), hand-edited/unmanaged `GEMINI.md` without `--adopt` (exit 3), symlink target, or invalid UTF-8 `GEMINI.md` (`unknown`, exit 4; `controls/antigravity-global-rules`). |
| Global MCP static config (`mcp_config.json`) | `python3 -B scripts/mcp-drift.py --antigravity --agy-select --json` | Static config defects only: legacy `/sse` or legacy `url` key (`unsupported-transport`, exit 1), missing owned entry, foreign key collision without `--agy-adopt`, or symlinked/corrupt `mcp_config.json` (`unknown`, exit 4; `controls/antigravity-mcp`). An empty `mcp_config.json`, or one holding only JSON whitespace (space, tab, CR, LF) within the 4 MiB read limit, is "no MCP configured", never corrupt (#2112). Invalid JSON (including a vertical tab or form feed on its own) and a file over the limit are still refused (exit 4); valid JSON is checked as usual. Measured with the pinned `agy` 1.5.30, in a fresh HOME with no model call (https://github.com/cooneycw/claude-power-pack/issues/2112#issuecomment-7773428880): on first use, `agy agents` creates `~/.gemini/config/mcp_config.json` as a 0-byte file, mode 0644. It leaves an existing `{}` byte-identical and an existing 0-byte file at 0 bytes. `agy --version` and `agy --help` create nothing. The empty file is therefore agy's own first-run default, not corruption. Because the stub is 0644, a CPP merge into it writes at most 0600. Does **not** detect a dead live MCP server. |
| Capability plan & install receipt | `python3 scripts/cpp-install-receipt.py status --project-dir "$PWD" --cpp-dir "$CPP_DIR"` | Unselected `antigravity` section/step (`controls/cpp-capability-selection`), omitted `agy-global-rules` (`receipt incomplete`, exit 1), failed `agy-global-rules` observation (`receipt says failed`, exit 1), missing `commands` or `scripts` dependency, missing required step or `user_scope` reference, or corrupt receipt (`controls/cpp-install-receipt`). |
| Counter-model receipt validation (offline) | `python3 scripts/counter-model-receipt.py validate --dir docs/measurements/counter-model` | Stored receipt schema/consistency defects: tampered same-model reviewer/implementer overlap or mismatched evidence model records (exit 1). Does **not** reopen host-local transcripts. |
| Counter-model AGY transcript adapter (write-time) | `python3 scripts/counter-model-receipt.py write --implementer-agy-conversation-id <id> ...` | Live/captured AGY JSONL defects: missing/sentinel model, truncated reviewer field, same-model self-review overlap, or wrong artifact binding (`controls/counter-model-agy`, see [counter-model evidence](agents/counter-model-evidence.md)). |

Static config fidelity (`current`, exit 0) never establishes live MCP server health or live AGY runtime loading. Live MCP health requires a separate nonce-backed JSON-RPC tool call (`lib/antigravity_mcp.py`, [antigravity-mcp-1891.md](measurements/antigravity-mcp-1891.md)).

## 5. Failure Recovery

- **Hand-edited or unmanaged `GEMINI.md` (exit 3 / `refused`):** Diff `~/.gemini/config/GEMINI.md` against `~/.claude/CLAUDE.md`. Move AGY-specific additions into `~/.gemini/config/GEMINI.local.md`, then either keep your file (deferring `~/.gemini/config/GEMINI.md` via `CPP_DEFER_SURFACES` when running `cpp-host-update.py`, noting that refresh will report `exit 1` refusal) or adopt with `--adopt antigravity:GEMINI.md` (previous bytes saved to `GEMINI.md.pre-cpp-<UTC>`).
- **Oversize global rules (`oversize` / `refused-oversize`, exit 3):** CPP refuses without truncating. Trim `~/.claude/CLAUDE.md` or `~/.gemini/config/GEMINI.local.md` until the built payload is `<= 23,800` bytes, then re-run refresh.
- **Stale, missing, or tampered managed skill:** Run `python3 -B "$CPP_DIR/scripts/cpp-host-update.py" refresh --source-root "$CPP_DIR" --home "$HOME" --revision "$REV" --select antigravity --only-selected --json`. Hand-edited packages are preserved; adopt a specific package only after reviewing it (`--adopt antigravity:<package>`). Foreign sibling skills remain untouched.
- **Corrupt JSON or symlink target (`UNKNOWN`, exit 4):** Inspect `~/.gemini/config/mcp_config.json`, `~/.gemini/config/GEMINI.md`, or `~/.gemini/config/skills/` manually. CPP never auto-overwrites symlinked or unparseable targets.
- **Incomplete project receipt:** Fix the failing/unverified step reported by `cpp-install-receipt.py summary` or `status`, then re-run `/cpp:init` (or `cpp-install-receipt.py write` with fresh observed outcomes) to atomically replace `.claude/cpp-install.json`.
- **Managed environment deferral:** Export `CPP_DEFER_SURFACES` listing surfaces owned by an external manager (devcontainer, Nix, MDM). `cpp-host-update.py` refuses those surfaces cleanly (`exit 1`) without mutating them or falsely reporting completion.

## 6. Uninstall Behavior

Uninstall is explicit, verified-first, and non-destructive. **Never delete `.cpp-managed/` directories before exporting pre-adoption backups out of them, and restore exported originals only after CPP cleanup finishes.**

1. **Inspect current ownership digests and local edits first:** Run read-only checks to identify any `hand-edited` or `unmanaged` artifacts before deleting anything:
   ```bash
   python3 -B "$CPP_DIR/scripts/antigravity-skill-sync.py" --host-check --source-root "$CPP_DIR" --selected yes --json
   python3 -B "$CPP_DIR/scripts/antigravity-global-rules.py" --check --selected yes --json
   python3 -B "$CPP_DIR/scripts/mcp-drift.py" --antigravity --agy-select --json
   ```
2. **Export/copy pre-adoption backups OUT of `.cpp-managed/` first (before removing anything):**
   - **Skills:** Copy out any pre-adoption skill backups you want to retain from `~/.gemini/config/skills/.cpp-managed/work/transaction-*/backup/` to a safe directory outside `.cpp-managed/`. Note any skill reported as `hand-edited` in Step 1 so it is preserved untouched in Step 3.
   - **Global rules:** If you previously ran `--adopt`, locate `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>` (it lives outside `.cpp-managed/`) and keep `~/.gemini/config/GEMINI.local.md` if you want to retain local notes.
   - **Global MCP:** Copy out any pre-adoption MCP backups (written with permissions `existing_mode & 0600`, so a `0400` source produces a `0400` backup) you want to retain from `~/.gemini/config/.cpp-managed/backups/mcp_config.<timestamp>.<suffix>.json` to a safe directory outside `.cpp-managed/`.
3. **Remove ONLY verified unchanged CPP-owned entries and `.cpp-managed/` directories:**
   - Remove only the unmodified skill directories listed in `~/.gemini/config/skills/.cpp-managed/ownership.json` under `~/.gemini/config/skills/` (leaving foreign sibling skills and any `hand-edited` skills untouched), then remove `~/.gemini/config/skills/.cpp-managed/`.
   - Remove `~/.gemini/config/GEMINI.md` only if it carries the `<!-- cpp-antigravity-global-rules: ... -->` header and passed `--check` as `current`.
   - Remove only the CPP-owned keys listed in `~/.gemini/config/.cpp-managed/mcp-ownership.json` (`second-opinion`, `playwright`) from `mcpServers` in `~/.gemini/config/mcp_config.json` (preserving all foreign keys and servers), then remove `~/.gemini/config/.cpp-managed/`.
   - Remove `~/.gemini/config/.cpp-skill-install.lock` when no CPP process is running, and optionally remove `<project>/.claude/cpp-install.json` (or re-run `/cpp:init` without `antigravity`).
4. **Restore exported originals LAST (key-scoped for MCP):** After Step 3 finishes (so Step 3 cannot delete restored files or unmanaged MCP entries), restore any exported skill backups and `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>` as needed. For MCP, perform a **key-scoped restoration** of only the previously adopted `mcpServers.<name>` entries from the exported `mcp_config.<timestamp>.<suffix>.json` backup into the live `~/.gemini/config/mcp_config.json` rather than overwriting the whole file, preserving any foreign server edits or new top-level keys added after adoption.

## 7. Honest Parity Limits and Deferred Items

- **Delivered:** Option B topic + command skill copies (43 packages, 57 members; #1888, #1889, #2056, #2061, #2078, #2109, #2145), Option B global rules (`GEMINI.md`, 23,800-byte ceiling; #1890), key-scoped global MCP (`mcp_config.json`; #1891), read-only drift detection (`install-drift.sh`; #1892), independent `antigravity` capability planning/receipt and `/cpp:{init,update,status}` integration (#1893), and AGY native transcript counter-model evidence (`lib/counter_model/agy.py`, schema-5 receipts; #1886). See the recorded offline walkthrough in [antigravity-walkthrough-1894.md](measurements/antigravity-walkthrough-1894.md).
- **Deferred / Unexercised:**
  - **Live AGY CLI runtime skill discovery/loading walkthrough:** Offline walkthrough proves self-contained Option B filesystem packaging and zero checkout links from an unrelated repository; live AGY runtime loading from an unrelated repository remains unexercised in this offline walkthrough / CI and pending bounded runtime evidence.
  - **AGY orchestration slash commands** (`/agy:auto`, `/agy:exec`, `/agy:status`, `/agy:help` via `scripts/agy-run.py`, tracked in #2064) remain separate from this Option B setup baseline; on this branch `.claude/commands/agy/` ships `ask.md` and `code_review.md`.
  - **20,000-token aggregate rules budget and exact 24,000-byte truncation boundary:** The 20,000-token aggregate budget remains unmeasured per ADR 0014 and is explicitly reported as unmeasured by `scripts/antigravity-global-rules.py`; the exact upstream truncation cutoff (between 23,800 and 26,000 bytes) is documented here and in ADR 0014 as unmeasured rather than printed by the helper.
  - **Live AGY CLI model invocation in CI:** CI exercises deterministic offline builds, sandboxed host refreshes, controls, and transcript fixtures; live paid-model AGY sessions are not run in Woodpecker CI.
  - **Container / fleet dispatch:** Kyle-side AGY container integration is tracked separately in `cooneycw/kyle` and is outside CPP's local host installer.
  - **Other harness adapters:** Shared host-update coverage remains explicitly `PARTIAL` (Pi shared updater enrollment #1900 and Gemma/OpenCode adapter remain follow-ups).
