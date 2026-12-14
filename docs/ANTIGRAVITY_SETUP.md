# Antigravity (AGY) Setup, Verification, and Recovery

This guide documents CPP's **Option B** integration for Antigravity (`agy 1.5.30`, [ADR 0014](decisions/0014-antigravity-capability.md)): measured host paths, managed-copy packaging, ownership and explicit opt-in/adoption, host-local rule additions, `/cpp:init` / `/cpp:update` / `/cpp:status` workflows, verification with demonstrated failure inputs, failure recovery, uninstall, and honest parity limits.

## 1. Measured Option B Paths and Packaging

ADR 0014 selects **Option B: self-contained managed loose copies with no symlinks** (Option A native plugins are rejected for initial delivery). Standalone build output writes to gitignored `antigravity/skills/` via `scripts/antigravity-skill-sync.py` (ADR 0013). Host installation copies the built tree into `~/.gemini/config/` without touching AGY credentials or creating symlinks:

| Surface | Measured Host Path | Owner / Seam | Notes |
|---|---|---|---|
| Topic and command skills | `~/.gemini/config/skills/<skill>/` | `scripts/cpp-host-update.py` (`AntigravityAdapter`) | 31 packages (18 topic skills + 13 command-derived skills, 45 members). External guides bundled inside `references/`; works from any unrelated repository without checkout links. |
| Skills ledger and transactions | `~/.gemini/config/skills/.cpp-managed/` | `scripts/cpp-host-update.py` | `ownership.json`, transaction work dirs, and pre-adoption backups under `work/transaction-*/backup`. |
| Global rules | `~/.gemini/config/GEMINI.md` | `scripts/cpp-host-update.py` / `scripts/antigravity-global-rules.py` | Built from `~/.claude/CLAUDE.md` plus optional `~/.gemini/config/GEMINI.local.md`. Enforces a hard **23,800-byte** ceiling below AGY's measured 24,000-byte silent truncation limit. |
| Host-local rule additions | `~/.gemini/config/GEMINI.local.md` | User-owned (read-only input to CPP) | Optional AGY-only rules appended under `## Antigravity-only additions`. Never created or modified by CPP. |
| Global rules adoption backup | `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>` | `scripts/antigravity-global-rules.py --write --adopt` / `cpp-host-update.py --adopt antigravity:GEMINI.md` | Non-clobbering backup created before replacing an unmanaged or hand-edited `GEMINI.md`. |
| Global MCP config | `~/.gemini/config/mcp_config.json` | `scripts/mcp-drift.py --antigravity --agy-merge` (`lib/antigravity_mcp.py`) | Key-scoped merge for CPP-owned `second-opinion` (Streamable HTTP `serverUrl`) and `playwright` (`stdio`). Preserves foreign top-level keys and foreign `mcpServers` entries. |
| MCP ownership ledger and backups | `~/.gemini/config/.cpp-managed/` | `scripts/mcp-drift.py --antigravity` | `mcp-ownership.json` digests and `0600` pre-adoption backups for `--agy-adopt`. |
| Coordination advisory lock | `~/.gemini/config/.cpp-skill-install.lock` | Shared across AGY skills, rules, and MCP | Serializes cooperating CPP mutations under `LOCK_EX` (read-only checks use `LOCK_SH` / consistent snapshots). |
| Project install receipt | `<project>/.claude/cpp-install.json` | `scripts/cpp-install-receipt.py` | Schema-2 project receipt recording `antigravity` selection (`commands` prerequisite), `agy-skills`, `agy-global-rules`, optional `agy-second-opinion`/`agy-playwright`, and fixed user-scope reference IDs (no secrets or settings values). |

## 2. Ownership, Opt-In, and Explicit Adoption

- **Opt-in only:** Presence of an `agy` binary alone never enrolls a host. Select `antigravity` explicitly in `/cpp:init` (custom capability picker) or pass `--select antigravity --only-selected` to `scripts/cpp-host-update.py`.
- **Isolated selection:** `--only-selected` ensures an Antigravity-only install operates exclusively on `antigravity` and never discovers, mutates, or fails on unrelated harnesses (Claude, Codex, Qwen). Cross-harness `--adopt` targets outside `--select` are refused before mutation.
- **Preservation by default:** Foreign sibling skills under `~/.gemini/config/skills/`, foreign `mcpServers` entries in `~/.gemini/config/mcp_config.json`, and user-authored `~/.gemini/config/GEMINI.md` or companion `AGENTS.md` files are preserved untouched.
- **Explicit reviewed adoption:** Replacing an unmanaged or hand-edited artifact requires an explicit adoption flag:
  - Skill package: `python3 -B scripts/cpp-host-update.py refresh --source-root <CPP_DIR> --select antigravity --only-selected --adopt antigravity:<package>` (retains backup under `~/.gemini/config/skills/.cpp-managed/work/transaction-*/backup`).
  - Global rules: `--adopt antigravity:GEMINI.md` (or `scripts/antigravity-global-rules.py --write --selected yes --adopt`; retains `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>`).
  - Global MCP key collision: `python3 -B scripts/mcp-drift.py --antigravity --agy-merge --agy-adopt <server>` (retains `0600` backup under `~/.gemini/config/.cpp-managed/`).
- **Host-surface deferrals:** Setting `CPP_DEFER_SURFACES` (colon-separated paths such as `~/.gemini/config/skills`, `~/.gemini/config/GEMINI.md`, or `~/.gemini/config/mcp_config.json`) causes CPP to refuse writing the deferred surface and record an incomplete outcome rather than claiming success.

## 3. Install, Update, Status, and Local Additions

### First-time installation (`/cpp:init`)

1. Run `/cpp:init` in the target repository and select `antigravity` in the capability chooser. `scripts/cpp-install-receipt.py plan --capabilities '["antigravity"]'` resolves the `commands` prerequisite and required steps (`commands`, `stash-guard`, `agy-skills`, `agy-global-rules`), plus optional `agy-second-opinion` and `agy-playwright`.
2. Direct CLI equivalent (clean committed CPP checkout at `<CPP_DIR>`):

```bash
REV=$(git -C "$CPP_DIR" rev-parse --verify HEAD)

# 1. Install/refresh Option B skills and global rules (antigravity only)
python3 -B "$CPP_DIR/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_DIR" --home "$HOME" --revision "$REV" \
  --select antigravity --only-selected --json

# 2. Optional: key-scoped merge of CPP MCP servers into ~/.gemini/config/mcp_config.json
python3 -B "$CPP_DIR/scripts/mcp-drift.py" --antigravity --agy-merge --json
```

> Note: If `~/.gemini/config/mcp_config.json` already exists on the host without CPP's MCP entries, run the `--agy-merge` step (or pass `--defer-surface ~/.gemini/config/mcp_config.json` if another manager owns it) before running `cpp-host-update.py refresh`, because preflight checks an existing `mcp_config.json` for missing CPP entries.

### Host-local rule additions

Create `~/.gemini/config/GEMINI.local.md` for machine- or AGY-specific instructions. Re-run `cpp-host-update.py refresh` or `scripts/antigravity-global-rules.py --write --selected yes` to merge it beneath `## Antigravity-only additions`. Keep the combined built output at or below **23,800 bytes**; oversize inputs fail closed (`refused-oversize`, exit 3) without truncating.

### Shared update (`/cpp:update`)

`/cpp:update` delegates all adopted harnesses (Claude links/topics, Codex, Antigravity Option B skills/global rules/MCP checks, Qwen) to the single Step 5a `scripts/cpp-host-update.py refresh` entry point (#1889). There is **no separate per-CLI Antigravity update block**. Unadopted hosts remain `not-applicable` (exit 5).

### Read-only status and drift checks (`/cpp:status`)

```bash
# Project receipt verdict (historical outcomes, not live health)
python3 "$CPP_DIR/scripts/cpp-install-receipt.py" status --project-dir "$PWD" --cpp-dir "$CPP_DIR"

# Managed install drift (passes --agy-selected yes when receipt selects antigravity)
"$CPP_DIR/scripts/install-drift.sh"

# Standalone read-only Option B checks
python3 -B "$CPP_DIR/scripts/antigravity-skill-sync.py" --host-check --source-root "$CPP_DIR" --selected yes --json
python3 -B "$CPP_DIR/scripts/antigravity-global-rules.py" --check --selected yes --json
python3 -B "$CPP_DIR/scripts/mcp-drift.py" --antigravity --json
```

## 4. Verification Instructions and Demonstrated Failure Inputs

CPP reuses its registered positive/negative controls rather than a separate always-green readiness script. Every check below pairs a positive state with a demonstrated failure input:

| Surface | Verification Command | Demonstrated Failure Input (Must Fail Closed) |
|---|---|---|
| Topic & command skill build | `make antigravity-skills && make antigravity-skills-check` | Dirty source snapshot, missing topic, broken reference link, or unexpected file (`controls/antigravity-skill-build`, `controls/antigravity-command-skill-build`). |
| Installed skills fidelity & drift | `python3 -B scripts/antigravity-skill-sync.py --host-check --selected yes --json` / `scripts/install-drift.sh --agy-selected yes` | Deleted or byte-tampered managed `SKILL.md`, symlinked install root, or foreign skill collision (`controls/antigravity-skill-install-fidelity`, `controls/antigravity-install-drift`). |
| Global rules (`GEMINI.md`) | `python3 -B scripts/antigravity-global-rules.py --check --selected yes --json` | Combined payload >23,800 bytes (`refused-oversize`, exit 3), hand-edited/unmanaged `GEMINI.md` without `--adopt` (exit 3), symlink target, or invalid UTF-8 `CLAUDE.md` (`unknown`, exit 4; `controls/antigravity-global-rules`). |
| Global MCP (`mcp_config.json`) | `python3 -B scripts/mcp-drift.py --antigravity --agy-select --json` | Legacy `/sse` or legacy `url` key (`unsupported-transport`, exit 1), missing owned entry, foreign key collision without `--agy-adopt`, corrupt JSON (`unknown`, exit 4), or dead-server nonce health probe (`controls/antigravity-mcp`). |
| Capability plan & install receipt | `python3 scripts/cpp-install-receipt.py status --project-dir "$PWD" --cpp-dir "$CPP_DIR"` | Unselected `antigravity` section/step (`controls/cpp-capability-selection`), omitted/failed `agy-global-rules` (`receipt incomplete`, exit 1), missing `commands` dependency, missing required step or `user_scope` reference, or corrupt receipt (`controls/cpp-install-receipt`). |
| Counter-model AGY evidence | `python3 scripts/counter-model-receipt.py validate --dir docs/measurements/counter-model` | Missing/sentinel model, truncated reviewer field, same-model reviewer/implementer overlap, or wrong artifact binding (`controls/counter-model-agy`, see [counter-model evidence](agents/counter-model-evidence.md)). |

Static config fidelity (`current`, exit 0) never establishes live MCP server health or live AGY runtime loading. Live MCP health requires a separate nonce-backed JSON-RPC tool call (`lib/antigravity_mcp.py`, [antigravity-mcp-1891.md](measurements/antigravity-mcp-1891.md)).

## 5. Failure Recovery

- **Hand-edited or unmanaged `GEMINI.md` (exit 3 / `refused`):** Diff `~/.gemini/config/GEMINI.md` against `~/.claude/CLAUDE.md`. Move AGY-specific additions into `~/.gemini/config/GEMINI.local.md`, then either keep your file (deferring `~/.gemini/config/GEMINI.md` via `CPP_DEFER_SURFACES`) or adopt with `--adopt antigravity:GEMINI.md` (previous bytes saved to `GEMINI.md.pre-cpp-<UTC>`).
- **Oversize global rules (`refused-oversize`, exit 3):** CPP refuses without truncating. Trim `~/.claude/CLAUDE.md` or `~/.gemini/config/GEMINI.local.md` until the built payload is `<= 23,800` bytes, then re-run refresh.
- **Stale, missing, or tampered managed skill:** Run `python3 -B "$CPP_DIR/scripts/cpp-host-update.py" refresh --source-root "$CPP_DIR" --home "$HOME" --revision "$REV" --select antigravity --only-selected --json`. Hand-edited packages are preserved; adopt a specific package only after reviewing it (`--adopt antigravity:<package>`). Foreign sibling skills remain untouched.
- **Corrupt JSON or symlink target (`UNKNOWN`, exit 4):** Inspect `~/.gemini/config/mcp_config.json`, `~/.gemini/config/GEMINI.md`, or `~/.gemini/config/skills/` manually. CPP never auto-overwrites symlinked or unparseable targets.
- **Incomplete project receipt:** Fix the failing/unverified step reported by `cpp-install-receipt.py summary` or `status`, then re-run `/cpp:init` (or `cpp-install-receipt.py write` with fresh observed outcomes) to atomically replace `.claude/cpp-install.json`.
- **Managed environment deferral:** Export `CPP_DEFER_SURFACES` listing surfaces owned by an external manager (devcontainer, Nix, MDM). CPP refuses those surfaces cleanly without mutating them or falsely reporting completion.

## 6. Uninstall Behavior

Uninstall is explicit and reversible; CPP never deletes foreign skills, foreign MCP servers, or AGY credentials:

1. **Remove CPP-managed skills only:** Inspect the owned package keys in `~/.gemini/config/skills/.cpp-managed/ownership.json` and remove only those `<skill>` directories under `~/.gemini/config/skills/`, then remove `~/.gemini/config/skills/.cpp-managed/`. Leave all foreign sibling skill directories untouched.
2. **Remove or restore global rules:** If `~/.gemini/config/GEMINI.md` carries the `<!-- cpp-antigravity-global-rules: ... -->` header, remove it (or restore your prior `GEMINI.md.pre-cpp-<UTC>` backup if adopted). Keep `~/.gemini/config/GEMINI.local.md` if you want to retain your local notes.
3. **Remove CPP-owned MCP entries only:** Inspect `~/.gemini/config/.cpp-managed/mcp-ownership.json`, remove only those CPP-owned keys (`second-opinion`, `playwright`) from `mcpServers` in `~/.gemini/config/mcp_config.json` (preserving all foreign keys and servers), and remove `~/.gemini/config/.cpp-managed/`.
4. **Clean up lock and project receipt:** Remove `~/.gemini/config/.cpp-skill-install.lock` when no CPP process is running, and optionally remove `<project>/.claude/cpp-install.json` (or re-run `/cpp:init` without `antigravity`).

## 7. Honest Parity Limits and Deferred Items

- **Delivered:** Option B topic + command skill copies (31 packages, 45 members; #1888, #1889, #2056), Option B global rules (`GEMINI.md`, 23,800-byte ceiling; #1890), key-scoped global MCP (`mcp_config.json`; #1891), read-only drift detection (`install-drift.sh`; #1892), independent `antigravity` capability planning/receipt and `/cpp:{init,update,status}` integration (#1893), and AGY native transcript counter-model evidence (`lib/counter_model/agy.py`, schema-5 receipts; #1886). See the recorded bounded walkthrough in [antigravity-walkthrough-1894.md](measurements/antigravity-walkthrough-1894.md).
- **Deferred / Unexercised:**
  - **AGY orchestration slash commands** (`/agy:auto`, `/agy:exec`, `/agy:status`, `/agy:help` via `scripts/agy-run.py`, tracked in #2064) remain separate from this Option B setup baseline; on this branch `.claude/commands/agy/` ships `ask.md` and `code_review.md`.
  - **20,000-token aggregate rules budget:** Remains unmeasured per ADR 0014 and is reported explicitly as unmeasured by `scripts/antigravity-global-rules.py`.
  - **Live AGY CLI model invocation in CI:** CI exercises deterministic offline builds, sandboxed host refreshes, controls, and transcript fixtures; live paid-model AGY sessions are not run in Woodpecker CI.
  - **Container / fleet dispatch:** Kyle-side AGY container integration is tracked separately in `cooneycw/kyle` and is outside CPP's local host installer.
  - **Other harness adapters:** Shared host-update coverage remains explicitly `PARTIAL` (Pi shared updater enrollment #1900 and Gemma/OpenCode adapter remain follow-ups).
