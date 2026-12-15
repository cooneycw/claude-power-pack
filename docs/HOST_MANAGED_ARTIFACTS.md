# Host-Managed Artifacts

This document inventories deploy-critical artifacts that live outside the repo checkout,
classifies them by lifecycle, and describes how drift is detected and reconciled.

## Install path: checkout + tiered symlinks

CPP's own marketplace lane is retired by issue #662 and ADR
[0005](decisions/0005-retire-plugin-marketplace-distribution.md). The repository
checkout is the source of truth; issue #663 restores the tiered `/cpp:init` +
`/cpp:update` symlink command surface as canonical. Existing CPP plugin caches
are migration artifacts, not a supported install lane, and should be removed
with `/plugin uninstall <family>@cpp`.

The artifacts below are the host-managed pieces owned by `/cpp:init` and
`/cpp:update`: command and helper symlinks (as restored by #663), user-level hook
registration, MCP client registration, AWS Secrets Manager access, Woodpecker
bootstrap, and workstation tuning.

## Classification

| Category | Description |
|----------|-------------|
| **Provisioning-only** | Run once during initial setup. Changes require manual re-run. |
| **Reconcilable** | Can (and should) be re-applied on every deploy to stay in sync. |
| **Repo-controlled** | Fully managed by repo code - Docker images, Makefile targets, CI steps. |

## Artifact Inventory

### 1. Systemd Service Units

| Artifact | Template Source | Installed Location | Category |
|----------|---------------|--------------------|----------|
| `mcp-second-opinion.service` | Retired in #469 - no repo template | `~/.config/systemd/user/` or `/etc/systemd/system/` (only on hosts that ran a pre-#469 install) | Orphan - torn down, not reconciled |
| `mcp-playwright.service` | Retired in #423 - no repo template | `~/.config/systemd/user/` or `/etc/systemd/system/` (only on hosts that ran a pre-#423 install) | Orphan - torn down, not reconciled |

**CPP ships no first-party MCP systemd units.** Neither unit above maps to a repo
template any more: `mcp-second-opinion` moved to its own external repo (#469, which also
retired CPP's entire Docker MCP runtime) and the `mcp-playwright-persistent` fork was
retired for the upstream `@playwright/mcp` npx server (#423). A leftover unit for either
on a host is now an **orphan**: `scripts/drift-detect.sh` reports it as a systemd orphan,
and `/cpp:update` (via `.claude/deprecated-mcps.yaml` + `scripts/mcp-drift.py`) tears down
the retired container, `mcp-<name>:*` image, and any MCP registration. A **running**
container that merely shares a deprecated name but belongs to an external compose project
(or runs a non-CPP image) is auto-protected by provenance and never torn down (issue #520) -
so the live external `second-opinion` / `aws-secrets-agent` server survives an update.
Neither unit is ever reconciled back from a template.

**Detection:** `scripts/drift-detect.sh` inventories installed `mcp-*` systemd units that
no longer have a repo template - such as the retired `mcp-second-opinion.service` (#469),
`mcp-playwright.service` (#423), or legacy `mcp-coordination.service` - and reports them as
orphaned for opt-in teardown. Use `scripts/drift-detect.sh --fix` to print the cleanup
commands.

### 2. System Tuning (sysctl)

| Artifact | Source Script | Installed Location | Category |
|----------|-------------|--------------------|----------|
| Kernel parameters | `scripts/bash-prep.sh` | `/etc/sysctl.d/99-claude-code.conf` | Provisioning-only |
| Swap file | `scripts/bash-prep.sh` | `/swapfile` + `/etc/fstab` entry | Provisioning-only |

**Risk:** Low. These are workstation tuning parameters (swappiness, inotify limits) that
rarely change and are not deploy-critical. `bash-prep.sh` is idempotent and safe to re-run.

**Detection:** `scripts/drift-detect.sh` compares live sysctl values against expected targets.

**Reconciliation:** `scripts/bash-prep.sh --apply`

### 3. Woodpecker Secrets and Agent Hosts

| Artifact | Source Script | Installed Location | Category |
|----------|-------------|--------------------|----------|
| `docker.env` | `woodpecker/bootstrap-secrets.py` | `woodpecker/docker.env` | Provisioning-only |
| CI agent host | `woodpecker/bootstrap-agent-host.sh` | `~/woodpecker/` on the agent box | Provisioning-only |

**Risk:** Low. Credentials are fetched from AWS Secrets Manager during initial Woodpecker
setup. The file is gitignored. Credential rotation requires re-running the bootstrap.

**Reconciliation:** `python3 woodpecker/bootstrap-secrets.py`

**`bootstrap-agent-host.sh`** provisions a dedicated agent box: docker and the
guest agent, a `umask 077` agent.env holding only the agent secret, the pinned
`woodpeckerci/woodpecker-agent` compose file, a gRPC reachability probe, and a
weekly image prune. It reads every value from the environment and stores no
project secrets - the deploy SSH key stays a Woodpecker *server* secret
materialised inside the ephemeral deploy container. Run it ON the target box, or
over SSH with the secret travelling on stdin (never on argv, never in output);
its own header carries both invocations.

**Why it is listed here at all (issue #1029, specimen 6).** Until #1029 this
script existed ONLY as an untracked file in one shared fleet checkout - `??` in
`git status`, which means untracked AND un-ignored, so its absence from the
index was never a decision: `.gitignore` deliberately covers the three
generated/secret files in that directory and not this one. Nothing in the
repository referenced it, so `git grep bootstrap-agent-host` returned nothing and
NO CHECK WOULD HAVE GONE RED IF IT VANISHED - in a checkout that concurrent
sessions reset. It is committed, and this paragraph is the reference that makes
its loss visible. The lab addresses in its usage examples were replaced with
placeholders on the way in; this repository is public and the script reads every
real value from the environment.

### 4. User-Level Hook Registration + Scripts

| Artifact | Template Source | Installed Location | Category |
|----------|---------------|--------------------|----------|
| `~/.claude/scripts/*.sh` | `scripts/*.sh` (symlinks) | `~/.claude/scripts/` | Reconcilable |
| PermissionRequest census hook | `scripts/hook-permission-census.sh` | `~/.claude/settings.json` (`hooks.PermissionRequest`) | Reconcilable |

**What:** Tier 2 install symlinks every `scripts/*.sh` (including
`hook-permission-census.sh`) into `~/.claude/scripts/`, and `/cpp:init` /
`/cpp:update` Step 7.7 register the observe-only permission-prompt census hook in
the user-level `~/.claude/settings.json` (issue #482). The hook fires on every
permission dialog across every project and appends a risk-rated `permission-prompt`
record to that project's `.claude/friction.jsonl` for `/self-improvement:retro`.

**Risk:** Low. The hook is observe-only (never emits a permission decision) and
fail-open (never exits non-zero, swallows an unwritable buffer), so a stale or
missing registration degrades capture but never blocks a session or a permission
prompt. Existing symlinks follow the git pull automatically; scripts that are NEW
since the install are linked by `/cpp:update` Step 5b (issue #581 - the flow
allowlist rules match the stable `~/.claude/scripts/` path, so a missing link
degrades the zero-prompt lane).

**Detection:** `/cpp:update` Step 7.7 reports whether the hook is registered;
`/cpp:status` counts installed `~/.claude/scripts/` entries.

**Reconciliation:** Re-run `/cpp:update` (re-links scripts, re-offers the
user-confirmed hook registration). The registration merge is idempotent - it adds
the hook only if that exact command is not already present, preserving all other
`settings.json` keys and entries.

### 5. Retired CPP Plugin Cache

| Artifact | Template Source | Installed Location | Category |
|----------|---------------|--------------------|----------|
| Marketplace clone | Retired in #662 | `~/.claude/plugins/marketplaces/cpp` | Migration artifact |
| Per-family command snapshot | Retired in #662 | `~/.claude/plugins/cache/cpp/<family>/<version>/commands/` | Migration artifact |

**What:** Hosts that used the retired CPP marketplace may still execute commands
from a version-stamped cache. CPP no longer publishes `plugins/<family>/`
sources, so that cache is pending uninstall rather than reconciliation.

**Risk:** High until removed. Issue #662 recorded an executed cache 34 commits /
48 command files behind while `/plugin update` reported version 1.1.0 current.
The stamp did not move with command content, so there was no marketplace
reconciliation path short of per-family uninstall/reinstall.

**Detection:** `scripts/install-drift.sh` (`make install-drift-check`) names
cached families as a retired, non-failing surface. It does not compare content
against the removed plugin trees.

**Migration:** `/plugin uninstall <family>@cpp` for each of the 15 CPP families.
Issue #663's restored tiered symlink surface replaces the cache.

## Repo-Controlled (No Drift Risk)

These artifacts are fully managed by the repo:

- **CI pipeline** - `.woodpecker.yml` read fresh on every pipeline run
- **CI task manifest** - `.claude/cicd_tasks.yml` read fresh by the deterministic runner
- **Makefile targets** - Executed from repo checkout

## When Bootstrap Runs vs When Deploy Runs

| Script | Runs At | Frequency | Reconciles? |
|--------|---------|-----------|-------------|
| `bash-prep.sh` | Workstation setup | Once | No (idempotent, re-runnable) |
| `bootstrap-secrets.py` | Woodpecker setup | Once | No (manual credential rotation) |
| `make deploy` | Manual local deploy or `/flow:deploy` | Operator-controlled | No-op - CPP ships no deployable services since #469 |

## Drift Detection

Run drift detection manually when reconciling workstation-managed artifacts:

```bash
# Check for drift
make drift-check

# Check with remediation suggestions
scripts/drift-detect.sh --fix
```

The drift report includes deployment-model checks for MCP servers:

- Docker/systemd conflicts for the same server
- failed or stuck MCP systemd units
- orphaned MCP systemd units that the repo no longer ships
- port binding conflicts on MCP ports 8080-8089

The script only reports and suggests remediation. Cleanup remains opt-in.

The `drift_check` task remains available in the CI task manifest's deploy plan for
operator-driven deploy workflows, but the Woodpecker CI pipeline does not run it as
a pre-deploy gate.

## Pi topic skills

Standalone builds write outside agent/history configuration. Explicit
`pi-skill-sync.py --install` writes only canonical `<agent>/skills/<slug>`,
management state below `<agent>/skills/.cpp-managed`, and the exact advisory
lock `<agent>/.cpp-skills.lock`. The primary lock's parent is not an additional
inventory or write scope. No auth-file metadata establishes policy/selection.

Management state comprises `ownership.json`, work transactions/pending journal,
adoption backups under `work/transaction-*/backup`, and persistent sibling locks
`.ownership.json.cpp-lock` and `.work.cpp-lock`. The real core takes all three
locks exclusively for refresh. Verify opens existing locks shared and creates
no files/directories/records. Unreadable or unstable evidence is unknown.
Explicit adoption reports its retained backup location; undo requires reviewing
that exact backup against current package/record state, never blindly deleting
foreign neighbors or replacing edited files. Interrupted transactions retain
recovery evidence for review. Owner installation/undo validation remains #1897.

Shared updater enrollment is deferred to #1900. The drift reader remains a
read-only file snapshot. Runtime effectiveness and host RPC/syscall acceptance
stay unknown until their separate fixture observations execute.

## Antigravity Option B topic and command skills (#1888, #1889, #2056, #1892, #1893)

`scripts/cpp-host-update.py` manages Antigravity Option B skills as self-contained
loose copies (no symlinks) under `~/.gemini/config/skills/<skill>/` (31 packages:
18 topic skills with bundled external guides under `references/`, plus 13
command-derived skills), with management state strictly below
`~/.gemini/config/skills/.cpp-managed/` (`ownership.json`, transaction work/backup
records) and shared advisory lock `~/.gemini/config/.cpp-skill-install.lock`.
Standalone builds write to ignored `antigravity/skills/` via
`scripts/antigravity-skill-sync.py`.

- **Opt-in & isolation:** CLI presence alone never enrolls a host. `/cpp:init`
  selects `antigravity` independently and invokes `scripts/cpp-host-update.py refresh
  --select antigravity --only-selected`, leaving unrelated harnesses untouched;
  `/cpp:update` refreshes adopted AGY installs through Step 5a with no separate
  per-CLI update block.
- **Ownership & preservation:** Foreign sibling skills remain untouched; hand-edited
  or colliding packages are preserved until explicitly adopted via
  `--adopt antigravity:<package>` (retaining backups in
  `~/.gemini/config/skills/.cpp-managed/work/transaction-*/backup`). Respects
  `CPP_DEFER_SURFACES` and never reads AGY credentials.
- **Detection, recovery & uninstall:** `scripts/install-drift.sh` and `/cpp:status`
  report installed skills verbatim (`current`, `DRIFT`, `UNKNOWN`, `not-applicable`).
  Full setup, failure recovery, uninstall, and parity limits live in
  [ANTIGRAVITY_SETUP.md](ANTIGRAVITY_SETUP.md).

## Antigravity global rules (#1890)

`scripts/antigravity-global-rules.py` (and `AntigravityAdapter.apply_global_rules`
inside `scripts/cpp-host-update.py`) manages `~/.gemini/config/GEMINI.md` as an
Option B copy built from `~/.claude/CLAUDE.md` plus optional user-owned host-local
additions in `~/.gemini/config/GEMINI.local.md` (appended under
`## Antigravity-only additions`).

- **Hard size ceiling & lock:** Acquires `~/.gemini/config/.cpp-skill-install.lock`
  with `O_NOFOLLOW` confinement and enforces a **23,800-byte** hard ceiling (below
  AGY's documented 24,000-byte per-file limit; B2 observed 23,800 bytes loading
  completely and 26,000 bytes truncating silently, exact cutoff unmeasured),
  refusing oversize inputs (`--check` reports `oversize`, `--write` reports
  `refused-oversize`, exit 3) without truncating. The 20,000-token aggregate
  budget remains unmeasured and is reported explicitly as such.
- **Adoption & deferrals:** Refuses unmanaged or hand-edited `GEMINI.md` unless
  `--adopt` (or `--adopt antigravity:GEMINI.md`) is explicitly passed, saving a
  non-clobbering `~/.gemini/config/GEMINI.md.pre-cpp-<UTC>` backup first. Flags
  companion `~/.gemini/config/AGENTS.md` files as advisory. `CPP_DEFER_SURFACES`
  is enforced by `scripts/cpp-host-update.py` (not by standalone
  `scripts/antigravity-global-rules.py --write`); on a fresh install with
  `GEMINI.md` deferred, `cpp-host-update.py` refreshes skills (45 members
  examined), leaves `GEMINI.md` untouched, and exits 1.

## Antigravity global MCP configuration (#1891)

`scripts/mcp-drift.py --antigravity` (backed by `lib/antigravity_mcp.py`) manages
CPP-owned MCP server keys inside `~/.gemini/config/mcp_config.json` using Option B
key-scoped merges under `~/.gemini/config/.cpp-skill-install.lock`. Ownership
digests (`mcp-ownership.json`) and pre-adoption backups (`existing_mode & 0600`,
under `.cpp-managed/backups/mcp_config.<timestamp>.<suffix>.json`) live under
`~/.gemini/config/.cpp-managed/`.

Foreign top-level keys and unrelated `mcpServers` entries are preserved untouched.
Only measured `agy 1.5.30` transports (`stdio` and Streamable HTTP `serverUrl`)
are accepted; legacy `/sse` and legacy `url` entries report `unsupported-transport`
(exit 1). Static config fidelity (`current`, exit 0) never implies live server
health; live health requires a separate nonce-backed JSON-RPC tool call.
See [ANTIGRAVITY_SETUP.md](ANTIGRAVITY_SETUP.md) for setup, recovery, and uninstall
procedures.

## Qwen Code topic and command skills (#2078)

`scripts/cpp-host-update.py` manages Qwen Code skills as Option B managed copies
(no symlinks) under `~/.qwen/skills/<skill>`, with management state strictly
below `~/.qwen/skills/.cpp-managed/` (`ownership.json`, transaction work/backup
records) and advisory lock `~/.qwen/.cpp-skill-install.lock`. Standalone builds
write into ignored `qwen/skills/` via `scripts/qwen-skill-sync.py`.

`QwenAdapter` never reads or modifies `~/.qwen/` OAuth/credential files or
`~/.agents/skills/`. Foreign sibling skills under `~/.qwen/skills/` remain
untouched, hand-edited or colliding packages are preserved while safe packages
refresh, and legacy unledgered installs require exact-byte match or explicit
reviewed `--adopt qwen:<package>`. Global rules (`~/.qwen/QWEN.md`) are managed
by `scripts/qwen-global-rules.py` below; MCP registration (`~/.qwen/settings.json`)
and cross-platform `cpp:init` / `cpp:update` refresh follow in subsequent slices.

## Qwen global rules

`scripts/qwen-global-rules.py` (#2078 Slice 2) manages `~/.qwen/QWEN.md` as an
Option B copy built from `~/.claude/CLAUDE.md` verbatim plus optional host-local
`~/.qwen/QWEN.local.md` under a canonical generated header.

- **Lock & confinement:** Acquires `~/.qwen/.cpp-skill-install.lock` (`LOCK_EX` on
  `--write`, non-mutating `LOCK_SH` or consistent snapshot on `--check`) before
  reading inputs or target, descending from `/` with `O_NOFOLLOW` and verifying
  non-blocking `S_ISREG` regular files.
- **Safety boundaries:** Never creates `~/.qwen` in `--selected auto` mode; refuses
  `unmanaged` or `hand-edited` files (including first-line header tampering) unless
  `--adopt` is passed, which saves `QWEN.md.pre-cpp-<UTC>` with restrictive
  `existing_mode & 0o600` permissions first. Respects `--defer-surface` and
  `CPP_DEFER_SURFACES` via lexical and physical overlap checks.
- **Coexisting `AGENTS.md` & honesty:** Live measurement on Qwen `0.15.10`
  (`docs/measurements/qwen-global-rules-2078b.md`) confirmed `~/.qwen/AGENTS.md`
  loads alongside `~/.qwen/QWEN.md`; non-empty `~/.qwen/AGENTS.md` is flagged as an
  informational coexistence warning. Static file checks never claim live Qwen
  runtime effectiveness.

## Qwen global MCP configuration (#2078)

`scripts/qwen-mcp.py` (backed by `lib/qwen_mcp.py`) manages CPP-owned MCP server
keys inside `~/.qwen/settings.json` using Option B key-scoped merges under
`~/.qwen/.cpp-skill-install.lock`. Ownership digests and restrictive `0600` (or
`existing_mode & 0o600`) pre-adoption backups live under `~/.qwen/.cpp-managed/`.

Foreign top-level keys (`$version`, auth, telemetry, theme, model settings) and
unrelated `mcpServers` entries are preserved untouched. Only measured `qwen 0.15.10`
transports (`stdio` and Streamable HTTP `httpUrl`) are accepted for CPP-owned keys;
legacy SSE (`url` / `/sse`) and Antigravity `serverUrl` entries report
`unsupported-transport` (exit `1`). Secret env values, HTTP headers, and endpoint
URLs are redacted in output. Static config fidelity (`current`, exit `0`) never
implies live MCP server health.
