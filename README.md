# Claude Power Pack

**v17.0.0** - Consumer-repository import isolation for CPP module launches: command documents and topic skills go through the audited `scripts/cpp-python.sh` launcher, and finish gates and three flow helpers use isolated interpreter invocations (`scripts/cpp-memory` and inline `python3 -c` snippets are not yet isolated: `#2246`, `#2247`), warn-and-continue on unmeasured `agy` and `codex-cli` versions and unknown Claude stream fields, reviewer CLI versions bound into counter-model receipts, canonical installed skill modes, and source fingerprints that no longer abort reviews on sibling-worktree commits and fetches, for [Claude Code](https://docs.anthropic.com/en/docs/claude-code), Codex, and Antigravity.

## What It Does

- **Workflow commands** (`/flow:auto`, `/flow:start`, `/flow:eli5`, `/flow:finish`) - Issue-driven development with worktrees, a pre-implementation ELI5 plan/necessity approval gate that cannot be bypassed (#775), quality gates, automated PR lifecycle, and CI verification. The necessity gate also ships standalone as [eli5-gate](https://github.com/cooneycw/eli5-gate) - installable without CPP via `/plugin marketplace add cooneycw/eli5-gate` or `npx skills add cooneycw/eli5-gate`; CPP vendors its canonical core (file gate improvements there)
- **Lanes and monthly review** (`/lane:create`, `/lane:update`, `/monthly:create`, `/monthly:review`) - a project lists the ways its work runs (checkout, harness, driver, coordination, CI provider, project state); a plan says which it will test and the closing record says which were demonstrated. `/project:next` carries a monthly review line.
- **Wave orchestration** (`/flow:wave`, `/flow:register`, `/flow:sync`) - dependency-ordered issue waves with per-driver capability declarations and durable mailbox delivery. Assignment-bound receipts and finite deadlines make completion recoverable when a message is lost, including rework and merge. The coordinator must arrange deadline checks and establish a shared receipt store; the helper does not install a scheduler. See the [receipt-store and deadline contract](docs/agents/flow-wave-completion.md).
- **Managed host skills and Antigravity Option B** - `scripts/cpp-host-update.py` refreshes existing Claude links/topic copies, Codex skills, Antigravity Option B skills and global rules (`~/.gemini/config/GEMINI.md`, with read-only AGY MCP drift check), and Qwen skills at one CPP revision, preserving foreign or edited content and reporting non-current components. AGY key-scoped MCP merges (`~/.gemini/config/mcp_config.json`) run via `scripts/mcp-drift.py --antigravity --agy-merge` (or `/cpp:init`), Qwen global rules (`~/.qwen/QWEN.md`) sync via `scripts/qwen-global-rules.py`, and Pi has separate topic build/install/verify support. See [Antigravity setup and recovery](docs/ANTIGRAVITY_SETUP.md) for measured paths, recovery playbooks, and honest parity limits.
- **MCP servers** extending Claude Code's capabilities:
  - **Second Opinion** - Multi-model code review via external LLMs (Gemini, OpenAI, Anthropic), served by the external `cooneycw/mcp-second-opinion` repo and registered at user scope by `/cpp:init` (streamable-http)
  - **Browser automation** - upstream `@playwright/mcp` server (npx/stdio, no container), registered by `/cpp:init`
  - **Tavily** - web search, content extraction, site crawling, and URL mapping via the upstream `tavily-mcp` server (npx/stdio), registered by `/cpp:init`; API key stored in AWS Secrets Manager (`claude-power-pack/mcp-keys`)
- **PowerPoint generation** - Slide decks via the native Anthropic `pptx` skill (`npx skills add anthropics/skills@pptx`)
- **Security scanning** (`/security:scan`) - Deterministic secret, dependency and policy checks. Semantic code review is provided separately by Claude Code's `/security-review`; git-history secret scanning uses `/security:deep` with gitleaks.
- **Secrets management** (`/secrets:*`) - Environment-based credential retrieval, local plaintext dotenv bundles with owner-only permissions, and optional AWS Secrets Manager, with masked credential displays, audit logging and an optional web UI.
- **CI/CD integration** (`/cicd:*`) - Explicit per-project GitHub Actions/Woodpecker provider selection, framework Makefile and pipeline generation, local PR protection, health checks, and IaC scaffolding
- **Woodpecker CI** - Self-hosted pipeline (secret-scan, lint, test, typecheck) with programmatic status polling
- **Project scaffolding** (`/project:init`) - Zero-to-GitHub-repo setup with Makefile, CI pipeline, and Docker config
- **Skills ecosystem** - Discover, install, and manage agent skills from [skills.sh](https://skills.sh/) via native `npx skills` and the `/plugin` marketplace (the CPP `/skills:*` wrapper was retired in issue #437)
- **CPP does not mask tool output.** `scripts/hook-mask-output.sh` still ships and still works - it is a filter you can run over a file at rest, and `/security:*` uses it that way - but nothing routes live Bash or Read output through it, and CPP no longer declares anything that claims otherwise (issue #1206). **Do not read unmasked output as evidence that nothing needed masking**: assume everything a command prints reaches the transcript verbatim. Destructive commands are handled by Claude Code's native git auto-blocking + OS sandbox.

## Requirements

- Python 3.11+
- Bash 4.4+ first on PATH (on macOS: `brew install bash`)
- Git for repository workflows; Git 2.36+ is required specifically for `worktree-remove.sh --finish-partial-removal` verification
- [uv](https://docs.astral.sh/uv/) package manager
- Docker is optional for ordinary consumer workflows; it supports a local external second-opinion server, the gitleaks fallback, or explicitly requested CPP image/root qualification.
- CPP contributors: local pre-review CI-shape qualification requires non-root Linux, uv and a working bootstrap Python. Other repository targets do not run CPP qualification. See [CI-shape prerequisites and scope](docs/scripts/ci-shape-check.md).
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) CLI for Claude Code workflows, or Codex CLI for Codex workflows
- GitHub CLI (`gh`) for issue/PR workflows

## Install

CPP's own plugin marketplace was retired by issue #662 and ADR [0005](docs/decisions/0005-retire-plugin-marketplace-distribution.md). Clone the repository; the `/cpp:init` capability chooser + `/cpp:update` symlink surface is the canonical command installation path (restored by issue #663):

```bash
git clone https://github.com/cooneycw/claude-power-pack.git
cd claude-power-pack

# The canonical installer (restored by issue #663):
/cpp:init
```

Existing CPP marketplace users should run `/plugin uninstall <family>@cpp` for each of the 15 installed families. `scripts/install-drift.sh` reports installed helpers and skills against their sources; toolchain provenance identifies the checkout used for that comparison.

`/cpp:update` refreshes installed artifacts as well as the checkout. It runs one
revision-bound refresh for existing Claude command/helper links, Claude topic
copies, Codex skills, Antigravity Option B skills/global rules, and Qwen skills,
even when pulling source changes nothing. Shared results identify copies and links
separately and retain per-component conflicts. Unexpected personal content stays
preserved. Differing legacy Codex copies require an explicit scoped adoption choice
with recoverable originals; identical current legacy output initializes ownership
without a question. A current checkout alone does not prove installed copies are
current. See [host-managed artifacts](docs/HOST_MANAGED_ARTIFACTS.md) and
[Antigravity setup](docs/ANTIGRAVITY_SETUP.md).

### Host setup

`/cpp:init` selects independent host-install capabilities: commands, scripts,
MCP servers, CI/CD host checks, Codex, Qwen, Gemma, Antigravity, Copilot and optional
extras. The historical tiers remain quick-start presets. Real prerequisites are resolved
without forcing unrelated components: Codex, Antigravity and Copilot need commands and
scripts (scripts brings the permission profile); Qwen and Gemma need commands. Antigravity and
Copilot are optional harnesses: an absent `agy` or gateway is recorded as a supported
absence, and `/cpp:init` never contacts a Copilot gateway (use `/copilot:status`). Custom Codex + Gemma includes commands, runtime
scripts and the local seam without CI/CD or Claude MCP setup. Each optional
extra keeps its own consent question. See the [capability and preset table](.claude/commands/cpp/help.md#installation-capabilities-and-presets).

New schema-2 `.claude/cpp-install.json` receipts bind requested/resolved
capabilities to permitted observed outcomes. Schema-1 receipts remain readable,
including their immutable CI-enrolment pin. These are historical observations,
not proof of current connectivity; unreadable selection stays unknown, and a
selected component is not a successful installation. Host setup does not
generate project Makefiles or CI pipelines.

Depending on the selected capabilities, host setup includes:

- **External Second Opinion server** - the multi-model review server lives in its own repo ([cooneycw/mcp-second-opinion](https://github.com/cooneycw/mcp-second-opinion)). Start the external server, then register it with `claude mcp add --transport http --scope user second-opinion "${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp"` (for a remote host, export `SECOND_OPINION_URL` first rather than editing the URL, so every install names the same endpoint).
- **Browser automation** - registers the upstream `@playwright/mcp` npx/stdio server (no container).
- **Tavily web tools** - registers the upstream [tavily-mcp](https://github.com/tavily-ai/tavily-mcp) npx/stdio server for web search, extract, crawl, and map. Requires `TAVILY_API_KEY` (stored in AWS Secrets Manager `claude-power-pack/mcp-keys`).
- **Secrets provisioning** - AWS Secrets Manager access for Woodpecker CI keys (`essent-ai`) and the `CPP_MEMORIES_DSN` common-memory DSN; fetched directly via the AWS SDK/CLI.
- **Host CI capabilities** - The selected `cicd` capability (legacy CI/CD preset) probes each registered provider independently and writes `<projects>/.claude/cpp-host.json`. Project consumers show the recorded timestamp and readiness; missing, inaccessible and container-unavailable evidence stays unknown. Refresh the host record when current capability matters.
- **Bootstrap prerequisites** - bash 4.4 or newer first on PATH (macOS ships 3.2: `brew install bash`), `jq`, and the optional spec-kit CLI (`specify`, the engine behind `/spec:adopt`). `/cpp:init`, `/cpp:update` and `/flow:doctor` report a bash below that floor, and `/flow:auto` refuses to start on one.
- **Antigravity Option B setup** - Opt-in `antigravity` capability installs 41 self-contained topic/command skills under `~/.gemini/config/skills/`, global rules `~/.gemini/config/GEMINI.md` (with optional `~/.gemini/config/GEMINI.local.md` under a 23,800-byte ceiling), and optional key-scoped MCP merges into `~/.gemini/config/mcp_config.json`, without touching foreign artifacts or AGY credentials. See [`docs/ANTIGRAVITY_SETUP.md`](docs/ANTIGRAVITY_SETUP.md).
- **Permission census hook + flow allowlist** - registers the observe-only PermissionRequest census hook and merges the read-only `/flow:*` allowlist - including the audited flow helper-script rules that make `/flow:auto` Phase 1 prompt-free (issue #581) - into `~/.claude/settings.json` (both user-confirmed).

`/cpp:update` refreshes those same host artifacts. See [`docs/HOST_MANAGED_ARTIFACTS.md`](docs/HOST_MANAGED_ARTIFACTS.md) for the full inventory.

Use `/project:init` for a new project or `/cicd:init` for an existing repository.
They record the explicit `pipeline.providers` list in `.claude/cicd.yml`,
generate the selected providers' pipelines and derive local
`.claude/branch-protection.json` from supported PR checks. A missing provider
choice is unknown, not an implicit Actions default. Applying protection to
GitHub requires separate explicit approval. See the [CI provider chain](docs/architecture/ci-provider-chain.md).

### Developing CPP itself

To work on CPP (not just use it), clone and run the quality gates:

```bash
git clone https://github.com/cooneycw/claude-power-pack.git
cd claude-power-pack
uv sync --extra dev
make verify
```

`make verify` runs lint, the test suite, typecheck, security/static checks and
the registered negative-control battery. The local battery uses
`--strict --allow-unavailable`: a control whose tool is absent is explicitly
unexamined, not a passing control. The CI battery stages its required tools and
uses strict mode without that allowance; mutation probing is a separate check.
The closing coverage report names checkers that were not run and why, including
CI-only or host/network-dependent checks. A checker accounted for nowhere fails
the gate, so it cannot silently be wired to nothing (#1028).

`.claude/commands/<family>/*.md` is the permanent source of truth. It feeds only the generated Codex harness surface: `scripts/codex-skill-sync.py` emits per-command Codex skills under `codex/skills/` (`make codex-skills`, issue #555). That tree is ignored build output since issue #1670 (ADR 0013): CI and `make verify` build it and check the build (`codex-skills-check`, #1028), and `--install` refuses a tree that differs from its sources. A bundled helper ships with what it actually runs - its sibling scripts and the libraries it imports - so the shipped copy can start. The older flat `codex/prompts/` surface it replaced was retired at the #556 cutover. Codex's GLOBAL instructions are a separate, opt-in surface: `make codex-global-agents` builds `~/.codex/AGENTS.md` from `~/.claude/CLAUDE.md` plus the owner's `~/.codex/AGENTS.local.md`, and `/cpp:status` reports when the two have drifted (#1441).

## Project Structure

```
claude-power-pack/
  .claude/commands/     Slash commands (/flow:*, /cicd:*, /security:*, etc.)
  codex/skills/         Generated Codex SKILL.md skills, second harness surface (#555)
  codex/cpp-memory.md   Curated Codex /cpp-memory prompt (#433; flat codex/prompts/ retired #556)
  lib/host_update/      Shared ownership, preservation and host-update adapters
  antigravity/skills/   Ignored portable AGY topic and command skill build output
  pi/skills/           Ignored portable Pi topic build output
  lib/creds/            Secrets management library
  lib/security/         Security scanning library
  lib/cicd/             CI/CD framework detection and generation
  lib/vendor.py         Shared fetch/pin/drift core for external-repo links (#1012)
  docs/skills/          Topic-focused best practices (~3K tokens each)
  docs/scripts.md       The scripts/ inventory, one line per script (#1672);
                        population derived + gated by make scripts-inventory-check (#1013)
  docs/scripts/         Per-script history, one file per script (#711, #1672)
  docs/commands-reference.md  Per-command detail beyond the skill listing (#711)
  docs/security/dependency-advisory-dispositions.md
                        Per-advisory verdicts for the root uv.lock: look a scanner's
                        GHSA/PYSEC/CVE id up here before re-deriving it (#922)
  docs/security/bandit-finding-dispositions.md
                        Per-finding verdicts for bandit's MEDIUM+ residual: look a
                        (file, rule) pair up here before re-deriving it (#1113)
  woodpecker/           Woodpecker CI server + agent deployment configs
  templates/            Makefile, workflow, and container templates
  scripts/              Shell utilities
  controls/             Registered negative controls: per-gate fixtures + blind anchors (#924)
  tests/                Unit tests
  .woodpecker.yml       CI pipeline (secret-scan, lint, test, typecheck, drift gates, negative controls)
  Makefile              Build interface for all operations
```

## Key Commands

| Category | Command | Description |
|----------|---------|-------------|
| Workflow | `/flow:auto 42` | Full issue lifecycle in one shot |
| Workflow | `/flow:start 42` | Create worktree for an issue |
| Workflow | `/flow:eli5 42` | Plain-language intent + necessity verdict + plan approval gate |
| Workflow | `/flow:finish` | Lint, test, typecheck, commit, push, create PR |
| Workflow | `/flow:wave` | Orchestrate issue waves with assignment receipts, deadlines and explicit recovery |
| Lanes | `/lane:create` | Write the project's lane file, `.claude/lanes.md` |
| Lanes | `/lane:update` | Re-check the lane file against recently closed fixes |
| Review | `/monthly:review` | The monthly review `/project:next` prompts for |
| Improve | `/self-improvement:retro` | Post-run friction retro: capture -> codify durable fixes (the grill-me cycle) |
| Project | `/project:init myapp` | Scaffold a new project with explicit CI provider selection and local PR protection |
| Security | `/security:scan` | Deterministic secret, dependency and policy checks |
| Secrets | `/secrets:list` | List managed credentials |
| CI/CD | `/cicd:init` | Configure framework build/CI, record providers and derive local PR protection for an existing repo |
| Docs | `/documentation:c4` | Generate C4 architecture diagrams |
| Browser | `/browser:session create gmail` | Named concurrent browser sessions (lease-desk pool) |
| Review | `/second-opinion:start` | Get code review from external LLMs |

## MCP Servers

CPP ships no container runtime (retired in #469). The `/second-opinion:*` and `/evaluate:*` commands consume an **external** second-opinion server that runs from its own repo:

- Server repo: https://github.com/cooneycw/mcp-second-opinion (server + the AWS Secrets Manager Agent sidecar build recipe + a standalone docker-compose)
- `second-opinion` is registered at USER scope as a streamable-http client at `${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp` (issues #633, #1256): localhost 8080 by default; for another host export `SECOND_OPINION_URL` with the base url, no `/mcp` (e.g. `export SECOND_OPINION_URL=http://127.0.0.1:8090`, or a Tailscale URL), before registering. CPP ships no project-scope `.mcp.json` entry, so nothing competes with the user-scope one. Start the external server, then register it (`/cpp:init` and `/cpp:update` do this for you):

```bash
claude mcp add --transport http --scope user second-opinion "${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp"
```

Browser automation uses the upstream `@playwright/mcp` npx/stdio server (registered by `/cpp:init`). Tavily web search/extract/crawl/map uses the upstream `tavily-mcp` npx/stdio server (registered by `/cpp:init`); its API key (`TAVILY_API_KEY`) is stored in `claude-power-pack/mcp-keys` alongside the Second Opinion keys. CPP runs no secrets sidecar. Separately, `/secrets:*` can store application values in local plaintext dotenv bundles outside the repository with owner-only permissions, or use AWS Secrets Manager. The remaining AWS Secrets Manager consumers (`essent-ai` for Woodpecker CI keys and the `CPP_MEMORIES_DSN` common-memory DSN) fetch directly via the AWS SDK/CLI.

## CI/CD

Woodpecker runs pull-request pipelines and main pushes on agents labelled
`host: kyleci` and `pool: cpp`. CPP's own workflow includes the required CI-shape
step below; generated consumer repositories keep their own step graph.

- **Secret scan:** gitleaks scans the checked-out commit in the depth-1 CI clone before dependent checks run. This does not establish full-history coverage; `/security:deep` provides the separate history-scanning path.
- **CI-shape qualification:** the selected suite runs in real depth-1 and tree-filtered clones. CPP review requires GOOD for a clean, unchanged committed checkpoint; alternate reviewers first use the maintained helper's `--qualify-only` entry. Woodpecker runs the image tier in the pinned validate image with staged Git/Make. Local GOOD leaves root UNKNOWN; missing prerequisites or incomplete outcomes block the requested qualification.
- **Runner replay:** the exact required 41-test replay runs alongside validate in a private depth-1 checkout with bound evidence; validate keeps its full pytest coverage.
- **Tool staging:** `shellcheck-stage` and `jq-stage` copy their content-pinned binaries into `.ci-bin` for the steps that need them. Staging is deliberately SEPARATE from the gates that use those tools (#1086): `validate` needed one second of copying from a step that also spent thirty seconds linting, and `pytest` sat behind all of it
- **Validate:** lint (ruff) + test (pytest, parallel with an explicit worker cap - never `-n auto`) + typecheck (mypy) in a single consolidated step
- **Negative controls:** every registered gate must still report BAD on its known-bad fixture and GOOD on its known-good one, and each control must be demonstrated against a vendored anchor that MISSES the known-bad input - a control with no anchor is `UNPROVEN` and fails the step (#924). A case may also register that the gate must REFUSE a verdict - the "I could not look, or could not look completely" branch every gate here has - which is told apart from both a finding and a crash by a declared marker (#1129)
- **Python SAST:** `bandit` over `lib/` and `scripts/`, gated at severity >= MEDIUM (#962). The skip list is EMPTY: codex-power-pack's inherited `--skip B104,B108,B310,B602` was measured against this tree and found to remove 10 of its 11 MEDIUM+ findings, because `shell=True` and hard-coded `/tmp` paths are what a repository of shell-out helpers does. The accepted residual lives one line per (file, rule, count) in `.bandit-audit-allow`, so a new site is a finding and a fixed one turns the gate red until its line comes out - though a same-count replacement is a named, tested blind spot rather than a claim. The step runs the live positive control BEFORE the audit, because a scan that cannot see prints the same clean line as a clean tree. The band BELOW that threshold is enumerated by RULE CLASS rather than counted in aggregate (#1114): all seven classes in this tree were read and accepted, each carries a `reviewed-low` record pointing at [ADR 0010](docs/decisions/0010-bandit-low-band-disposition.md), and a LOW finding whose class has no record reddens the gate - which is the opposite of the `--skip` #962 rejected, since it suppresses nothing and adds a distinction the count could not draw
- **Consumer CI verification:** `flow:auto` polls the project's recorded provider lanes after merge: Actions through GitHub, Woodpecker through its API/CLI. It aggregates the selected lanes and preserves missing or unknown evidence rather than inferring success.

Generated main application pipelines for both providers check counter-model
receipts through a verified CPP checkout pinned to the install receipt's
immutable revision. Same-repository PRs without a valid receipt fail;
positively identified forks warn, while missing pin/identity or bootstrap errors
are UNKNOWN/retry. Infrastructure-only templates are excluded. Update CPP,
refresh `/cpp:init`, regenerate the pipeline and review the pin change to adopt
this job in an existing generated file. See [generated CI enrolment](docs/agents/generated-ci-enrolment.md).

### Consumer pipeline migrations

Before regenerating AWS Actions deploy jobs, change IAM's exact OIDC subject
from `repo:O/R:ref:refs/heads/main` to `repo:O/R:environment:production` and
restrict the GitHub production environment to main. Review/regenerate required
checks to include `secret-scan`. Generated consumer Actions jobs pin action
commits and uv, limit permissions, disable checkout credential persistence,
bound job duration and scan full history with redaction. CI concurrency is
per-SHA; the dedicated production deploy group lets the active deploy finish
and retains only the newest pending deploy. Tag/release writers need an
explicit dedicated-job permission grant.

Both generated providers reserve `deploy` for their dedicated main-push stage.
Move it from `pipeline.branches.pr` to `pipeline.branches.main`, and choose a
separate non-deploy `pipeline.woodpecker.smoke_target` when runtime smoke is
enabled. Branch and enabled smoke targets must match `[A-Za-z][A-Za-z0-9_-]*`:
split compound entries and rename targets with paths, dots, options or variable
syntax. Main-only application work is retained; deploy-only main invents no
lint/test targets. Woodpecker has no Actions-style serialized concurrency group.
See the [full migration notes](CHANGELOG.md).

### CPP's own CI

The image-build, CVE-scan, SBOM, compose-policy, and runtime-smoke stages were retired with CPP's Docker MCP runtime in #469.

CPP's workflow selects the owner's `host: kyleci`, `pool: cpp` agents. The Woodpecker UI is at `woodpecker.essent-ai.com`; see the checked-in workflow for the step graph and pinned tool images.

## Changelog

**What a version number means here (Nit Store #864, absorbed into #1499):**
the older headings record milestones on rolling `main`. `v10.1.0` is now a
real annotated tag at [`626a96d9`](https://github.com/cooneycw/claude-power-pack/commit/626a96d927ae35776e062d6b4d2e6e19c24ab630), created retroactively by owner ruling.
It can be fetched with `git fetch origin tag v10.1.0`. That historical milestone
had no GitHub Release; later releases include the published
[v13.0.0 release](https://github.com/cooneycw/claude-power-pack/releases/tag/v13.0.0).
Further release/tag decisions remain the operator checkpoint
tracked at [#1278](https://github.com/cooneycw/claude-power-pack/issues/1278).

### v17.0.0 (2026-12-25)

A major release with forty-seven merged PRs since `v16.1.0`. Default behavior
changes, so read the upgrade notes in [CHANGELOG.md](CHANGELOG.md) before
re-pinning; then re-run `/cpp:update`.

- **Import isolation (`#2148`, `#2208`, `#2223`, `#2233`, `#2245`)**: CPP module
  launches in command documents, topic skills, finish gates, and three flow
  helpers now run through `scripts/cpp-python.sh` or an isolated interpreter,
  so a consumer repository's own `lib/` cannot intercept them. **Not yet
  isolated:** `scripts/cpp-memory` (`#2246`) and 22 inline `python3 -c` lines
  in 7 command documents (`#2247`) can still run consumer-controlled code, so
  do not treat an untrusted checkout as safe for those.
- **Warn instead of refuse (`#2220`, `#2235`)**: `agy-run` warns on an
  unmeasured `agy` version and the counter-model facts route warns on an
  unmeasured `codex-cli` version, each recording a measured flag; `claude-run`
  warns on unknown stream fields. All three continue instead of refusing.
- **Receipts bind the reviewer CLI version (`#2230`)** and verify implementer
  and reviewer identity on both scopes (`#2197`, `#2198`).
- **Canonical installed modes (`#2213`)**: Codex skills and helpers install as
  `0644`/`0755`. A legacy group-writable install can stop `/cpp:update` (exit
  4 when only modes differ); run `python3 scripts/codex-skill-sync.py --install`
  from the updated checkout, then `/cpp:update` again.
- **Source fingerprints scoped to the checkout (`#2196`, `#2211`)**: sibling
  worktree commits and fetches no longer abort native Claude or AGY reviews.
  A concurrent sibling `rebase`, `pull --rebase`, or `am` still aborts.
- **Refused**: a CPP checkout path containing `:` (`#2223`, `#2245`).
- **Still open at the tag**: `#2227`, `#2239`, `#2246`, `#2247` (see
  CHANGELOG.md).

### v16.1.0 (2026-12-19)

A minor release with eleven delivery PRs since `v16.0.0` (`#2118`, `#2119`,
`#2121`, `#2126`, `#2132`, `#2134`, `#2141`, `#2142`, `#2143`, `#2147`,
`#2152`; consolidates the untagged `16.0.1` checkpoint from `#2135`). No
required migration for existing consumer pins: re-run `/cpp:update` to pick up
the changed helpers and packaged skills (upgraders on `flow-helpers-install.sh`
hosts should note `#2113`; Woodpecker enrolment consumers - and GitHub Actions
enrolment consumers with non-conventional or competing `origin/main` +
`origin/master` refs - should keep their existing pin until `#2161` lands). See
[CHANGELOG.md](CHANGELOG.md) for full details and known limitations.

- **Antigravity packaged command skills and session identity (`#2109`, `#2115`)**:
  `codex-code_review`, `codex-ask`, `flow-auto`, `flow-start`, `flow-finish`,
  and `flow-merge` ship as packaged Option B skills (41 Antigravity packages),
  and `flow-preflight.py`, `flow-worktree-claim.sh`, `flow-plan-record.py`, and
  `counter-model-receipt.py` recognise `ANTIGRAVITY_CONVERSATION_ID`.
- **Counter-model review circuit breakers and delta-base merge guard (`#2136`, `#2137`)**:
  shared `REVIEW_POLICY` rubric, canonical triage/Pass-2 stop/deferral bundling
  rules in `docs/agents/issue-contract.md`, opt-in `codex-review-run.sh --since`,
  and offline default-branch merge-base verification (after online
  `prepare-default-ref [--fetch]` preparation) refusing `--since` delta
  reviews as `scope=full` merge evidence.
- **`/cpp:init` Antigravity install path and Copilot capability (`#2111`)**:
  `scripts/cpp-harness-probe.py` checks each harness CLI; an absent `agy` or
  Copilot gateway is a supported install.
- **Fixes (`#2117`, `#2105`, `#2108`, `#2112`, `#2107`)**: stream-attributed
  `/codex:ask` model lookup and guarded `${CLAUDE_PLUGIN_ROOT:+...}` fallbacks;
  `claude-run` accepts `rate_limit_event` frames; `cpp-host-update` source git
  bound sized from measurement; an empty `mcp_config.json` means no MCP
  configured; a `flow-wave` mailbox test race is removed.

### v16.0.0 (2026-12-13)

A major release introducing gate-owned scratch roots with a free-space floor,
Antigravity second-opinion and command-skill surfaces, read-only Copilot
commands with gateway model evidence, and host Codex wave-worker wake via
`codex queue`.

- **Finish gate scratch ownership (`#2048`, `#2073`)**. Run `/flow:repair` to
  install `scripts/gate-tmp.sh` beside `flow-finish-gate.sh`. With Python 3,
  gate mode checks free space and inodes before starting work. If the gate
  refuses a group- or world-writable `TMPDIR` without the sticky bit, use a
  private `0700` directory or a sticky `/tmp`.
- **Antigravity surfaces (`#2023`, `#2068`, `#2071`, `#2056`, `#1889`):**
  `/agy:ask` and `/agy:code_review` (any well-formed agy version runs; one
  outside the measured set in `lib/agy_run.py` warns, #2220; see
  `agy-run.py status`; with forced
  `AGY_CLI_DISABLE_AUTO_UPDATE=true`), declared-inventory command-skill
  packaging for Antigravity, and default-refusing native probe gating with
  verified ruling comments.
- **Copilot gateway commands (`#2036`):** `/copilot:ask` and
  `/copilot:code_review` with gateway model evidence and controls.
- **Codex wave wake (`#2072`):** host Codex wave workers now wake idle Codex
  sessions via `codex queue` through `flow-wave-mailbox.sh`.

See [CHANGELOG.md](CHANGELOG.md#1600---2026-12-13) for the full delivery
inventory and required consumer actions.

### v15.1.0 (2026-12-11)

Set `CODEX_HOME` to an existing file-backed Codex login directory before using
`/codex:code_review` or `/codex:auto`. Both runners use a private, filtered
child home. Their tools retain same-user read access to credential files.

- The receipt writer reads attestable model and effort choices from Kyle's
  projection and keeps support for the reviewed metadata-repair reader seals.
- Service-admitted merges hold the barrier through terminal main CI for the
  exact squash commit.

See [CHANGELOG.md](CHANGELOG.md#1510---2026-12-11) for the required setup and
consumer notes.

### v15.0.0 (2026-12-01)

A major release for branch review receipt acceptance, with an optional derived-facts
path for Codex implementers. The required actions are:

- Regenerate in-flight branch receipts at HEAD with fresh review-tree capture and measured observations.
- Pass `--branch <name>` to gate/enrolment callers in detached checkouts; an undeclared branch returns UNKNOWN.
- For a completed full review whose network remains unverified, record `--review-limitation network-unprobed`; use a supported skip reason when the required review obligation is skipped.
- If using `--implementer-facts`, provide the evidence packet and explicit `--head` from an authenticated reviewer session. CI checks shape only; the writer-time fetch is authoritative.

See [CHANGELOG.md](CHANGELOG.md) for the acceptance changes and
[counter-model evidence](docs/agents/counter-model-evidence.md) for capture and facts details.

### v14.0.0 (2026-11-29)

A major release for CPP review and control-verdict acceptance, with managed host updates and
portable topic packages. Ordinary Kyle/skillc targets keep the generic review
path without CPP qualification. See [CHANGELOG.md](CHANGELOG.md) for Breaking
and Upgrading scope.

- Existing Claude links/topics, Codex and AGY topic copies refresh together at one pinned revision, preserving personal content and reporting installed currency.
- Portable Pi and AGY topic packages carry their required resources; Pi installation has bounded owner-reviewed discovery/undo evidence. Broader native rules/MCP integration remains incomplete.
- CPP's maintained review entry requires local CI-shape GOOD before review; CI runs the pinned-image tier and the exact runner replay alongside validate. Local evidence does not claim root success.
- The control harness credits verdicts only after its fixture-cleanup boundary succeeds. Shared disposable-Git setup avoids default repacks and joins forced GC; structural CI tests retain exact agreement checks.
- CI, harness and census incident histories move to indexed references while executable behavior stays unchanged. PR #1995 was superseded by the harness cleanup fix.
- Review-yield reports persist selected-report kinds, collect pinned archives and include scope-less conventional fix titles. Provenance-text validation remains optional, and verify-budget overrides retain explicit manifest opt-in.

### v13.0.1 (2026-11-26)

Fix-only patch from v13.0.0 for the personal-helper data-loss bug (#1913,
PR #1915). Existing personal files and directories are preserved with a
nonzero conflict result; init/update invoke the trusted checkout helper.
This patch includes no other changes from rolling main.

### v13.0.0 (2026-11-22)

A major release for workflow and review consumers. See
[CHANGELOG.md](CHANGELOG.md) for Breaking and Upgrading, including every
feature and user-visible fix since v12.0.0.

- **Review contracts (#1864):** ship matching review/receipt helpers, emit a
  closed finding Kind, accept kind counts, and read the exit footer on stderr.
- **Seven-step flow (#1850/#1857):** documentation moves to its own workflow;
  approved Tier 1 docs-only plans can record the bounded review skip.
- **Delegated lifecycle (#1811):** parents check specification context,
  ownership and stale bases, detect post-child worktree leaks and ignored
  additions before commits, capture friction, finish published records, route
  supplemental findings, declare only explicit parent salvage, and use the
  audited finish wrapper. All twelve tracked gate/verb rows are adopted.
- **New capabilities:** charter mirroring, plan-record convenience verbs,
  plan-only review binding, and an informational monthly review-yield report.
- **Acceptance/fixes:** documented helper flags are verified; shell/citation
  readers, review questions and API-only checkout artifacts are corrected.

### v12.0.0 (2026-11-14)

Seven merged PRs. A major version because three change what the plan record
accepts where a project has adopted a lane file; a project with none sees no
lane change. See [CHANGELOG.md](CHANGELOG.md) for Breaking and the
per-consumer Upgrading section.

- **Lane results (#1823):** a result row is `| <lane> | <result> | <evidence> |`;
  only `passed` or `refused as expected` with evidence counts, and
  `will refuse` lanes owe a result too.
- **Named values (#1823):** a `will test` row names the lane-file values it
  tests, or approval refuses it.
- **Owed at approval (#1821):** what a run owes is stamped when it is
  approved, and only rows under the run's own marker line count; a run
  approved by an older helper is re-approved.
- **One answer vocabulary (#1822):** lane answers match as whole phrases, and
  the delegated drivers offer exactly the four the helper accepts.
- **Kyle lease (#1828, #1831):** the finish gate's lease names its repository,
  branch, issue and PR, and a queue timeout is reported as one.
- **Fixes:** released wave roles start empty (#1804); a `major.minor`
  `pyvenv.cfg` is accepted (#1824).

### v11.1.1 (2026-11-14)

- Historical schema-1 counter-model receipts retain their original count and
  extra-pass reason contract without rewriting records (#1818, PR #1819).
- Schema 2 and newer retain current escalation requirements. The writer's
  version selection and the enrolment gate's independent policy are unchanged.
- Shape compatibility establishes neither the historical producer revision
  nor quota authorization. See the [receipt contract](docs/agents/counter-model-evidence.md).

### v11.1.0 (2026-11-14)

Nineteen merged PRs cover runner PATH isolation, receipt and CI
acceptance hardening, generated pipeline fixes, and bootstrap isolation. See
[CHANGELOG.md](CHANGELOG.md) for the per-consumer Upgrading section.

- **Runner ownership:** target commands use caller PATH; CPP-owned helper
  commands use the reserved `CPP_RUNNER_PYTHON`. Update the CPP pin before
  migrating hand-written helpers, and install target tools and dependencies.
- **Caller actions:** adopt the documented CI status exit codes, receipt
  independence and enrolment checks, main-retention evidence, wave work-reset
  consent, and existing CPP environment protection.
- **Generated pipelines:** regenerate and review application and infrastructure
  jobs to adopt official-main pin verification, immutable images, bounded
  runtimes and corrected IaC commands.
- **Bootstrap and tests:** checking from external directories excludes caller
  package/search-path shadowing; standalone test controls isolate host admission.
- **Delegated drivers:** persist approved plans under `docs/flow-runs/` and
  retain an as-read snapshot when available; unresolved snapshots stay explicit.
  With an adopted lane file, answer its lanes before approval. Demonstrated
  records are required only for lanes marked `will test`; no lane file means
  no lane table or demonstrated record is required. A new parity gate checks
  static helper and plan-record membership with explicit exemptions.

### v11.0.0 (2026-11-12)

The simplification and lanes series (#1673): 56 merged PRs since v10.2.0. A
major version because outputs other repositories read, and things a caller
could run, changed. See [CHANGELOG.md](CHANGELOG.md) for the numbered Breaking
list and the Upgrading section per consumer.

- **Upgrade step:** run `/cpp:update`, then `make codex-install` from the CPP
  checkout (it runs `scripts/codex-skill-sync.py --install`).
  Generated Codex skills are no longer tracked; the install builds and checks
  them. Re-run `/cpp:init` if you use the Trusted or YOLO profile.
- **Lanes:** `.claude/lanes.md` lists a project's lanes; in a project that has
  one, plan approval refuses a record that does not answer them, and the close
  names what was demonstrated. A plan that changes an output names its readers.
- **Changed for callers:** `/flow:deploy <target>` runs the target named;
  `lib.cicd resume` is removed; `FLOW_FINISH_GATE_EXIT` reads 128 for an
  unannounced exit; `flow-ci-status.sh --wait` never exits 0 without a
  verdict; Codex worktree claims name the `codex` process; receipts can record
  more than three passes under a recorded ruling; `/flow:deploy` and
  `/flow:finish` stop when the fallback security scan cannot run.
- **Security:** the secret scan reads extensionless scripts and build files
  and says what it did not examine; two `/cpp:init` deny rules match the
  commands they name; recorded paths no longer carry the host account.
- **Smaller documents:** a word budget for every command document,
  `docs/scripts.md` as an index, the instrument census in `controls/census.md`.

### v10.2.0 (2026-11-09)

Independent host-install capabilities and explicit project CI providers, with
hardened consumer workflows and recoverable wave completion. The release covers
37 merged PRs since v10.1.0; #1623 was fully reverted by #1625 and contributes no
net feature. See [CHANGELOG.md](CHANGELOG.md) for the full release and migration
notes.

- **Setup:** select independent capabilities or a historical tier preset;
  schema-2 install receipts retain selection and observed outcomes, while
  schema-1 records remain readable. Project setup owns Makefiles and pipelines.
- **Consumer CI:** recorded Actions/Woodpecker lanes, pinned main-app enrolment,
  app-bound required checks and hardened Actions jobs. Before regenerating AWS
  deploys, migrate IAM to `repo:O/R:environment:production` and restrict that
  environment to main; adopt the `secret-scan` required check.
- **Deployment:** PR/smoke `deploy` targets and non-allowlisted target names now
  error with repair guidance. Production Actions deployment has its own
  non-cancelling serialized group.
- **Recovery:** shared assignment-bound wave receipts and finite deadlines,
  issue-visible preserved-WIP handoffs, and distinct absent/unknown evidence.

### v10.1.0 (2026-10-28)

**Minor by explicit owner ruling:** "CPP didn't augment anything new. if
anything, v10.1". This supersedes #1278's consumer-action-to-MAJOR rule for this
release. It records 35 commits since 10.0.0, including clearer setup choices,
shared host preflight, reviewed-artifact evidence and guarded Makefile generation.

**Behaviour changes you may notice.** Quiet successful tests now warn unless
`silent_success` is declared per command. New schema 5 receipts need a committed
checkpoint and exact reviewer runtime evidence; historical receipts stay valid.
CPP's runner requires installed Python 3.11 with no implicit download. Standard
GitHub permissions are list/view only in its read categories; Trusted prompts on
every push and `gh api`, and YOLO is explicit opt-in. Init discloses writes and
credential storage before consent and no longer probes writability beforehand.
`detect --generate-makefile` refuses existing entries unless explicitly forced.
Two new init gates and the writer control check the supplied promises/calls.
The [full consumer-action ledger](CHANGELOG.md#behaviour-changes-you-may-notice)
also covers helper paths, guarded merges, CI identity/status, wave/session
contracts and bounded evaluation/resume evidence.

This milestone is fetchable as tag `v10.1.0`; no GitHub Release is published.
The remaining framework-first ordering and general rechecker are still
#1587 work. Advisory evaluation remains bounded and current content is stale;
this release makes no claim of behavioral assurance or deployed-host upgrades.

### v10.0.0 (2026-10-21)

**A major bump, for one change that requires action from anyone building on CPP.**
It is in the CHANGELOG's *Breaking* block with the action:

- `gh-pr-merge.sh`, and so `/flow:merge`, no longer retries a protection-blocked
  merge with `--admin` just because the actor is an admin. Pass
  `--allow-admin-retry` or `--admin` to ask for it (#1489).

**What else changed.** Almost all of 10.0 is the 2026-10-20 Nit Store sweep
(#1483-#1499): 34 commits, 25 of them fixes, mostly to tools that reported a
non-answer as an answer. The finish gate stops counting a nested pytest summary,
or a deliberate negative control, as a real failure (#1485, #1503). `flow-ci-status`
stops blaming a cancelled step on the change, and reports it as `canceled` (#1486).
`/flow:check` stops calling a run with zero checks ready (#1493). `/project:next`
stops dropping dependencies after the first word of a `Depends on:` line (#1488).
`worktree-remove.sh` refuses before it can half-delete a worktree, and for one
already left that way it verifies ownership through `--owner-repo` and prints
the cleanup commands instead of running them (#1491, #1520, #1524). `/flow:auto` refuses to start on
a charting issue, or on an issue whose labels it could not read (#1490).
`/flow:deploy` now checks the served release, without turning a repository that
never configured a release probe into REVIEW (#1497). The Python template from
`/project:init` builds again (#1477, #1478).

**What this release is not, and what is still owed:**

- **Not a tag or a GitHub release.** Like 9.0, this is a version bump on `main`.
  Cutting a tag is a separate operator decision (#1278).
- **Not a complete contract update for `canceled`.** The script emits it, but
  `/flow:auto`'s Step 7a contract block and `docs/scripts.md` still list four
  values. That is recorded in the Nit Store (#864), not fixed here.
- **Not a change to `/flow:merge`'s own call site.** It still passes no admin
  flag. That is the point of #1489: an admin override is the caller's decision.
- **Not the paused evaluation programme:** #1084, #1367 and #1371, and draft
  PR #1393, are unchanged since 9.0.

### v9.0.0 (2026-10-17)

**A major bump, because six changes require action from anyone building on CPP.**
They are listed, each with the action, in the CHANGELOG's *Breaking* block:

- `.claude/hooks.json` is deleted, and CPP no longer claims to mask tool output (#1206).
- `/flow:auto_codex` is retired; use `/codex:auto` (#1017).
- `/flow:auto` commits plan records (`docs/flow-runs/issue-<N>.md`, `.as-read.md`) into your branch (#1080, #1081, #1082, #1320).
- Every CPP pull request must commit a counter-model receipt, enforced in CI (#1452).
- `counter-model-receipt.py write --status ran` requires `--scope` (#1461).
- A receipt write with both `CLAUDE_CODE_SESSION_ID` and `CODEX_THREAD_ID` set must name the implementer (#1453).

**What the counter-model review now records, and how it is measured.** The
reviewer's network fence is measured rather than promised (`CODEX_REVIEW_NETWORK`,
#1450, #1458). The credentials an ordinary `gh`, `git` or `ssh` call would discover
are withdrawn from it, and a credential in the repository's own config is measured
(`local_credentials`, #1459). A read denied mid-review stops a receipt claiming
`full` scope (#1461). A Codex, Qwen Code or OpenCode implementer is derived from
its own session record (#1453, #1454).

**What this release is not, and what is still owed:**

- **Not a live-model test of the Qwen Code and OpenCode lanes.** Their receipt
  derivation is pinned to real harness output captured against a stub endpoint
  (#1454). A live-endpoint capture to diff against is owed (Nit Store #864).
- **Not a check of backtick `path:line` citations.** They stay unchecked by
  ruling (#1460): of 40 measured, none was rot. Only relative markdown links
  are gated, now in CI.
- **Not a backfill of past receipts.** Ten reviewed changes carry none: the
  reviews for issues #1162, #1165 and #1166, and seven PRs listed on #1452.
  They are recorded as known gaps, not reconstructed.
- **Not a security boundary.** The reviewer's withdrawal covers what an ordinary
  call discovers. A file readable by absolute path, or `~/.ssh` for a direct
  `ssh`, is not withdrawn. Containers are not a trust boundary.
- **Not a provider-diversity rule.** "Cross-model" still means a different model
  id, so Codex `gpt-X` reviewing Codex `gpt-Y` passes. Whether it should mean a
  different provider is an open question (Nit Store #864).
- **Not the paused evaluation programme:** #1084, #1367 and #1371, and draft
  PR #1393 behind skillc #288 (itself blocked by skillc #334, also open), are
  still open.
- **Changelog entries for 186 of these PRs are one line each, derived from
  commit titles.** They are not hand-written prose. 13 test-only fixes are
  omitted.

### v8.0.0 (2026-09-15)

**A major bump because it changes how work is ACCEPTED, not what commands
exist.** An instrument without a negative control stops being shippable, and
cross-model review moves from an opt-in command to a default stage. Both change
the contract with anyone building on CPP.

**Three ADRs, and 0008 and 0009 are siblings.**

- [ADR 0008](docs/decisions/0008-instrument-negative-control-bound.md) - before
  you ship an instrument, name the input that makes it report the **other
  verdict**. An instrument that cannot fail is not evidence: a green from a
  blind one and a green from a working one look identical. Bounded so it is
  affordable - the rule is owed where a verdict is consumed by a decision that
  will not independently re-derive it.
- [ADR 0009](docs/decisions/0009-oscillation-control.md) - before you ship a
  two-sided change, name the observation that would **move the setting back**,
  and commit it beside the setting. **Same epistemics, different object:** 0008
  governs instruments, 0009 governs the knobs those instruments are set with.
  If you cannot name one, it is not a decision - it is a preference, and it will
  oscillate.
- [ADR 0007](docs/decisions/0007-counter-model-review.md) - a second model reads
  the branch before the PR exists, by default, stated as a property rather than
  a tool name: *the reviewing model must not be the implementing model.*

**Registered negative controls went from nothing to six.** At the end of
2026-09-14 the `controls/` directory did not exist. The machinery itself landed
the next morning (#924), and by the end of 2026-09-15 six controls were
registered - `check-negative-controls`, `check-negative-fixture-preconditions`,
`check-oscillation`, `check-test-binary-guards`, `secret-scan`,
`shellcheck-gate`. The framework is registered in its own framework, which is
the point: a control battery nothing checks is the defect it exists to find.

> **The rest of this section is a dated snapshot of 2026-09-15, and two of its
> statements were closed by #1036 on 2026-09-20.** The snapshot is kept rather
> than rewritten, because what it records is a repository that could see its own
> accounting defect and say so before it had a fix - and a passage edited to look
> correct would destroy exactly that. What changed:
>
> - `check-oscillation` was added to the census by 967c098 (#1060), so the live
>   non-member named below no longer exists.
> - **the summary line no longer has the defect it is criticised for here.** It
>   now states the RELATION rather than two counts pressed together -
>   `22 registered, 22 of 90 enumerated instruments ... carry a control that
>   discriminates, none registered outside the census; the denominator is 76
>   registrable + 14 external subject(s) with no file under scripts/ for a
>   marker, reachable only by wrapping; discovery reads scripts/* (top-level
>   files only ...)`. A registered control whose gate is absent from the census
>   is NAMED, derived on every run. Reporting it is not yet FAILING on it; that
>   is a separate decision and printing the fact does not pre-empt it.
> - **Every count below is a 2026-09-15 figure, not a current one** (#1272).
>   The registered-control count and the census size have both grown since and
>   keep growing, so no replacement number is written here - it would be the
>   next stale one. Derive them instead: `make negative-controls` prints
>   `NEGATIVE_CONTROL_REGISTERED:` and the enumerated relation, and
>   `make instrument-census-check` reads the census rows, which since #1671 are
>   in [controls/census.md](controls/census.md) and no longer inside
>   [ADR 0008](docs/decisions/0008-instrument-negative-control-bound.md). The
>   CI step list likewise changed: the `hadolint` Dockerfile lint named in the
>   external-binary list below was retired by #943.

**Deliberately not stated as a coverage fraction over the 63-row census, because
the two numbers are counted independently.** Five of the six register against a
row in [ADR 0008](docs/decisions/0008-instrument-negative-control-bound.md)'s
census (kept in [controls/census.md](controls/census.md) since #1671); `check-oscillation` is a **new** instrument that the census does not yet
enumerate, so the registration count is not a subset of the census and "6 of 63"
would be a fraction whose numerator and denominator do not describe the same
set. `secret-scan` also covers only the working-tree half of its row - the CI
step scans git history as well - and its manifest says so. The gate's own
summary line does print `N of 63`; **that line had the same defect** and was
recorded rather than quietly worked around - then fixed under #1036, which is
what the note above describes.

**Two counts, both honest, and neither is the other:** six registered controls,
and 63 enumerated instruments. Of the 63, discovery can currently find a
registration marker only in a top-level `scripts/` file, which is 48 of them -
the other 15 are external binaries and module entry points (`make verify`,
`ruff`, `mypy`, `pytest`, `gitleaks`, `hadolint`, `lib.cicd` x7,
`lib.security` x2). That is a limit of where the scan looks, not a hard ceiling:
`secret-scan` registers a control for `gitleaks` precisely by wrapping it in
`scripts/secret-scan-check.sh`, so a wrapper is the available route for the
other fourteen.

**The six is the gate's own output** (`NEGATIVE_CONTROL_REGISTERED: 6`), not a
file count. A recursive search **under `controls/`** returns **eight** - the two
extras are toy fixtures inside `check-negative-controls`' own test cases - and a
**repository-wide** search returns **nine**, the ninth being an unrelated
prototype manifest under `docs/research/`. Neither file count is the figure, and
both look like an inflated headline.

**Counting the six needs nothing; seeing all six PASS needs the CI
dependencies.** Registration is a discovery count and reports `6` regardless of
whether each control can run. The verdicts are what depend on tooling:
`controls/secret-scan` needs `gitleaks`, which CI stages into the
negative-controls step and a typical developer host does not have, and there it
refuses rather than passing. It is the inverse of the usual trap - load-bearing
where it gates, unrunnable where it was written - so a clone that sees the
refusal is missing a tool, not reading a wrong figure.

That refusal was `UNSIGNALLED` when this was written, which said "the gate
exited like a finding and said nothing that identifies one" - an accusation
about our code for a fact about the machine. Since #1117 it is `UNAVAILABLE`,
and `make verify` consumes the battery locally with `--allow-unavailable`,
which names every unexamined control instead of either failing on it or
counting it as covered. CI still passes bare `--strict`, where a missing tool
means a staging step stopped delivering and is still a red.

**What the counter-model stage measured on its first run.** 16 red cases
proposed, **3 already covered** by the implementer's tests - 13 novel. Taken on
an **adversarial workload**: the change was authored by a session that had spent
that day on this exact defect class, with ADR 0008 merged the previous afternoon
(2026-09-14) and ADR 0009 that same afternoon (2026-09-15), the latter by the
same author. If the two models were agreeing by shared training
corpus rather than reviewing, that is the run where it would have shown. Stated
with the number, because a favourable measurement whose conditions are not
recorded gets discounted later by a reader assuming they were easy.

**A measurement corrected in flight, recorded rather than quietly replaced.**
The harness-strategy research below reports **0 of the last 200 merged PRs** ran
cross-model review, against a positive control of 199/200. Re-derived on
2026-09-15 that is **superseded**: 21 of 200, positive control 197, and the
shape is the finding - **0 of 170 across two months, then 21 of 30 in two days**,
because a wave orchestrator declared the driver in policy. The number moved
because of an intervention by the party doing the measuring, so the thesis is
not "an opt-in stage does not exist" but **"it exists exactly as long as someone
with authority keeps re-imposing it, and that mandate dies with the wave"** -
which is why 8.0 makes the stage a default rather than a command. The research
document is left as written; it was true when written.

**Those are MARKER counts, not execution counts, and the distinction is one of
8.0's own findings.** They count PR bodies containing a heading the run was
instructed to write - so a review that happened under a different heading is
counted as not having happened. PR #1000 is exactly that case, inside the
measured window: two review passes, eleven findings fixed, no marker. The
positive control shows the query works; it cannot detect this class of false
negative. ADR 0007 replaces the marker with a receipt written by the run, which
fixes it going forward; the historical count is not recoverable.

**The reasoning, not marketing.** Why an instrument now needs a red case is a
question with an evidence-based answer, and these are the documents that carry
it:

- [`docs/research/spec-driven-development-2026.html`](docs/research/spec-driven-development-2026.html) -
  the conference-grounded review (AI Dev / AI Native DevCon, AI Engineer World's
  Fair 2026, AIware 2026, GitHub Universe / Microsoft Build) that established
  the position 8.0 implements: the 2026 consensus is *spec-anchored*, not
  spec-as-source; the centre of gravity moved from "spec" to "harness"; and
  **verification outranks generation**.
- [`docs/research/harness-strategy-recommendation-2026-09-14.html`](docs/research/harness-strategy-recommendation-2026-09-14.html) -
  the strategy: keep CPP rather than migrate to a skills framework, bound the
  negative-control discipline so it is affordable, and make the counter-model
  routine.
- [`docs/research/issue-quality-assessment-2026-09-14.html`](docs/research/issue-quality-assessment-2026-09-14.html) -
  the delivery-quality review that set the constraint on how 8.0 was scoped:
  *"adopt the proportional issue contracts already delivered rather than
  building another governance layer."*

### v7.5.0 (2026-09-07)

- **Wave reliability fixes** - `/flow:wave` mailbox watch state is now fused from the live watcher count and its heartbeat stamp so a dead watch can no longer be reported as `armed` (#801); a post-clearance PR pipeline watch (`flow-pr-watch.sh`) classifies a cleared PR's next CI run as green/cancelled/flake/red/timeout instead of leaving it unwatched (#788); delegated driver lanes (`/codex:auto`, `/qwen:auto`, `/gemma:auto`) now judge run success from the payload rather than a misleading `$?`, after the Qwen CLI was found reporting `is_error: false` on a dead endpoint (#798); seven other confidently-wrong `flow-wave-mailbox watch` reports fixed (#792)
- **Driver capability declarations** (#783) - `scripts/flow-driver-capability.sh` declares each delegated driver's scope (general vs. implementation-only) and web access so an orchestrator can check fit before assignment instead of after a worker refuses
- **Wave roster shows who's actually listening** (#778) - `flow-wave-mailbox.sh watch` stamps a heartbeat so the roster can tell an armed watch apart from one that died silently
- **No-bypass gates extended to the delegated drivers** (#784, #775) - the ELI5 plan/necessity approval gate and its delegated-driver equivalent now have no invoker-typed or trailer-based bypass on any of the four drivers

### v7.4.0 (2026-07-18)

- **Top-level commands folded into families + discovery-completeness gate** (#582) - `/project-next` / `/project-lite` became `/project:next` / `/project:lite`; `/dockers`, `/happy-check`, `/load-best-practices`, `/load-mcp-docs` moved into the `cpp` family; a new gate fails CI on any command left outside `.claude/commands/<family>/*.md`, since that path is what both the plugin and Codex-skill generators discover from

### v7.3.0 (2026-07-04)

- **Plugin-marketplace distribution + install-path cutover** (epic #417 Phase B, ADR 0001) - CPP adopted 15 per-family plugins and retired its earlier symlink surface (#477/#478/#479/#480). **Reversed 2026-08-11:** issue #662 / ADR 0005 retires CPP's marketplace lane after version-stamp drift proved unreconcilable; uninstall existing families with `/plugin uninstall <family>@cpp`. The tiered `/cpp:init` + `/cpp:update` symlink surface returned as canonical in #663.
- **Docker MCP runtime retired** (#469, #423) - Second Opinion moved to its own external repo ([cooneycw/mcp-second-opinion](https://github.com/cooneycw/mcp-second-opinion)) consumed via a streamable-http client registration; browser automation moved to the upstream `@playwright/mcp` npx server. CPP ships no containers and `make deploy` is an informative no-op.
- **`/flow:eli5` necessity gate extracted** to the standalone [eli5-gate](https://github.com/cooneycw/eli5-gate) plugin (#443); CPP vendors its canonical core with a drift check.

### v7.2.0 (2026-06-28)

- **`/flow:eli5` + `/flow:auto` approval gate** (#398) - plain-language intent, necessity/staleness verdict, and a plan-approval pause between Analyze and Implement
- **Skill drift/orphan detection in `/cpp:update`** (#395) - curated-list-driven detection and guarded prune of retired/orphaned generated skills
- **Fix:** `drift-detect.sh` no longer reports false Docker/systemd "deployment model conflict" on Docker-only hosts - systemd unit presence now derives from `LoadState`, not `is-active` (#400)

### v7.1.0 (2026-06-07)

- **Skills ecosystem integration** - New `/skills:*` command family wrapping the `npx skills` CLI for discovering, installing, and managing agent skills from [skills.sh](https://skills.sh/)
- Quality vetting in `/skills:find` checks install counts, source reputation, and GitHub stars before recommending

### v6.0.0 (2026-05-31)

- **Breaking change: Docker-only MCP deployment** - Docker with local builds is now the only supported Tier 3 runtime
- **Legacy systemd migration** - `cpp:update` detects legacy MCP systemd units and guides teardown before Docker refresh
- **Status clarity** - `cpp:status` reports `Docker (local build)` and labels remaining systemd units as migration-required legacy state

### v5.2.0 (2026-03-08)

- **C4 diagram QA framework** - `validate_diagram` MCP tool with density scoring, XSS sanitization, WCAG AA contrast checks
- **Multi-diagram C4 generation** - L3 for all containers, L4 for top 3 components per container
- **Density-aware splitting** - `split_diagram` MCP tool auto-splits large diagrams into summary + detail views
- **QA gating in skills** - c4 and pptx skills check warnings after every `generate_diagram`, retry on edge errors, split on overflow
- **Shared theme tokens** - `ThemeTokens` contract for consistent colors across all diagram types
- **c4-manifest.json** - Tracks all generated diagrams with parent-child relationships
- **index.html** - Hierarchical navigation page for all C4 diagrams
- **XSS fix** - HTML-escape all node labels in diagram output
- **WCAG AA fix** - All color palettes meet 4.5:1 minimum contrast ratio
- **496 tests** - Comprehensive test coverage for validation, density, splitting, contrast, and C4 integration

### v5.1.0 (2026-03-07)

- **Woodpecker CI pipeline** - Self-hosted CI with MCP image security gates
- **Runtime smoke tests** - CI brings the MCP stack up in an isolated compose project, checks service health, then tears it down
- **CI verification in flow:auto** - New Step 7/8 polls Woodpecker or GitHub Actions after merge, blocks deploy on failure
- **Consolidated pipeline** - Merged lint/test/typecheck into single validate step (eliminates 2x `uv sync`)
- **Health-based runtime checks** - `docker compose --wait` validates container healthchecks during smoke runs
- **Extended CI polling** - flow:auto timeout increased from 5 to 10 minutes
- **Woodpecker v3 API fix** - Repo ID lookup for correct API path

### v5.0.2 (2026-02-27)

- Nano Banana: Base64 OOM guard, Docker path fallback, validation tightening
- SlideDefinition dataclass for PowerPoint generation
- MCP server drift detection in `/cpp:update`

### v5.0.1 (2026-02-26)

- PPTX QC validation, multi-framework support, AWS gating
- Em dash cleanup across all markdown and documentation

## License

MIT - see [LICENSE](LICENSE)
