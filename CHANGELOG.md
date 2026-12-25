# Changelog

## [Unreleased]

## [17.0.0] - 2026-12-25

Forty-seven merged PRs since v16.1.0 (`v16.1.0..00b819a2`). This is a major
release because default behavior changes: unmeasured `agy` and `codex-cli`
versions, and unknown Claude stream fields, now warn and continue where they
refused before (#2220, #2235), installed Codex skill modes are normalized (#2213), and a CPP checkout
path containing a colon is refused (#2223, #2245). Read the upgrade notes
below before re-pinning.

### Security

- **Also security-relevant, detailed below:** installed Codex skill and helper modes are normalized to `0644`/`0755`, removing group-writable bits (#2213, under Behavior changes), and `claude_run`/`agy_run` source fingerprints are rescoped to checkout-owned state (#2211, #2196, under Fixes; unbound inputs are listed under Known limits).
- **Route all remaining command documents and topic skills through `scripts/cpp-python.sh`** - convert the remaining 38 fenced launches and 13 inline prose launches across 18 command documents (`cicd/*`, `cpp/{init,status}`, `project/init`, `security/{deep,explain,scan}`, `self-improvement/deployment`) and 2 topic skills (`cicd-verification`, `secrets`) to the audited launcher (keeping uv's cache/lock settings with `--uv-env` for `/cpp:init` host-ci, `--system` for its four inline code blocks, and pointing `self-improvement/memory.md` at the `cpp-memory` wrapper); widen `tests/test_command_launcher_doc_scan.py` repo-wide with exact fenced and prose counts and zero exemptions; harden `scripts/cpp-python.sh` TOML root recognition to skip multiline strings and declare its `HOST-SURFACE` entry (PR #2249, #2223).
- **Isolate Python dispatch in `flow-ci-status`, `flow-pr-watch`, and `gh-pr-merge`** - run Hop 1 with `python3 -I -S -` (disabling site initialization so a consumer virtual environment first on `PATH` cannot execute editable `.pth` files or `sitecustomize.py` before CPP dispatch), unconditionally re-exec CPP's `.venv/bin/python -I` on Hop 2 when present, ignore empty/relative `CLAUDE_PLUGIN_ROOT`, and add a repo-wide `scripts/` import-isolation scan (PR #2248, #2245).
- **Audited CPP Python module launcher (`scripts/cpp-python.sh`)** - run CPP modules with `python -P`, pinned `PYTHONPATH`, scrubbed launcher/venv variables, and in-tree `PATH` entries stripped; converts all nine `/secrets:*` commands and `/security:quick` so a consumer `lib/creds.py` or `lib/security.py` cannot intercept secrets or forge a scan pass (PR #2240, #2233).
- **Route all six flow commands through `scripts/cpp-python.sh` (plus `--existing-env`)** - convert all 17 CPP module launches across `/flow:{auto,check,deploy,doctor,finish,merge}` to the audited launcher so a consumer `lib/security.py` or `lib/cicd.py` cannot forge a security pass or `FLOW_CI_HOST: ready`; add `--existing-env` so `/flow:doctor` runs CPP's existing `.venv` without creating or syncing it, and extend the launcher doc scan to `.claude/commands/flow` and inline code spans in prose (PR #2243, #2208).
- **Isolate CPP Python imports in finish gates and CI/CD security steps** - enforce `python -P`, pinned `PYTHONPATH`, and the seven-variable env scrub in `scripts/flow-finish-gate.sh` and `lib/cicd` security/bootstrap steps, auto-upgrading pre-#2148 consumer `.claude/cicd_tasks.yml` security steps on load (PR #2222, #2148).
- **Verify every counter-model receipt identity on both scopes** - enforce implementer and reviewer identity validation across both scopes so unverified or mismatched identities cannot slip through (PR #2210, #2197, #2198).
- **Close schema-1 partial receipt bypass and pin receipt-path traversal** - block partial schema-1 bypasses and symlink/path-traversal escapes when loading counter-model receipts (PR #2201, #2170).
- **Scrub Antigravity session credentials before `/codex:ask` runs `codex exec`** - strip ambient Antigravity credentials in `scripts/codex-child-env.sh` and narrow `/codex:ask` `allowed-tools` (PR #2187, #2187).
- **Enforce checkout containment and `O_NOFOLLOW` writes for `baseline_file`** - prevent symlink escape or out-of-checkout writes in `lib/cicd` (PR #2180, #2149).
- **Harden `delegated-run-check.sh` sealing and isolate `lane-serveability-check.sh`** - add generation-scoped Codex snapshot binding, `flock` serialization, streaming stderr checks, crash-safe staging, and `python3 -I` isolation (PR #2169, #2138).

### Behavior changes

- **Refuse colon-containing CPP checkout paths in `scripts/cpp-python.sh` (#2223)** - a CPP checkout whose path contains `:` is now refused by the launcher (`cpp-python: refused - the CPP checkout path contains a colon ...`, exit 64), because `PYTHONPATH` is colon-separated and a trailing colon left an empty entry that Python reads as the current working directory.
- **Refuse colon-containing `CPP_DIR` in `scripts/flow-finish-gate.sh` (defense in depth, #2245)** - `flow-finish-gate.sh` now refuses any `CPP_DIR` containing `:` by name before `uv` runs, creating no `.venv` under that path (not exploitable through the gate with `uv 0.13.15` as measured because `uv` aborts on `:` while building `PATH` after creating `.venv`; closes that accidental tool-version dependency since Python `-P` with a trailing-colon `PYTHONPATH` puts consumer CWD on `sys.path`).
- **No-`.venv` installs use JSON-subset `.claude/cicd.yml` under `-I -S` (#2245)** - hosts without CPP's `.venv` that previously relied on `pip install --user` (or ambient) PyYAML for YAML `.claude/cicd.yml` records now require the canonical JSON-subset `.claude/cicd.yml` form or CPP's `.venv` (`uv sync` / `/cpp:init`), because `flow-ci-status`, `flow-pr-watch`, and `gh-pr-merge` keep `-I -S` active on the no-`.venv` fallback.
- **Warn instead of refusing on unmeasured `codex-cli` versions in the counter-model facts route** - replace the exact `0.167.1` pin in `scripts/counter-model-receipt.py` with `FACTS_MEASURED_CLI_VERSIONS`, record sibling `cli_version` and non-forgeable `cli_version_measured` fields on 8-key `implementer_evidence` while keeping pre-`#2235` 6-key compatibility strictly for `0.167.1`, emit a single sanitized `COUNTER_MODEL_FACTS_WARNING:` line on stderr after receipt write succeeds, append `; unmeasured codex cli_version=<version>` in `render --required`, and relax the live `real_codex` fixture in `tests/test_codex_review_run.py` to accept any `codex` on `PATH` while keeping all reader/format/provenance and sealed model-projection refusals intact (PR #2244, #2235).
- **Warn instead of refusing on unmeasured `agy` CLI versions and unknown Claude stream fields** - `agy-run` and `claude-run` now emit a single stderr warning (`AGY_RUN_WARNING` / `CLAUDE_RUN_WARNING`) and continue rather than blocking; every `agy-run` packet requires `agy_version` and boolean `agy_version_measured`, and `agy-run.py status` adds `cli.version_measured` while staying `ready` for well-formed unmeasured versions (read-only boundary refusals remain enforced) (PR #2234, #2220).
- **Normalize installed Codex skill and helper permissions to `0644`/`0755`** - `scripts/codex-skill-sync.py` and `lib/host_update/` strip group-writable bits under ambient `umask 0002` so generated and installed skills carry canonical modes (PR #2237, #2213).
- **Bind reviewer CLI version and AGY measured flag into schema-5 counter-model receipts** - add `--reviewer-agy-packet`, `--implementer-agy-packet`, and `--reviewer-claude-packet` to `scripts/counter-model-receipt.py` (`write` and live `validate`), recording `run_packet`, `cli_version`, and AGY `cli_version_measured` with packet/patch verification and `Reviewer CLI:` rendering while keeping all 665+ existing receipts valid (PR #2242, #2230).
- **Bound signal-triggered finish-gate temp cleanup and eliminate CI timeout flakes** - add `CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS` (default `600`, range `1..3600`) to `scripts/flow-finish-gate.sh` to prevent double-`SIGTERM` cleanup aborts, replace quadratic AST walks in `check-negative-fixture-preconditions.py`, and use interruptible polling in `gh-pr-merge-coordination.py` (PR #2241, #2228).
- **Trust an explicit set of live-measured Antigravity CLI versions** - replace single-version `AGY_PINNED_VERSION` with `AGY_MEASURED_VERSIONS` (re-pinned to `1.6.2` after live re-measurement) and expose `cli.measured_versions` in `agy-run.py status --json` (PR #2177, #2175; PR #2214, #2188).
- **Package `/flow:wave` and `/flow:register` for Antigravity** - support both multi-terminal and single-process `--subagents` AGY workers with mailbox peek/ack and lane checks (PR #2168, #2145).
- **Add deterministic pre-review gate (`flow-finish-gate.sh --pre-review`)** - run full deterministic quality gates in `/flow:auto` before spending counter-model review passes (PR #2164, #2164).
- **Cap non-defect review findings and require an independent referee on disputed ratings** - tighten review triage discipline in `/flow:auto` and review docs (PR #2174, #2167).
- **Capture validated fix provenance on closing issues** - record structured provenance when closing issues through `/flow:auto` (PR #2171, #1877).

### Fixes

- **Scope `claude_run` and `agy_run` source fingerprints to checkout-owned state** - concurrent sibling worktree commits, fetches, pushes, or `gc` in a shared `.git` common dir no longer falsely abort native Claude or AGY reviews (PR #2226, #2211; PR #2238, #2196).
- **Preserve live unregistered sibling worktree claims on shared server PIDs** - match AGY and Codex claims by exact conversation/thread ID in `scripts/flow-wave-registry.sh` instead of collapsing them by shared host PID (PR #2232, #2163).
- **Fall back to short private temp roots for merge-coordination Unix sockets** - prevent `AF_UNIX` path-length bind failures under long `$TMPDIR` paths and explain bind failures before lease acquisition (PR #2236, #2209).
- **Size CPP finish-gate scratch reservations from measured peaks and isolate gate Python** - raise CPP defaults to 40 GiB / 6M inodes (consumer defaults unchanged) and run the gate's checkout-identity probe under `python3 -I` (PR #2221, #2192, #2206).
- **Batch `fsync` barriers in `lib/host_update`** - keep staged file descriptors in bounded batches with strict POSIX ordering to eliminate host-update timeouts under CI disk contention (PR #2218, #2052).
- **Suppress false absent-AGY drift in `/cpp:status`** - keep shared-`HOME` ownership checks active without reporting spurious drift when AGY is not installed (PR #2229, #2124).
- **Accept Claude `2.1.356` `rate_limit_event` fields strictly** - keep `claude-run` compatible with Claude CLI `2.1.356` stream frames (PR #2219, #2205).
- **Check Codex login before `ci-shape` qualification** - fail fast on missing Codex login before running the ~10-minute `ci-shape` gate in `scripts/codex-review-run.sh` (PR #2217, #2194).
- **Report final exit status after lease release in merge coordination** - stop masking merge exit codes during lease cleanup (PR #2193, #2051).
- **Fetch default branch ref in generated Woodpecker enrolment jobs** - fix detached PR checkouts that lacked `origin/<default>` metadata (PR #2183, #2183).
- **Preserve `--path` before security subcommands and reject conflicting paths** - fix CLI option ordering and duplicate-path ambiguity in `lib/security` (PR #2184, #1930).
- **Allowlist `counter-model-codex-projection.json` in `ClaudeLinks`** - stop `/cpp:update` from flagging the helper projection file as unmanaged (PR #2182, #2113).
- **Forbid cross-process AGY `send_message` in multi-terminal wave mode** - enforce mailbox-only delivery across distinct AGY server PIDs to prevent conversation split-brain (PR #2181, #2176).
- **Tolerate pure-Python `__pycache__` in managed host-update packages** - stop bytecode caches from triggering false drift errors (PR #2179, #2173).
- **Correct counter-model scope and review disposition telemetry** - fix inaccurate scope/disposition reporting in receipt telemetry (PR #2172, #2166).

### Internal and tests

- **Single-source trusted AGY versions in `lib/agy_run.py`** - prevent stale hardcoded AGY version literals across scripts, tests, and `lib/counter_model/` (PR #2224, #2189).
- **Test and control isolation fixes** - isolate `os.environ` in `lib.cicd` tests (PR #2225, #2212), isolate `gh-pr-merge-coordination` negative control from host state (PR #2216, #2133), create private finish-gate parents under `umask 0002` (PR #2215, #2191), handle disappearing `/proc` entries during cleanup (PR #2199, #2195), replace fixed sleeps with event-driven merge-renewal waits (PR #2203, #2200), isolate deploy-verify timing fixtures (PR #2207, #2204), poll `/proc/<pid>/stat` in copilot exec group-kill tests (PR #2185, #2122), size `Case.git` timeouts from measurement (PR #2178, #2165), and isolate `host_update` fixtures from inherited `GIT_*`/`SECOND_OPINION_URL` (PR #2186, #2186).


### Upgrade notes

1. **Repair pre-existing group-writable `~/.codex/skills` installs (#2213):**
   - **Step 1 (reports only, does not mutate or auto-adopt):** On a host whose legacy `~/.codex/skills` was installed under `umask 0002` (`0664`/`0775`), running `/cpp:update` (or `make host-update-refresh`) stops with **exit 4** (`legacy packages require explicit reviewed migration`) and reports a mode-only mismatch: `unverified legacy permissions/modes differ from the current build (file bytes match); review permissions before adoption` along with the remedy `file bytes match, file or directory permissions differ ... (or re-run scripts/codex-skill-sync.py --install to normalize permissions, then refresh)`.
   - **If file contents also differ:** the exit-4 wording above is the mode-only case. An install made from `v16.1.0` also differs in content, because `v17.0.0` changes several skill bundles (see note 3), so `/cpp:update` may report stale or unverified legacy packages instead. The diagnostic for that mixed case was not measured separately; Step 2 builds the skills from the updated checkout's sources in a private tree, checks that tree, and publishes it, so it does not depend on a previously generated tree.
   - **Step 2 (repairs in place):** Run `python3 scripts/codex-skill-sync.py --install` from the updated CPP checkout to normalize all managed files and directories to canonical `0644`/`0755` inside private `0700` staging before atomic publication (restrictive `0600`/`0700` unmanaged user skills are preserved).
   - **Step 3 (adopts and verifies):** Re-run `/cpp:update` (or `make host-update-refresh`) to adopt the normalized install and confirm the host reports current.
2. **Verify 24 commands with updated `allowed-tools` entries do not trigger a new permission prompt:** After `/cpp:update`, spot-check every command that gained or updated an `allowed-tools` entry in `v17.0.0` (the launcher entries are prefix wildcards, and the launcher's `-c` runs arbitrary Python in CPP's environment - see Known limits - so treat them as a new grant to review, not as unchanged authorization; how the harness matches quoted launcher entries is not measured by tests):
   - **22 commands gained `scripts/cpp-python.sh` entries:**
     - `#2233` (3, `"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh":*`): `/secrets:get`, `/secrets:validate`, `/security:quick`
     - `#2208` (2, `"$CPP_DIR/scripts/cpp-python.sh":*`): `/flow:check`, `/flow:doctor`
     - `#2223` (17, launcher path invoked by each command): `/cicd:check`, `/cicd:container`, `/cicd:health`, `/cicd:infra-discover`, `/cicd:infra-init`, `/cicd:infra-pipeline`, `/cicd:init`, `/cicd:pipeline`, `/cicd:smoke`, `/cicd:verify`, `/cicd:woodpecker`, `/cpp:init`, `/cpp:status`, `/project:init`, `/security:deep`, `/security:explain`, `/security:scan`
   - **2 additional commands updated `allowed-tools` outside the launcher:**
     - `#2187` (narrowed to `codex --version` plus `~/.claude/scripts/codex-child-env.sh --exec-ask:*`): `/codex:ask`
     - `#2230` (gained `python3 ~/.claude/scripts/counter-model-receipt.py:*`): `/agy:code_review`
3. **Codex skill bundle size growth (#2230):** Five Codex skills (`flow-auto`, `flow-check`, `flow-finish`, `flow-merge`, `monthly-create`) now bundle `lib/agy_run.py` (140,742 bytes) and `lib/claude_run.py` (111,544 bytes) - **252,286 bytes (~246 KB)** per skill (~1.20 MB across the five skills; `flow-doctor` and `flow-repair` already carried both) so receipt validation imports the runners' packet validators and measured-version constants directly rather than duplicating them.
4. **Caller `PYTHONPATH` in finish gates (#2148):** `scripts/flow-finish-gate.sh` no longer forwards caller `PYTHONPATH` into CPP's own runner. Existing consumer `.claude/cicd_tasks.yml` security/bootstrap steps are transparently upgraded to `-P` on load without requiring manual regeneration.

### Known limits

- **Flow helper isolation boundaries (#2245):** Out-of-tree `PATH` executables remain trusted (consistent with `#2233`; direct bash `.venv` exec hardening tracked in Nit Store #1957); standalone copies of the three helpers placed inside a consumer checkout containing `lib/cicd/flow.py` match `script.parents` before `CLAUDE_PLUGIN_ROOT` (supported installs use `~/.claude/scripts/` symlinks or Codex-bundled mirrors).
- **Submodule repositories in `agy_run` (#2196; tracked on #2227):** (1) linked sibling worktree submodule gitdirs (`common_dir/worktrees/<B>/modules/`) are not scanned; (2) populated gitlink `.git` file redirection (`vendor/sub/.git`) is not bound; (3) submodule git queries in `_bind_submodule_gitdirs()` do not yet carry a subprocess timeout against a child-planted FIFO.
- **Git reftable backend and sibling history-rewriting operations (#2211; tracked on #2227):** Host verification ran on Git 2.43 (`files` ref backend only), so the reftable root-ref branch is unexercised and root refs outside the fixed list (`BISECT_EXPECTED_REV`, `NOTES_MERGE_PARTIAL`) are not bound under reftable. Concurrent sibling `rebase`, `pull --rebase`, `am`, Git LFS store writes, or shallow-clone deepening remain fail-closed.
- **Counter-model packet loader `O_PATH` and symlinked temp dirs (#2230):** Component-by-component `O_NOFOLLOW` traversal uses `O_PATH | O_DIRECTORY | O_NOFOLLOW` on Linux (allowing readable packets under owner-search-only `0100` ancestors), falls back to `O_RDONLY | O_DIRECTORY | O_NOFOLLOW` where `O_PATH` is absent, and fails closed without `O_NOFOLLOW`. On macOS where `/tmp` symlinks to `/private/tmp`, packet paths passed to `counter-model-receipt.py` must use a physical directory spelling (tracked in Nit Store #1957).
- **Module launcher (`scripts/cpp-python.sh`, #2233/#2208/#2223) and command edges:** `-c` runs arbitrary Python in CPP's isolated environment without inspecting the code (`-m` is restricted to `lib.<name>`); `HOME` and out-of-tree `PATH` entries are trusted; requires `/bin/bash`; colon-containing CPP checkout paths are refused (`exit 64`). TOML root recognition follows multiline strings only at a key's first value (not later array elements or inline tables), `/cpp:init`'s rule checks insert `$CPP_DIR` ahead of the pinned root, and Codex-mirror/`allowed-tools` checks do not read the prose launch inventory (all Nit Store #1957). Antigravity packaged flow skills still emit the older inline isolated form rather than calling `scripts/cpp-python.sh` (still isolated; Nit Store #1957); on a host whose first discovered CPP checkout predates `scripts/cpp-python.sh`, `/flow:finish` and `/flow:deploy` stop with exit 127 instead of running unisolated; at `/flow:auto` Step 7b, any non-1 exit (including launcher refusal `64`) still reads as proceed/review.

### Still open at the tag

- **#2227** *(v17.0.1, fingerprint rework)* - Today: submodule edge cases and reftable/sibling history-rewriting operations in `claude_run`/`agy_run` fingerprints are either refused (false refusals), not bound into the fingerprint, or unexercised, as listed under Known limits; a change to an unbound input is not detected by the fingerprint (shared-module rework planned for `v17.0.1`).
- **#2246** *(`scripts/cpp-memory`)* - Today: invoking `scripts/cpp-memory` from a consumer repository with its own `lib/cpp_memory.py` or hostile `uv`/Python config can still execute consumer code (temporarily exempted in `tests/test_flow_scripts_import_isolation.py` until `#2246` lands).
- **#2247** *(inline `python3 -c` in command documents)* - Today: inline `python3 -c` snippets in command docs (22 lines across 7 documents, including `cpp/status.md:364`) run without `-P`/`-I`, so a consumer file named after a standard-library module (e.g. `json.py` or `pathlib.py` in cwd) can shadow the standard library.
- **#2239** *(unblocked upstream, re-seal pending; planned for `v17.0.1`)* - Today: the counter-model facts route's sealed Codex model projection still stops at `gpt-6.2-sol`, so `gpt-6.3-astra` facts remain refused until the projection is re-sealed from the updated upstream catalog.

## [16.1.0] - 2026-12-19

Eleven delivery PRs since v16.0.0 (`#2118`, `#2119`, `#2121`, `#2126`, `#2132`,
`#2134`, `#2141`, `#2142`, `#2143`, `#2147`, `#2152`; consolidates the untagged
`16.0.1` checkpoint from `#2135`). No required migration for existing consumer
pins: re-run `/cpp:update` (or `make host-update-refresh` from an updated
checkout) to pick up the changed helpers and packaged skills.

- **Upgraders on hosts with `flow-helpers-install.sh` links:** see known
  limitation `#2113` below (`claude-links` reports
  `scripts/counter-model-codex-projection.json` as `unmanaged`, exit `1`).
- **Generated `counter-model-enrolment` consumer pipelines:** existing
  immutable pins are unaffected, but Woodpecker consumers - and GitHub Actions
  consumers whose repositories use a non-conventional default branch or retain
  both `origin/main` and `origin/master` - should keep their existing pin until
  `#2161` lands (`#2147` requires established `refs/remotes/origin/<default>`
  metadata in detached PR checkouts).

### Added

- **Antigravity packaged command skills for `codex` and `flow`** (#2109,
  PRs #2121 and #2152). Promotes `codex-code_review` (#2121) and `codex-ask`,
  `flow-auto`, `flow-start`, `flow-finish`, and `flow-merge` (#2152) to
  `PACKAGED` in `lib/antigravity_commands.py` (41 Option B Antigravity
  packages: 18 topic + 23 command, 55 members), with fresh-shell
  `$FLOW_STATE_FILE` handoffs, mixed-harness identity normalization, and
  non-`main` default-branch support. `flow-wave` and `flow-register` remain
  tracked separately (#2145).
- **Antigravity session identity in flow helpers and counter-model receipts**
  (#2115, PR #2142). `scripts/flow-preflight.py` (`--harness auto` and
  `--harness agy`), `scripts/flow-worktree-claim.sh` (`agy` ancestor process
  walk), `scripts/flow-plan-record.py` (`("agy", agy_conv)` run ownership), and
  `.claude/commands/flow/{auto,finish}.md` (`--implementer-agy-conversation-id`)
  recognise `ANTIGRAVITY_CONVERSATION_ID`.
- **Counter-model review and triage circuit breakers** (#2136, PR #2141).
  - **Shared policy and rubric:** `REVIEW_POLICY` across
    `scripts/codex-review-run.sh` and `lib/{claude,qwen,agy}_run.py` scopes
    standing exclusions strictly to the same trusted principal while keeping
    cross-principal paths mandatory to report, and calibrates
    `CRITICAL`/`HIGH`, `MEDIUM` (1 realistic abnormal precondition), and `LOW`
    (`>=2` abnormal preconditions).
  - **Triage, Pass-2 stop, and deferral bundling:** canonical rules in
    `docs/agents/issue-contract.md` define self-service rejections, mandatory
    second-reviewer routing for injection/traversal/cross-principal-write
    guards, stopping after Pass 2 when zero `CRITICAL`/`HIGH` remain, and
    deferral anti-explosion routing (no GitHub artifacts for `LOW`/rejected,
    out-of-scope review `MEDIUM`s to the Nit Store, at most one issue per file
    or subsystem for follow-up `HIGH`s).
  - **Opt-in delta Pass 2:** `scripts/codex-review-run.sh --since <sha>
    [--prior-findings <file>]` reviews fix commits against an ancestral base on
    a clean, up-to-date branch and caps `CODEX_REVIEW_SCOPE` at `unverified`.
- **`/cpp:init` gains an Antigravity install path and a Copilot capability**
  (#2111, PR #2134). It installs CPP's Antigravity integration; it never runs a
  vendor installer, and when `agy` is absent it shows install guidance.
  - **Probe:** a new probe, `scripts/cpp-harness-probe.py`, detects each
    harness CLI by name on the caller's PATH. Its `classify` subcommand is the
    one verdict grammar that the wizard, the receipt writer and the #1894
    walkthrough all use.
  - **Steps and presets:** new steps `agy-cli`, `agy-status`,
    `copilot-gateway` and `copilot-status`, and presets 8 (Antigravity) and 9
    (Copilot).
  - **Absent harnesses:** an absent `agy` or Copilot gateway is a supported
    install. The receipt writer runs the probe itself before it accepts an
    `absent` claim.
  - **No gateway contact:** `/cpp:init` never contacts a Copilot gateway. It
    records `copilot-status` skipped and points to `/copilot:status`.
  - **Known limitations,** tracked separately: #2116 (Codex/Qwen/Gemma
    absent/declined branches), #2120 / #2128 (probe-grammar and skills-only
    ordering hardening), #2129 (test isolation), #2130 (an invalid existing
    `settings.local.json` is accepted) and #2131 (Step 7's offered status
    steps).

### Fixed

- **Refuse delta (`--since`) review base as `scope=full` merge evidence**
  (#2137, PR #2147). `scripts/counter-model-receipt.py` (`write`, `validate`,
  and `enrolment`) persists `reviewed_artifact.review_delta`, canonical
  `--full-index` `patch_sha256`, `base_sha`, `merge_base`, and `default_ref`,
  and independently verifies default-branch merge-base offline after online
  `prepare-default-ref` preparation (`--fetch` additionally retrieves missing
  refs and objects; wired into `scripts/codex-review-run.sh`,
  `.woodpecker.yml`, and `.claude/commands/flow/{auto,merge}.md`), backed by
  `controls/counter-model-delta-base` while keeping pre-#2137 historical
  receipts readable.
- **Stream-attributed `/codex:ask` model lookup and guarded
  `CLAUDE_PLUGIN_ROOT:+` fallbacks** (#2117, PR #2143). `/codex:ask` uses an
  owned `0700` capture directory under `$HOME/.cache/cpp-codex-ask` and
  `counter-model-receipt.py codex-ask-relay` to resolve the answering model from
  the invocation's `thread.started` rollout (failing closed to
  `model unverified` on reroute contradictions). Inline
  `${CLAUDE_PLUGIN_ROOT:+...}` helper fallbacks are guarded across command
  documents, templates, and scripts, and `scripts/check-driver-parity.py`
  recognises closed conditional fallbacks (`controls/driver-parity`).
- **claude-run accepts `rate_limit_event` frames** (#2105, PR #2118). The
  stream-json parser accepts the frame claude 2.1.322 emits between the
  assistant and result frames, under a strict shape allowlist. Any other text
  or event type is still refused.
- **`cpp-host-update` source git bound sized from measurement** (#2108,
  PR #2119). The private source snapshot's git calls no longer hit a hard 10 s
  limit under load. Measured: 34 of 48 seed refreshes timed out at 10 s under
  2x oversubscription, and 48 of 48 passed with the limit lifted under the same load.
- **An empty or JSON-whitespace-only `~/.gemini/config/mcp_config.json` means
  no MCP configured** (#2112, PR #2126), within the existing 4 MiB read limit. agy creates that 0-byte file on first
  use. `mcp-drift.py --antigravity` no longer reports it as invalid JSON, and a
  CPP merge into it writes at most mode 0600. Known limitation: #2125 (a
  concurrent agy write during a CPP merge).
- **flow-wave mailbox test race** (#2107, PR #2132). The daemon stand-in test
  waits, with a bound, for its child to exec before reading its argv. This
  removes the `['bash'] == ['sleep']` and `[] == ['sleep']` failures on loaded
  runners. The change is test-only.

### Known limitations

- #2113: `cpp-host-update.py refresh` (`claude-links`) reports
  `scripts/counter-model-codex-projection.json` (`100644`) as `unmanaged`
  (exit `1`) on hosts populated by `flow-helpers-install.sh`, while unlinking
  it makes `install-drift.sh` report `MISSING`.
- #2161: generated `counter-model-enrolment` consumer pipelines in
  `lib/cicd/enrolment.py` do not yet invoke `prepare-default-ref --fetch` on
  detached PR checkouts; Woodpecker consumers, and GitHub Actions consumers
  with non-conventional or competing (`origin/main` + `origin/master`) default
  branch refs, should keep their existing pin until #2161 lands.
- #2116: `/cpp:init` Codex, Qwen, and Gemma execution blocks lack executable
  absent/declined CLI branches.
- #2125: a concurrent agy write to `mcp_config.json` during a CPP merge can be
  overwritten (the CPP lock serialises cooperating writers only).
- #2128 / #2120: the probe verdict grammar does not count a marker line written
  without its space, Bash command substitution drops NUL bytes before
  `classify`, name-only Copilot detection reads "configured", and skills-only
  ordering before Step 3c is pending.
- #2129: some harness-probe tests cannot fail for the reason they name.
- #2130: `/cpp:init`'s permission-profile step accepts an existing invalid
  `settings.local.json`.
- #2131: Step 7's offered steps depend on the status rows it observed.

### Follow-ups

- #2124: receipt-driven shared-HOME drift selection for `/cpp:status`
  (narrowed out of #2111).
- #2127: optional Copilot gateway status auto-probe in `/cpp:init` (narrowed
  out of #2111).
- #2133: the `gh-pr-merge-coordination` negative control's `good-held` case
  depends on undeclared host state (reads BAD on a host with a configured
  kyle-lock client).
- #2145: packaging `flow-wave` and `flow-register` for Antigravity.
- #2148, #2149, #2150, #2151: pre-existing follow-ups and edge-case hardenings
  split out during #2109 review.

## [16.0.0] - 2026-12-15

### Required action for finish-gate consumers

1. Install `scripts/gate-tmp.sh` beside `scripts/flow-finish-gate.sh` with
   `/flow:repair` or `cpp-host-update.py refresh`. Only gate mode requires it.
2. If the gate refuses a group- or world-writable `TMPDIR` without the sticky
   bit, point `TMPDIR` at a private `0700` directory or use a sticky `/tmp`.
   Changing `umask` leaves an existing `0775` directory unchanged.
3. Check free space and inodes on the scratch filesystem. With Python 3,
   the gate counts its own budget plus the budgets of your other live gates
   under the same scratch parent. Each gate defaults to 20 GiB
   (`CPP_GATE_TMP_BUDGET_GIB`) and 1,000,000 inodes
   (`CPP_GATE_TMP_INODE_BUDGET`). The gate refuses to start if either runs short.

Thirty-six delivery PRs since v15.1.0 (`#2044`, `#2046`, `#2047`, `#2049`,
`#2050`, `#2053`, `#2054`, `#2058`, `#2059`, `#2069`, `#2070`, `#2074`,
`#2076`, `#2077`, `#2038`, `#2082`, `#2083`, `#2085`, `#2086`, `#2087`,
`#2088`, `#2089`, `#2090`, `#2091`, `#2092`, `#2093`, `#2094`, `#2095`,
`#2096`, `#2098`, `#2099`, `#2100`, `#2101`, `#2102`, `#2103`, `#2104`).

### Added

- **Finish-gate private scratch root and free-space floor** (#2048, PR #2070;
  #2073, PR #2074). In gate mode `flow-finish-gate.sh` creates a private `0700`
  root `<TMPDIR or /tmp>/cgXXX` and exports it as `TMPDIR`, so pytest's
  basetemp (10-19 GB per full `make verify`) and nested child pytests land
  inside it. It removes the root however the gate ends (ok, fail, SIGTERM,
  timeout, or a later gate's sweep when a killed gate's child survived).
  `KEEP_BASETEMP=1` retains the root at that gate's exit. Without `python3` the
  gate runs unmanaged and reports that in its verdict line. CPP's runner hands
  the lock to each step (`CPP_GATE_TMP_LOCK_FD`). New sourced library
  `scripts/gate-tmp.sh` (required in gate mode only; `--enrolment-only` runs
  without it), committed control `controls/gate-tmp`, and isolated scratch
  parents/budgets for nested fixture gates and `MODE=gate` negative controls
  (#2073, PR #2074).
- **Generic counter-model runtime adapter & native Antigravity (AGY) evidence**
  (#1929, #1886, PR #2085). Introduces `lib/counter_model/` (`adapter.py`,
  `claude.py`, `codex.py`, `agy.py`) with verified manifest digests so native
  Antigravity sessions emit receipt-grade `schema: 5` counter-model evidence
  alongside Claude and Codex.
- **Full Antigravity (AGY) host integration** (#2056, PR #2082; #1889 B2b-2a/2b,
  PR #2044, #2077; #1890, PR #2090; #1891, PR #2095; #1892, PR #2089; #1893,
  PR #2099; #1894, PR #2102; #2057, PR #2092). Adds Option B copied command
  and topic skills (`scripts/antigravity-skill-sync.py`, 35 packages including
  `cpp-init` and `cpp-update`), global rules (`scripts/antigravity-global-rules.py`
  for `~/.gemini/config/GEMINI.md` with size-cap and ownership checks),
  key-scoped global MCP merge and drift checks (`~/.gemini/config/mcp_config.json`
  with nonce-backed health), `scripts/install-drift.sh` Option B skill drift
  detection, `/cpp:{init,update,status}` capability planning and install
  receipts, `flow-wave` AGY worker wake support (`watch --peek`), and
  `docs/ANTIGRAVITY_SETUP.md` with an executable bounded walkthrough
  (`tests/test_antigravity_docs_1894.py`).
- **Full Qwen Code host integration & unified 4-harness `cpp:{init,update,status}`**
  (#2078, PR #2093, #2096, #2104). Adds shared command-skill builder
  (`lib/skill_command_builder.py`), Qwen Code skill sync (`scripts/qwen-skill-sync.py`,
  33 packages including `cpp-init` and `cpp-update`), Qwen global rules
  (`scripts/qwen-global-rules.py` for `~/.qwen/QWEN.md`), Qwen key-scoped global
  MCP merge and drift checks (`scripts/qwen-mcp.py` for `~/.qwen/settings.json`),
  Qwen `install-drift.sh` arm, and unified 4-harness `cpp-host-update.py` /
  `cpp-install-receipt.py` / `/cpp:{init,update,status}` across Claude, Codex,
  Antigravity, and Qwen.
- **Cross-model command suites (`/agy:*`, `/copilot:*`, `/qwen:*`, `/claude:*`)**:
  - **Antigravity (`/agy:{ask,code_review,exec,auto,status,help}`)** (#2023,
    PR #2058; #2068, PR #2069; #2071, PR #2083; #2055, PR #2087; #2060,
    PR #2094; #2064, PR #2101). Full command suite backed by `scripts/agy-run.py`
    and `lib/agy_run.py` pinned to `agy 1.5.30`, with allowlisted child
    environment, unconditionally forced `AGY_CLI_DISABLE_AUTO_UPDATE=true`,
    hardened scratch containment, fast not-signed-in refusal, non-echoing
    failure diagnostics, `flow-helpers-install.sh` packaging, and committed
    control `controls/agy-run`.
  - **Copilot (`/copilot:{ask,code_review,exec,auto,status,help}`)** (#2036,
    PR #2038; #2065, PR #2100). Full command suite backed by
    `scripts/copilot-run.py` and `lib/copilot.py` with gateway model evidence,
    status/exec/auto flows, and committed controls `controls/copilot-run` and
    `controls/counter-model-gateway`.
  - **Qwen (`/qwen:{ask,code_review,exec,auto,status,help}`)** (#2045, PR #2088;
    #2062, PR #2091; #2079, PR #2098). Dynamic `/api/tags` model discovery,
    read-only `/qwen:{ask,code_review}`, managed `/qwen:{exec,auto,status,help}`,
    `flow-helpers-install.sh` packaging, and committed control `controls/qwen-run`.
  - **Claude read-only (`/claude:{ask,code_review}`)** (#2061, PR #2103).
    Read-only Claude CLI runner (`scripts/claude-run.py`, `lib/claude_run.py`)
    and `flow-helpers-install.sh` integration so non-Claude harnesses can call
    Claude for second opinions and code review, with committed control
    `controls/claude-run` (note: live `claude 2.1.322` `rate_limit_event`
    handling is tracked in follow-up #2105).
- **Codex wave-worker wake via `codex queue`** (#2072, PR #2076). Host Codex
  wave workers can now be woken from idle sessions via `codex queue` in
  `flow-wave-mailbox.sh`, with updated registration and wave documentation in
  `/flow:register` and `/flow:wave`.

### Changed

- **Tier 6 Qwen default model** (PR #2046). Documents `qwen4-code:latest`
  (built from `qwen4:35b-a3b`, 256k context) as the default model across
  `/qwen:*`, `/cpp:init`, `/cpp:update`, and `/cpp:status`, replacing the
  retired `qwen3.8-code:latest`. Hosts still serving the old tag keep it by
  setting `QWEN_MODEL=qwen3.8-code:latest`.

### Fixed

- **`/cpp:update` side-branch release tag fetch** (#2011, PR #2086). Fetches
  release tags reliably when running `/cpp:update` from side branches.
- **`/flow:repair` merge coordinator installation** (#2021, PR #2053). Installs
  the `gh-pr-merge` coordinator beside the merger.
- **`cpp-host-write` deferred surfaces** (#1939, PR #2050). Deferred surface
  checks now cover descendants and symlink aliases.
- **Test and control reliability and disk cost** (#2041, PR #2047; #2040,
  PR #2049; #2039, PR #2054; #2052, PR #2059). Retired PASS-only real-control
  pytest runs in favor of registration checks, replaced unobserved ordering
  sleeps with transition checks, and moved host-update scratch installs and
  install-fidelity control `HOME` onto `tmpfs` when it fits.

## [15.1.0] - 2026-12-11

### Required action for `/codex:code_review`, `/codex:auto` and their runners

Set `CODEX_HOME` to the directory holding a file-backed Codex login
(`cli_auth_credentials_store = "file"`, a readable, nonempty `auth.json`) and
an existing `sessions/` directory. Both commands now stop before starting Codex
when `CODEX_HOME` is unset; v15.0.0 fell back to `~/.codex` for review and to
Codex's own login discovery for `/codex:auto`.

- `/codex:code_review` reports
  `unavailable (CODEX_HOME is required for the dedicated Codex login)` and
  produces no review result. See the
  [review runner admission checks](https://github.com/cooneycw/claude-power-pack/blob/dbf590f8135a2b8db83dfa84ab0d410404ed255f/scripts/codex-review-run.sh#L290-L299)
  and [login setup](https://github.com/cooneycw/claude-power-pack/blob/dbf590f8135a2b8db83dfa84ab0d410404ed255f/docs/scripts/codex-review-run.md#L47-L50).
- `/codex:auto` stops with
  `STOP: CODEX_HOME is required for the dedicated Codex login` and
  `CODEX_AUTO_EXIT=1` before admitting a prompt. See the
  [implementation runner preflight](https://github.com/cooneycw/claude-power-pack/blob/dbf590f8135a2b8db83dfa84ab0d410404ed255f/scripts/codex-auto-run.sh#L32-L42).

Classified minor by owner decision (2026-12-10) despite #1278's
acceptance-contract rule; consumers must apply the action above.

Four delivery PRs since v15.0.0: two minor changes (#2031 and #2029) and two
patch fixes (#2020 and #2022). The v15.0.0 tag points to the release squash,
so all four commits in the raw tag-to-main log are new deliveries.

### Added

- **Managed Codex runners** (#2024, #2025, PR #2029). `/codex:auto` now uses an
  installed execution runner for both initial and retry runs.
- **Attestable model choices** (#2028, PR #2031). Rollout facts can now attest
  `gpt-6.2-sol` at its listed effort. The writer still accepts the previously
  reviewed reader seals.

### Changed

- **Rollout reader compatibility** (#2019, PR #2020). The receipt writer accepts
  both independently reviewed reader seals for Kyle's metadata repair. The
  authenticated fetch and separate seal checks still apply.
- **Main-merge coordination** (#2021, PR #2022). Service-admitted merges record
  the actual squash commit and return a nonzero status if its main CI fails or
  is canceled. The legacy path still applies when service admission is off.

### Consumer notes

- The review runner uses `env -i`. The implementation runner supplies an
  explicit environment to its child. Both use a private `CODEX_HOME`, a
  filtered config, and a `0400` login copy. The OAuth copy holds the access
  token with the refresh token cleared. Review children inherit only standard
  input, output, and error.
- Codex tool commands can still read same-user credential files. The owner
  accepted the same trust as the Claude session on 2026-12-10. The shipping
  runners do not enforce read isolation for these files in any mode or venue.
  The launcher is parked and [#2033](https://github.com/cooneycw/claude-power-pack/issues/2033)
  is deprioritized.
- The review runner refuses to launch Codex if two or more of the standard
  descriptors are closed (it cannot confirm a valid descriptor listing); a
  single closed standard descriptor runs. Tracked in the Nit Store (CPP #1957).
- `/codex:auto` also requires the explicit file-backed `CODEX_HOME` described
  above. In v15.0.0 it called `codex exec` directly and relied on Codex's login
  discovery when `CODEX_HOME` was unset. The managed runner now stops if it is
  unset.
- The receipt writer gets attestable model IDs and efforts from Kyle's
  digest-pinned projection, which ships beside the writer. Service-admitted
  merges renew and hold the barrier through terminal main CI on the exact
  squash commit.

## [15.0.0] - 2026-12-01

Two new delivery PRs since v14.0.0: one major acceptance-contract change (#2014)
and one optional capability (#2017). The v14.0.0 release squash has the same tree as
the v14.0.0 tag and is excluded from new delivery counts. The required receipt
migrations make this a major release under #1278.

### Breaking and required actions

- **Branch reviews require captures and measured observations** (#2013, PR #2014).
  Every branch-selected `ran` receipt must retain before/after HEAD, tree and
  working-content observations, plus measured scope/network labels. Standalone
  validation retains historical shape compatibility; branch enrolment requires
  the current capture contract. Partial scope requires an explicit reason for
  skipping the required full-review obligation.
  **Required action:** after upgrading, regenerate each in-flight branch receipt
  at HEAD with fresh review-tree capture and measured observations.

- **Detached checkouts require a declared branch** (#2013, PR #2014).
  Gate/enrolment cannot infer a branch identity from detached HEAD and returns
  UNKNOWN without one.
  **Required action:** pass `--branch <name>` to detached gate/enrolment callers,
  including CI invocations.

- **Unverified network requires an explicit disposition** (#2015, PR #2014).
  `network=unverified` requires `review_limitations` or a supported review skip
  reason. A completed full review can retain full scope while recording that
  its network was not probed.
  **Required action:** record `--review-limitation network-unprobed` for such a
  completed full review, or use a supported skip reason when the required review
  obligation is skipped.

### Added and required action when selected

- **Derived facts for Codex implementer receipts** ([provider #2863](https://github.com/cooneycw/kyle/issues/2863), PR #2017).
  The optional `--implementer-facts FILE --head SHA` path validates closed,
  pinned metadata and complete model attribution for the exact reviewed SHA,
  then authenticates with the reviewer's existing session credentials to fetch
  and compare the immutable evidence record. Failed fetches and mismatches
  emit no receipt. Source records remain session-writable.
  **Required action if selecting this path:** retain the complete evidence
  packet, pass the explicit reviewed head, and run the writer from an
  authenticated reviewer session. CI checks shape only; the writer-time fetch is authoritative.

See [counter-model evidence](docs/agents/counter-model-evidence.md) for capture,
review limitations, supported selectors and facts provenance boundaries.

## [14.0.0] - 2026-11-29

Thirty-nine merged PRs on main since the v13.0.1 tag, through #2009.
Under #1278's consumer-action rule: 2 major, 9 minor and 28 patch/documentation/CI
rows. One patch row is the helper-preservation fix already shipped in v13.0.1;
it is retained in the inventory and historical patch notes, not counted as a
new fix. This major release changes CPP-target review and control-verdict acceptance.

### Breaking

- **CPP-target reviews require CI-shape qualification** (#1958, PR #1980).
  The maintained review helper requires a single GOOD result for a clean,
  unchanged committed checkpoint before starting a CPP reviewer. BAD, UNKNOWN,
  missing/duplicate results and a failing command with a GOOD line block review.
  Alternate reviewer workflows must call `codex-review-run.sh --qualify-only`
  first. This changes acceptance for work on CPP itself. Ordinary consumer
  repositories, including Kyle and skillc targets, perform no CPP qualification,
  environment sync, staging or image launch merely because they use flow-auto
  or code_review. CPP's Woodpecker also requires the pinned-image shape step.

- **Control verdicts require completed fixture cleanup** (#1991/#1984,
  PR #2004). The CPP control harness withholds verdict credit when a child
  leaves fixture entries in its inherited, harness-owned TMPDIR. A stderr
  traceback disqualifies an otherwise credited BAD or UNKNOWN answer. Existing
  verdict names remain unchanged, and a legitimate BAD result with completed
  cleanup stays BAD. The boundary does not inspect arbitrary host paths or
  establish process attribution; the documented narrow empty-UV-lock exception
  remains. PR #1995 was superseded and closed unmerged.

### Upgrading

- Authors using the CPP control harness must honour inherited TMPDIR and finish
  fixture cleanup before returning a verdict. Preserve the declared outcome
  instead of relying on a printed finding that precedes failed cleanup. See
  `docs/scripts/check-negative-controls.md` for the credit boundary and limits.

- Refresh installed command documents and their maintained helpers together.
  For CPP contributions, commit the implementation before review and use the
  maintained qualification entry. Local qualification requires non-root Linux,
  uv and a working bootstrap Python; requesting image/root qualification needs
  a supported container backend. Local GOOD does not establish root success.
  See `docs/scripts/ci-shape-check.md` for exact scope and prerequisites.
- `/cpp:update` now refreshes existing Claude links/topics, Codex copies and
  AGY topic copies at one pinned revision, even when the source pull changes
  nothing. Keep its report reader and updater together. Review any explicitly
  named legacy Codex adoption request: approval retains recoverable originals;
  declining preserves them and leaves the affected component non-current.
  Foreign or edited content is preserved. This does not enroll Pi, Qwen or
  Gemma/OpenCode into the shared updater or claim native runtime effectiveness.
- Custom receipt readers should preserve UNKNOWN for historical or malformed
  finding-kind observations. New `counts_by_kind` values measure one selected
  report; they must not be multiplied by review passes or combined with
  cumulative disposition totals.
- Numeric CICD manifest timeouts retain their existing behavior. Opt in to the
  override only with literal `timeout: CPP_GATE_TEST_TIMEOUT`; this is not
  general environment-variable interpolation.

### Added

- A harness-neutral managed-copy core with explicit ownership, installed
  byte/mode verification, bounded locks, preservation/adoption backups and
  per-adapter results; its initial CLI is fixture-only (PR #1908).
- Shared Claude topic, Codex and AGY copy adapters, plus a separate typed backend
  for existing Claude command/helper links tied to a persistent pinned checkout.
  Mixed reports identify each component as copies or links (PRs #1912/#1919).
- Portable deterministic Pi topic packages, read-only snapshot checks, and
  core-backed install/adopt/verify operations. Safe Pi topics can refresh beside
  preserved foreign collisions while the overall row remains non-current
  (PRs #1907/#1910/#1914).
- Portable AGY topic packages and build/check commands over the shared core.
  This is topic delivery; command-derived AGY skills, rules/MCP installation and
  live cpp-update invocation remain separate work (PR #1909).
- CI-shape qualification using real shallow and filtered clones, private HOME,
  symlink TMPDIR, external cwd and staged tools, with separate local and actual
  image/root evidence. Complete selected outcomes and named omissions are
  required; zero execution and INTERNALERROR are refused (PR #1954).
- Selected-report finding-kind counts in new schema-5 receipts and monthly
  review-yield output. Measured clean reports carry zeros; absent historical or
  unparseable observations remain UNKNOWN (PR #1962).
- Optional `flow-plan-record finish --provenance-file FILE` validation of the
  exact captured closing/PR text. Calls without that flag retain their previous
  behavior; required consumer adoption remains separate (PR #1976).

### Fixed

- Refresh installed managed copies when the checkout is already current, retain
  the actual component result across tool calls, and refuse currency when the
  pinned source moves. Legacy migration preserves backups and personal content
  rather than treating a successful pull as a successful update (PR #1922).
- Collect monthly review receipts from one immutable archive instead of making
  a blob request per receipt. Verify tree/blob identity and refuse incomplete,
  unsafe, linked or mismatched receipt data (PR #1968).
- Honor the explicit verify timeout override in CPP's manifest; unset or invalid
  values keep the documented 1800-second fallback, and fixed numeric manifests
  remain unchanged (PR #1971).
- Include conventional `fix:` and `fix!:` titles alongside scoped forms in the
  monthly review-yield report. Capitalized `Fix ...` titles and production
  PR-body provenance recovery remain outside this change (PR #1978).

### CI and contributor reliability

- Reap owned pytest process groups when the CI-shape producer is cancelled,
  retain the interrupted status, and refuse to start another lane after an
  unconfirmed cleanup (PR #1975).
- Route CPP Woodpecker jobs only to agents labelled `host: kyleci` and
  `pool: cpp`; generated consumer pipeline templates are unchanged (PRs #1979/#1989).
- Avoid parity-fixture races with transient untracked probes and support the
  control's owned symlinked TMPDIR (PRs #1921/#1928).
- Make the rich-assertion regression witness deterministic and bound caught
  large-byte diagnostics while preserving exact comparisons, both masks and
  the full independent-transform population (PRs #1966/#1969).
- Join automatic Git maintenance before publishing the shared owned source
  template (PR #1982). Later disposable-control policy disables unnecessary
  default packing while retaining joined forced maintenance (PR #2008).
- Relay verdicts after temporary-fixture cleanup in the AGY install-fidelity
  and host-update-core wrappers (PR #1985). The harness itself now refuses
  verdict credit after fixture-cleanup failure, including the derived-verdict
  and shell forms covered by its owned-TMPDIR/stderr boundary (PR #2004,
  closing #1984/#1991). PR #1995 was superseded unmerged.
- Centralize disposable Git setup for mutation sandboxes and Pi/AGY full-source
  fixtures: disable default packing, keep forced GC synchronous, isolate host
  configuration/routing, and disable signing/hooks with a fixture identity.
  Real-Git Trace2 cases prove zero default packs and forced completion order;
  both maintained CI-shape lists include them (#1997, PR #2007).
- Apply that shared policy to the copy-adapter control, and exercise its actual
  declared invocation with both the production gate and blind anchor. Require
  real forced repacks to finish before GC exits, fail promptly on a completed
  no-repack run, and enrol both subjects in host-adapter and CI-shape coverage
  (#1996, PR #2008).
- Compare exact verify prerequisite sequences and select parsed CI commands by
  content. Legitimate membership changes avoid fixed-count edits; truncation,
  conditional divergence, substitution and reordering remain detectable. The
  tests change; shipped pipeline commands do not (#1998, PR #2001).
- Run the exact required 41-test runner replay alongside validate, with a
  private depth-1 checkout and commit/image-bound evidence. Validate retains
  its full pytest coverage; this moves its separate serial tail (PR #1990).

### Documentation and bounded evidence

- Move incident history from workflow comments, harness prose and census cells
  into indexed on-demand references before trimming duplicates. A preservation
  map retains removed facts; executable source lines, parsed YAML, CLI help and
  census identities remain unchanged (#1999, PR #2009). Full control-output
  comparisons account only for the explicitly listed volatile timings, paths
  and clocks; they do not claim raw byte identity for those diagnostics.

- Publish the owner-approved historical disposition audit of Nit Store #1725,
  retaining all 202 disposition rows and original links. This dated audit does
  not claim its successor store is currently open (PR #1994).

- Correct security and secrets capability claims: deterministic scans do not
  establish semantic security, local dotenv values are plaintext with guarded
  permissions, and provider support follows the implemented paths. This is a
  documentation correction; the command-runtime follow-up remains open
  (PR #1986).
- Record the staged managed-copy design, shared updater contract, Pi plan and
  bounded exception for existing Claude links (PRs #1895/#1898/#1906/#1911).
- Publish owner-reviewed Pi topic install/discovery/undo observations and
  partial B0/B2/B3 research. These are bounded observations, not completed
  rules/MCP integration: B3 remains incomplete and B4 remains separately
  owner-authorized work (PRs #1916/#1974).

## [13.0.1] - 2026-11-26

Fix-only patch from v13.0.0: one user-visible fix (#1913, PR #1915),
backported from c47b5b2b. No other rolling-main changes are included.

### Fixed

- **Preserve personal helper paths during install/update.** Existing regular
  files, directories and other non-symlinks are retained and return a conflict
  instead of being overwritten or receiving nested links. Exclusive creation
  also preserves entries that appear during installation. Init/update use the
  trusted checkout helper, and local bootstrap stops before configuration if
  its installed seam is personal or unverified.

## [13.0.0] - 2026-11-22

Twenty-six merged PRs since v12.0.0 (`3ed25469`), through #1885. Counts by
#1278's consumer-action rule: 12 major, 6 minor, 8 patch. This is a major
release because review producers, workflow callers and delegated parents must
update the contracts and acceptance steps below.

### Breaking

- **Command examples are checked against helper flags** (#1835, PR #1840).
  `make verify` now rejects unsupported options in documented helper calls.
  Delegated Step 3 escalation no longer passes the unsupported `--kind` option.
  The checker covers the documented bounded shell forms; it does not claim a
  complete Bash parser.
- **Review producers ship a matching helper pair and finding format** (#1847,
  PR #1854; #1864, PR #1870). Install `codex-review-run.sh` with the matching
  `counter-model-receipt.py`. The review helper refuses an unavailable or
  malformed finding-kind vocabulary before calling the reviewer. Each finding
  carries a `Kind` from the closed list: correctness, security, edge-case,
  test-adequacy, plan-bookkeeping, simplification. `parse` reports kind counts
  through `COUNTER_MODEL_KIND` lines, including unstated. The receipt helper
  emits its `COUNTER_MODEL_EXIT` footer on stderr. Readers must separate that
  diagnostic stream from stdout results. `CM_PYTHON` selects one interpreter
  executable for the helper calls.
- **`/flow:auto` is seven steps, with proportional Tier 1 handling** (#1850,
  PR #1858; #1857, PR #1868). The former documentation step is retired;
  documentation has its own workflow. Verify CI and optional deployment now
  live in Step 7. Update integrations that name the former step numbers.
  An approved Tier 1 docs-only plan may skip counter-model review with the
  recorded `tier-1-docs-only` reason; this is not a blanket review bypass.
- **Delegated parents run all twelve missing gate/verb rows** (#1811, now closed):
  - Published runs finish their plan records after push/PR, checking drift and
    the published head (PR #1869).
  - Parents capture friction throughout the lifecycle, including before STOP;
    missing capture remains fail-open (PR #1873).
  - Specification context is checked before delegated planning (PR #1879).
  - Ownership, live-driver and stale-base checks precede initial/fix children;
    cleanup releases only the run's own claim (PR #1880).
  - Strict worktree checks run immediately after child returns, before payload
    reads, and before checkpoint/shipping commits. Ignored additions are
    checked before the first checkpoint and shipping commits (PR #1881).
    Leak/ignored-addition status 3 stops; strict statuses 4/5 are reported
    without a clean-main claim. Attribute main edits before reverting them.
  - Parents retain supplemental findings during review and route them after
    the PR/plan finish, before reporting or cleanup. A resolved store receives
    one finding per comment in the returned repository; no store means a
    normal issue; unknown/missing resolution leaves the finding visibly
    unrouted. Children never post to GitHub (PR #1883).
  - Only an explicitly selected, unchanged ancestor checkpoint is declared as
    salvage, after `begin-run` and before approval. Selection defaults empty;
    ordinary history does not imply salvage. The parent owns preservation
    commits and children remain forbidden to commit (PR #1884).
  - Step 6 uses the audited finish wrapper and an enrolled current-artifact
    receipt. Missing/ambiguous verdicts, status mismatches, interruption and
    admission refusal stop; warn/skipped preserve their limited claims.
    The direct runner/lint-test fallback is retired (PR #1885).

### Upgrading

- Update the installed review helper and receipt parser together, including
  copied repair installs and generated bundles. Update review producers to
  emit `Kind`, and consumers to accept kind-count lines and read the exit
  footer from stderr. Set `CM_PYTHON` to one executable when the caller's
  interpreter must be selected explicitly.
- Refresh `/flow:auto` callers to its seven-step sequence. Use the dedicated
  documentation workflow; a Tier 1 docs-only review skip still needs an
  approved plan and its recorded skip reason.
- Refresh the three delegated command documents and their matching helpers
  together. Preserve unknown/not-applicable verdicts as such, STOP on the
  documented blocking verdicts, and repeat independent review when the
  committed implementation artifact changes.
- Correct unsupported flags in local command examples rather than bypassing
  the new documentation/helper check.

### Added

- Reserve `charters/` and mirror `CHARTER.md` into generated Codex skills
  (#1838, PR #1841).
- Support accepting a valid finding as a documented limitation under the
  existing decision authority; this cannot waive an agreed requirement or a
  mandatory failing check (#1846, PR #1852).
- Run cross-model review through the single `codex-review-run.sh` helper,
  retaining scope/network/credential markers and the runtime stream for
  receipt derivation (#1847, PR #1854).
- Add plan-record `start`, `approve --plan` and `finish` run verbs for the
  parent lifecycle (#1849, PR #1856).
- Bind the reviewed head after a change confined to that issue's plan-record
  files, without forcing a new substantive review. Other files and base
  merges remain outside that bounded exception (#1862, PR #1866).
- Add the informational review-yield and escaped-defect report to monthly
  creation, with missing/incomplete evidence reported as UNKNOWN rather than
  silently omitted (#1865, PR #1872).

### Fixed

- Use one shell reader for every documentation/helper flag question, and
  recognize bounded backtick substitutions (#1839, PR #1843; #1842/#1844,
  PR #1845).
- Relay helper STOP lines and state the missing-helper fallback once in the
  parent procedure (#1848, PR #1855).
- Cite driver-parity evidence by unique text instead of stale line numbers
  (#1851, PR #1859).
- Use a printable oscillation commit marker and remove orphaned C4 PNGs so
  API-only checkouts remain byte-exact (#1860, PR #1861).
- Remove duplicate lane-review questions already enforced at plan approval,
  with parity coverage for retained clauses (#1863, PRs #1867/#1874).
- Add pinned history-scan controls for old free-text hash labels versus real
  generated plan metadata, and guide Section B authors to use the existing
  Run-start field (#1871, PR #1878). Scanner rules and exemptions are unchanged.

## [12.0.0] - 2026-11-14

Seven merged pull requests since 11.1.1 (#1826 through #1836). It is a major
version because three of them change what `flow-plan-record.py` accepts in a
project that has adopted a lane file (`.claude/lanes.md`): a plan or a result
written the way 11.1.1 accepted it can now be refused or reported. Each is
listed under Breaking with its pull request; Upgrading says what to do. A
project with no lane file sees no lane change at all. Counts by the #1278
rule: 3 major, 1 minor, 3 patch.

### Breaking

Each of these changes what the plan record accepts or what compliance reports,
and only where `.claude/lanes.md` exists.

1. **Lane answers are matched as whole phrases, from one vocabulary** (#1822,
   PR #1829). `approve` refuses an answer that only starts with one of the
   four (`will testing`, `not applicablewhatever`); `will test - how` and
   `not applicable: reason` are still answers. The delegated drivers
   (`/codex:auto`, `/qwen:auto`, `/gemma:auto`) now offer exactly the four
   answers the helper accepts: `will refuse` is offered, and `needs a
   decision`, which the helper always refused, is gone - settle such a lane
   with the owner before approval.
2. **What a run owes at close is fixed at approval** (#1821, PR #1832).
   `approve` stamps whether the project had a lane file and which lanes were
   owed; `compliance` reads that stamp, never the lane file at close, so
   deleting `.claude/lanes.md` after approval no longer silences
   `LANES NOT DEMONSTRATED`. Demonstration rows count only below this run's
   own `<!-- lanes-demonstrated run=... plan=... -->` line, which the
   compliance note prints, so an earlier run's rows (or another run's, merged
   in from main) no longer satisfy a new run. A run approved by an older
   helper that owes `will test` lanes reads `LANES NOT CHECKED` until it is
   re-approved. Whether a row is true is still not checked.
3. **A lane result is a stated outcome with evidence, and a will-test row
   names its values** (#1823, PR #1833). Rows in
   `docs/flow-runs/issue-<N>.lanes-demonstrated.md` are
   `| <lane> | <result> | <evidence> |`, the result one of `passed`,
   `failed`, `not run` or `refused as expected`; only `passed` or
   `refused as expected` with evidence counts, and `TODO`, `failed`,
   `not run` or a bare `passed` are reported with why. Lanes answered
   `will refuse` now owe their evidence too. `approve` refuses a `will test`
   row that names none of its lane's values from the lane file's `Values`
   column. The `PLAN_COMPLIANCE` verdict line's shape is unchanged.

### Upgrading

- **A project with a lane file (Kyle today):**
  - In each plan, answer every lane with one of `will test`, `will refuse`,
    `not applicable`, `not covered`, and give each `will test` row the
    values it tests, spelled as the lane file lists them (parenthetical
    asides, emphasis and case are ignored), and the ones it does not.
  - Write results as `| <lane> | <result> | <evidence> |` below the marker
    line the compliance note prints; owe a result for `will refuse` lanes
    as well as `will test` ones.
  - A run approved before the upgrade and still open: re-run
    `flow-plan-record.py approve <N>` (the plan is unchanged; the stamp is
    what was missing), then write its rows under the new marker.
  - A one-line waiver (`Lanes: none - <reason>`) still stands alone, never
    under a `### Lanes for this change` heading.
- **A project with no lane file (skillc today):** nothing to do; approval and
  compliance behave exactly as before.
- **A host that runs the finish gate under Kyle coordination:** nothing to
  do. The lease gains a label (Added, below) and its verdicts and exit codes
  are unchanged.

### Added

- The finish gate's Kyle `full-suite` lease says what it is for (#1828, PR
  #1834): `--purpose "cpp finish gate: <owner/repo> <branch> <short-sha>"`,
  plus `--issue N` from an `issue-<N>-...` branch and `--pr N` when it can be
  derived, each left out rather than guessed. A `kyle-lock` exit 10 or 11 with
  no recorded gate status now prints `coordination not granted: no grant
  within <N>s, last state <state>`, the state read from kyle-lock's last
  answer. Verdict and exit code are unchanged.

### Fixed

- The finish gate's Kyle lease no longer names an unrelated PR (#1831, PR
  #1836). It looks the PR up by head branch on origin's host
  (`gh pr list -R <host>/<owner/repo> --head <branch>`) and passes `--pr`
  only when the lookup succeeded and exactly one open, same-repository PR on
  that branch answers; `gh pr view 123` had read branch `123` as PR #123. An
  origin with no host, or naming a port, makes no lookup.
- Reusing a released wave role no longer reactivates its old work (#1804, PR
  #1827, owner ruling 2026-11-14: released means gone). A row released before
  #1222 that kept its file lane, merge observation and overtake count no
  longer hands them, or its issue, to the next session that registers under
  the role. Supplied values still win and a supplied observation starts its
  count at zero; `repo` and role grants are kept, as `release` keeps them.
- The finish gate accepts a `pyvenv.cfg` that records `version_info` as
  `major.minor` (`3.11`), as current uv writes it (#1824, PR #1826): every
  value's minor must agree with every other's and with the probed
  interpreter, full values must still agree in full, and malformed values
  stay invalid. Before, every fresh uv venv on such a host was refused before
  any step ran. `tests/test_runner_target_path.py` no longer hard-codes the
  uv directory on PATH (#1825).

## [11.1.1] - 2026-11-14

### Fixed

- Historical counter-model receipts declaring schema 1 validate by their
  original count and extra-pass reason contract, without changing any
  historical record (#1818, PR #1819). Schema 2 and newer keep current
  escalation rules. Current writer version selection and the enrolment
  gate's independent ruling checks are unchanged. Shape acceptance proves
  neither the producer revision nor historical quota authorization.

## [11.1.0] - 2026-11-14

### Added

- A driver-parity gate derives helper and plan-record verb membership across
  flow and delegated drivers, checks the generated flow-auto mirror, and records
  explicit equivalents and exemptions. Static membership does not establish
  execution order or semantic equivalence (#1816).

### Fixed

- CPP's documented lanes now include toolchain version, clone shape, run
  location, gate target and wave role state, with scoped coverage claims (#1814).
- Wave ruling validation now recognizes colon `RATIFY:` and `OVERRULE:`
  spellings and requires an issue and reason, while retaining unpunctuated
  syntax (#1790).
- Nested uv test environments strip both supported working-directory variable
  spellings, preventing tests from selecting their surrounding checkout (#1791).
- Generated Woodpecker secret scans pin the gitleaks image by digest (#1792).
- Finish-gate startup preserves existing CPP environments and refuses mismatched
  or unverified interpreter evidence instead of silently replacing them (#1793).
- Counter-model receipts reject independence claims based only on one leading
  `claude-` spelling difference, without rewriting measured identities (#1794).
- Generated Woodpecker clone and Trivy images use immutable digests while
  existing `woodpeckerci/plugin-git:2` configurations remain readable (#1795).
- Generated infrastructure workflows restrict GitHub permissions, avoid stored
  checkout credentials, bound runtimes and pin tool images. Pulumi and Bicep
  use their own commands; unsupported providers fail before output (#1798).
- Counter-model enrolment is decided in Python with explicit pass-count,
  escalation-ruling and malformed-receipt checks (#1799).
- Wave re-registration preserves omitted issue/repository identity and requires
  explicit consent before dropping active work during an identity move (#1805).
- Standalone nested finish-gate controls and tests isolate host coordination
  admission without changing operational coordination policy (#1808).
- Delegated Codex, Qwen and Gemma drivers now record approved plans, refuse
  omitted project lanes before delegation, ask the lane review question, and
  report close-time lane evidence using the existing flow plan helper (#1809).

- The bootstrap shell wrapper loads CPP's checker from an external working
  directory (#1803). It still uses ambient `python3` and checks its own CPP
  checkout's bootstrap configuration. Python starts in CPP, preventing caller
  packages from shadowing the checker or its dependencies, and ignores inherited
  Python search paths that could substitute another checker.
- Runner PATH handoffs refuse marked absence to prevent default-directory
  lookup; explicit empty PATH stays present and empty. The launch inventory
  binds metadata to the actual module command, including shell separators
  (#1801).

- Finish/deploy runner steps and probes retain the caller's original PATH
  instead of borrowing CPP's venv executables (#1801). The runner itself keeps
  its selected interpreter. A malformed or forged PATH handoff fails before
  CLI dispatch, without printing its value.
- Flow CI fallback now exits 1 for stalled automation and 2 for unknown or
  not-found results (#1758). Invalid refs stop before provider requests;
  valid-ref wait expiry still wins as exit 5. A backend preset alone cannot
  bypass recorded selection; explicit workers report one scoped selection
  and provider `none` until a lane answers. Canceled/killed stays failure.

- Generated main-app CI enrolment proves the pinned CPP revision belongs to a
  complete official main snapshot before checkout or execution (#1754).
  Fetchable unmerged code can no longer report a false green; missing or
  shallow main remains UNKNOWN (exit 5). Both providers report the pin and
  measured main snapshot. Installer receipt behavior is unchanged.

- Historical negative-control provenance now checks retention by a named main
  reference as well as artifact bytes (#1797). A matching side-branch-only
  anchor is `OFF_MAIN`; missing main or shallow history stays `UNCOMPARED` and
  fails strict verification. PR CI explicitly fetches main before verifying.
  The branch-protection control now uses its actual pre-fix main artifact,
  removing its dependency on the squash-merged feature branch. Calls without
  `--verify-provenance` retain their previous output and exit behavior.

- With `BASHPID` available, the finish gate's exit marker, coordination status
  and temporary-file cleanup belong only to the invocation that installed the
  trap (#1783). A signal reaching a pipeline child before exec no longer
  duplicates the marker. Bash 3.2 retains its previous unguarded behavior.

### Upgrading

- Delegated Codex, Qwen and Gemma runs require every listed project lane to
  be answered before approval and persist issue plan records under
  `docs/flow-runs/` (#1809, PR #1815). Allow those files and the as-read snapshot
  when available; an unresolved snapshot remains explicit and permits the run
  to continue. With an adopted lane file, answer its lanes before delegation
  and report lane evidence at close. A demonstrated record is required only
  when at least one lane is marked `will test`. With no lane file, no lane
  table, lane question or demonstrated record is required.

- Update the CPP gate/verify launchers and regenerate task manifests to adopt
  the PATH handoff (#1801). Target bare `python`, `python3` and console tools
  now resolve on the caller's original PATH; install target dependencies or
  use its own `uv run`. Missing tools do not fall back to CPP's venv. Older
  unmarked launchers retain their existing PATH behavior. With no caller PATH,
  real uv startup is refused; an explicitly empty PATH stays empty.
- `CPP_RUNNER_PYTHON` is reserved and overwritten with the actual runner
  interpreter, including after step env overrides. CPP-owned helper commands
  and their skip probes use its quoted value. Existing hand-written
  `PYTHONPATH=<cpp> python3 -m lib.security` steps remain target-owned: with
  a security YAML and no target PyYAML they return UNKNOWN/exit 2; install
  PyYAML or explicitly migrate that helper invocation. Unknown configuration
  never becomes a skipped or clean scan. Coordination: [kyle#2424](https://github.com/cooneycw/kyle/issues/2424)
  and [skillc#715](https://github.com/cooneycw/skillc/issues/715).
- Consumers of `flow-ci-status.sh` must handle fallback unknown/not-found as
  exit 2, even without `--exit-code` (#1758). Valid-ref expired waits stay 5.
  Internal backend harnesses must set `CPP_FLOW_CI_WORKER=1` with the selector;
  public callers use `--fallback-provider-probes` for explicit probing.

- Wave re-registration now keeps omitted issue/repo values and refuses an
  identity move that would implicitly discard an active lane or merge
  observation (#1762). Exit 1 now includes this refusal: read the diagnostic;
  `--force` only overrides ownership. Restate `--files` and the full observation,
  clear explicitly with empty `--files` / `--clear-pr`, or consent with
  `--allow-work-reset`. Caller and roster show a plain work-change note. Deploy
  only when no running CPP wave depends on the earlier reset behavior.

- From a merged CPP checkout, re-run `/cpp:init`, regenerate both application
  pipelines and review the pin and job diff to adopt main-retention checks
  (#1754). Existing workflows gain no check until regenerated. CI now fetches
  full official CPP main history; an unmerged pin or unavailable history stops
  as UNKNOWN (exit 5), and old main ancestors still run their exact checker.

- With `--verify-provenance`, non-strict negative-control runs still exit 0 on
  unknown or off-main provenance, but now print the named failure summary
  instead of `negative-controls: ok`; add `--strict` when that must block work.
  Repositories whose origin default branch is not `main` now report unknown
  retention (`UNCOMPARED`) and fail strict verification. This policy currently
  supports main only: omit the optional flag to retain discrimination-only
  checks, or keep verification failing until default-branch support is added;
  do not rename an unrelated branch to pretend it is main (#1797).

- The finish gate's counter-model line now reports `escalated: N passes,
  ruled by WHO (FILE)` for a ruled review above three passes (#1765). It now
  fails a selected `ran` receipt with no pass count, a count above three
  without a complete ruling, and any unreadable or non-object receipt file
  anywhere in the receipts directory. The last rule applies on every branch
  until that file is repaired or removed; the diagnostic names it. Before
  moving a consumer's CPP pin, run `python3 <cpp>/scripts/counter-model-receipt.py
  validate --dir docs/measurements/counter-model` in that consumer and repair
  unreadable receipts. Readers of `FLOW_FINISH_GATE_COUNTER_MODEL` must accept
  `escalated:` beside `receipt:` and `skipped:`. Public gate exit codes stay
  unchanged; unenrolled repositories still work without Python.

- Regenerate and review existing infrastructure pipelines by hand with
  `/cicd:infra-pipeline` (#1756); nothing detects stale generated content or
  tells existing consumers to regenerate. GitHub jobs now use contents-only
  permissions, do not persist checkout credentials, and time out after 30
  minutes for plan or 120 minutes for apply. The apply window is deliberately
  loose: interruption can leave a state lock held and resources half-created.
  Woodpecker deadlines remain a project setting. Its tool images move from
  `:latest` to fixed release/index pins, so consumers stop following tool
  releases automatically until they regenerate. Pulumi and Bicep now run their
  own commands; Bicep requires the runtime `AZURE_LOCATION` environment value.
- Infrastructure configs carrying `provider: none` or `provider: cloudformation`
  now fail with a supported-tool diagnostic and write no pipeline files,
  where they previously silently generated Terraform (#1756).

- Regenerate committed Woodpecker pipelines with `/cicd:pipeline` to adopt the
  digest-pinned Trivy and clone-plugin images (#1787). Existing pipelines using
  `woodpeckerci/plugin-git:2` remain readable by required-check derivation and
  doctor; adoption requires regenerating and reviewing the emitted YAML.

- The finish gate now refuses an existing CPP `.venv` on a different Python
  minor (`cpp-runtime-environment-mismatch`) or with unverified interpreter
  evidence (`cpp-runtime-environment-unverified`) instead of letting uv replace
  it (#1768). Stop its users, then run the exact `uv sync --project ... --python
  3.11 --no-python-downloads --extra dev` command printed by the mismatch
  refusal, or explicitly allow the gate to rebuild with
  `FLOW_GATE_REBUILD_CPP_VENV=1`. Broken environments require owner repair.
  Fresh environments still build automatically; CPP's committed pin now makes
  plain `uv sync --extra dev` select Python 3.11 too.

## [11.0.0] - 2026-11-12

The simplification and lanes series (#1673): 56 merged pull requests since
10.2.0 (#1675 through #1785). It is a major version because several outputs
that other repositories read, and several things a caller could run, changed.
Each is listed under Breaking with the pull request that made it; Upgrading
says what to do per consumer.

### Breaking

Each of these changes something a caller reads or runs.

1. **Generated Codex skills are no longer in the repository** (#1679, ADR
   0013). `codex/skills/` holds only its README; the rest is build output.
   Anything that read the tracked tree must build it (`make codex-skills`) or
   install it (`make codex-install`, which runs
   `scripts/codex-skill-sync.py --install` and is now the fidelity
   gate). `codex-skill-sync.py --check` on a tree with nothing generated exits
   3, `NOT GENERATED`.
2. **`python -m lib.cicd resume <run_id>` is removed** (#1773), with
   `resume_run` and `DeterministicRunner.resume`. The command exits 2
   (`invalid choice`), the imports raise. `run --plan`, with its automatic
   resume, and `status` are unchanged.
3. **`/flow:deploy <target>` runs the target named** (#1763). It used to run
   `make deploy` whatever target was asked for, and log the one asked for. A
   caller that passed a target and relied on `make deploy` running now gets
   the target it named.
4. **`FLOW_FINISH_GATE_EXIT` reads 128 for an exit nobody announced** (#1740):
   a gate killed by a signal, or a shell abort. It used to print the status of
   the last completed command, usually 0. Announced exits (0 to 5) and the
   process's own exit status are unchanged.
5. **`flow-ci-status.sh --wait` never exits 0 without a verdict** (#1687). An
   expired wait exits 5 and `unknown` exits 2, where both could exit 0.
   Without `--wait` nothing changes. A script that read exit 0 as "the wait
   ended" must read the verdict line or the new codes.
6. **A worktree claim made from a Codex session names the `codex` process and
   the thread id** (#1745): `CLAIM_PID` and `CLAIM_SESSION` were the tool
   shell's pid and `-`. A process in state `Z` with more than one thread is no
   longer read as dead, and `flow-worktree-sweep.sh` now looks past a claim
   that is stale for a proven reason, where it skipped every locked worktree.
7. **A counter-model receipt can record more than three passes** (#1771), only
   with `--escalated-by`, `--escalation-ref`, `--raised-cap` and
   `--extra-pass-reason`; the receipt then carries an `escalation` object. The
   outer bound is 10. A reader that validates receipts must accept that
   object. The finish gate's handling is not in this release (#1765).
8. **The secret scan reads files with no extension** (#1751): scripts with a
   shebang, and build files such as `Makefile` and `Dockerfile`. Finding
   counts can rise on the first scan after upgrading, and the result says what
   was not examined.
9. **`/codex:code_review` blocks a patch over Codex's input limit** (#1774)
   with a named reason and exit 1. It used to run and be recorded as a review
   that was unavailable.
10. **In a project with `.claude/lanes.md`, plan approval refuses a record
    that does not answer the lanes** (#1744): a `### Lanes for this change`
    table, or one line `Lanes: none - <reason>`. A project with no lane file
    is unchanged.
11. **Recorded paths no longer carry the host account** (#1702). Counter-model
    receipts record a home path with a neutral placeholder, and execution
    evidence records `~/...`. A reader that opened such a path as written
    must expand it. `make host-account-paths-check` fails on a new one.
12. **A Trusted or YOLO permission profile installed before this release is
    reported as `Custom/existing`, unverified** (#1770), because two of its
    deny rules changed. Re-run `/cpp:init`, or edit the two rules (see the
    entry below).
13. **`/flow:deploy` and `/flow:finish` stop when the fallback security scan
    cannot run** (#1760). The scan is looked for in
    `~/Projects/claude-power-pack`, `/opt/claude-power-pack` and
    `~/.claude-power-pack`; with none found, or with a scan that does not
    exit 0 and print `SECURITY_GATE: <gate> PASS`, the flow stops. It used to
    say "skip this step". A host with CPP elsewhere can no longer deploy or
    finish through the fallback without a scan.

Known at release: a gate killed by a signal sent to its whole process group
printed the `FLOW_FINISH_GATE_EXIT=128` line twice, once, in CI; not
reproduced (#1783). A reader of that line should take the last one.

### Upgrading

**Every host, once.** Run `/cpp:update`, then `make codex-install` from the CPP
checkout (it runs `scripts/codex-skill-sync.py --install`; the helper is not on
PATH).
The first links the two new helpers (`lane-file.py`, `monthly-review.py`) and
brings the `/flow:deploy` correction; the second rebuilds the Codex skills,
which no longer come from the checkout. If you use the Trusted or YOLO
profile, re-run `/cpp:init` (Breaking 12).

**kyle** (adoption is tracked in kyle #2348):

- finish gate exit line, Breaking 4: kyle #2359
- worktree claims, Breaking 6: kyle #2361
- receipts above three passes, Breaking 7: kyle #2363
- secret scan, Breaking 8: kyle #2365; three new findings were measured there
- oversized review patch, Breaking 9: kyle #2367
- `/flow:deploy`, Breaking 3: kyle #2369; kyle has about twenty `deploy-*`
  targets
- `lib.cicd resume`, Breaking 2: kyle #2371
- `flow-ci-status.sh --wait`, Breaking 5: nothing in kyle's tree calls it with
  `--wait`; a session's own lock-hold script did, and released a lock on exit
  0 (#1684)
- with coordination admission on, the finish gate now waits a bounded time for
  the lock (`CPP_KYLE_LOCK_WAIT_SECONDS`, default 3600) and fails by name when
  no grant arrives; it used to wait without limit (#1680)
- fallback security scan, Breaking 13: kyle #2381
- `flow-ci-status.sh` now reports a step whose image could not be pulled as
  `precode` (below). Kyle's `core/ci_status.py` is a port pinned to an older
  copy and will keep calling it `code` until it is re-ported
- a lane file is optional; Breaking 10 applies from the day one is committed
  (kyle #2343)

**skillc:**

- generated Codex skills, Breaking 1: skillc #704
- the same eight as kyle: skillc #705 (gate exit line), #706 (claims), #707
  (receipts), #708 (secret scan), #709 (oversized patch), #711
  (`/flow:deploy`), #712 (`resume`), and #713 (fallback security scan)
- `python -m lib.cicd check` now reports `.PHONY` coverage from continued
  declarations too; skillc reads 16 declared and 0 missing where it read 9 and
  8 (#1750). Field names and the exit code are unchanged.

**kyle-candidate:** kyle-candidate #8 (gate exit line), #9 (claims), #10
(receipts), #11 (secret scan), #12 (oversized patch), #13 (`/flow:deploy`),
#14 (`resume`), #15 (fallback security scan).

### Behaviour changes you may notice

- **The `PLAN_COMPLIANCE` line says when a lane the plan promised to test has
  nothing demonstrated** (#1767): `PLAN_COMPLIANCE: agreement, LANES NOT
  DEMONSTRATED (2) - ...`, or `, LANES NOT CHECKED`, on all three verdict
  words. Exit codes are unchanged, and so is every byte of output in a
  project with no lane file, a waived plan, or no `will test` answer. A reader
  that matched the whole line must allow the clause; none was found in kyle,
  skillc or kyle-candidate.
- **A wave role whose owner process has an exited main thread but live worker
  threads is no longer reported stale** (#1691), in the registry and the
  mailbox. Two registry usage lines no longer say a lane is preserved on
  re-register: a re-register with a different issue or repository resets it.
- **A CI step whose image could not be pulled is `precode`, not `code`**
  (#1508): `FLOW_CI_FAILURE_ORIGIN: precode` and a `FLOW_CI_PRECODE_FAILURE`
  line, for exit code 0 with one of two measured Docker daemon messages. No
  exit code, status word or line name changes.
- **`/flow:cleanup` deletes a gone-upstream branch only on proof its tip
  landed** (#1729): the merge helper's own record, or a merged pull request
  whose head is that tip. Everything else is kept and named. The command no
  longer carries `Bash(gh api:*)`, so the preserved-work handoff prompts in a
  session that is not in bypass mode.
- **The finish gate judges the counter-model receipt nearest to HEAD** (#1742),
  where the first in filename order decided.
- **A context-window tag is not part of a model's name** (#1761):
  `model[1m]` and `model` are one model when a receipt asks whether the
  reviewer differs from the implementer. A Codex review run as ephemeral is
  named when no rollout is found.
- **`/project:next` reports a worktree git calls prunable as unexamined**
  (#1676), where it exited 2 with no report. Contract 1.8 to 1.9.
- **`/lane:update` does not record a review over a listing it could not
  read** (#1730).
- **`flow-start-resolve.sh` refuses a pull request number given as an issue**
  (#1735); `flow-plan-record.py compliance` leaves the index as it found it,
  and `approve` names the plan lines it cannot parse.

- **The secret scan CPP generates is documented for what it is.** It catches
  accidents; it is not a control against a change that wants to hide a leak.
  The change under scan can excuse its own finding three ways (an in-tree
  config, a `.gitleaksignore`, an inline `gitleaks:allow`), and on a
  same-repository pull request the pipeline file is the change's own too.
  `docs/skills/woodpecker-ci.md` says so, names the control that does the job
  (review of four paths, enforced by the provider where it can be), and gives
  a baseline procedure for adopting the scan in a repository with findings
  already in its history, including why the raw report must not be committed. Taking the scanner's config from the base branch
  was designed, measured and not built;
  `docs/measurements/gitleaks-self-allowlist-2026-11.md` records why.
  Nothing generated changes. The same document's example step no longer
  shows `--verbose`, which prints matched values (#1712).
- **`/flow:deploy <target>` now runs the target you name.** With a CPP
  checkout on the host, `/flow:deploy deploy-staging` validated
  `deploy-staging`, then ran the deterministic runner's deploy plan, whose
  last step is the literal `make deploy`, and logged `deploy-staging`: ask for
  one target, deploy another. The runner path is now taken only when the
  target is exactly `deploy` (or none is given); any other target runs the
  deploy security gate and then `make <target>`. `/flow:deploy` with no
  argument, and every `/flow:auto` run, behave as before: `/flow:auto` runs
  `make deploy` itself and never passes a target. A non-default target no
  longer gets the runner's bootstrap check or its execution record. On a host
  whose CPP checkout is not at `~/Projects/claude-power-pack`, a non-default
  target's security gate cannot find CPP and the document says to skip it
  (#1760). The deploy log's status column now carries the deployment's own
  exit status. And `/flow:auto` no longer treats a successful
  `/flow:deploy deploy-staging` (or any other `deploy-*` target) as a
  deployment of `deploy`: its already-deployed check matched the log's target
  column loosely, which was accidentally right while every target ran
  `make deploy` and would have skipped the real deploy once it did not
  (#1759).
- **A newly scaffolded Makefile no longer has a `deploy` target that does
  nothing and reports success.** The templates, `Makefile.example` and the
  inline generator shipped a `deploy` whose recipe only printed a TODO; it
  exited 0, and `/flow:deploy` and `/flow:auto` recorded a deployment. The
  block is now commented out with its instructions, and `deploy` is out of
  `.PHONY`, so `/flow:deploy` stops with "No 'deploy' target in Makefile" and
  `/flow:auto` skips its deploy step until you write one. Run by hand,
  `make deploy` fails with "No rule to make target", unless the project has a
  file or directory named `deploy`, where make itself answers "up to date";
  neither flow gets that far, because both test for a deploy rule first and
  `/flow:deploy` runs only the target it is given (#1759). **A Makefile you
  already generated is not rewritten: if it still has the TODO target, it
  still reports a successful deployment of nothing until you edit it.**
  Nothing tells an existing project to regenerate (#1712).
- **Generated infrastructure workflows pin `actions/checkout` to the same
  commit as every other generated workflow**, not the moving `@v4`.
  Regenerate to get it (#1712).
- **`/codex:code_review` blocks a patch that is too large for Codex, where it
  used to record "reviewer unavailable".** Codex refuses input over 1,048,576
  characters; the run used to exit 1 with no findings and be recorded as a
  skipped review, which the finish gate accepts. The patch is now measured
  first, in bytes, against that limit less a margin for the prompt. Over it,
  at every scope, the run stops with `CODEX_REVIEW: blocked (patch too large
  ...)`, exit 1, before any model call. **A change of about 1 MB or more that
  used to pass with a skipped review now stops, and a person decides:** split
  the change, or commit separately the bulk that needs no review. Having the
  reviewer read such a change from the repository is not built (recorded in
  the Nit Store, #1725). Also:
  the scope probe no longer reads `unverified` under `pipefail` in a large
  checkout, the temporary-file templates end in their `X` run, and a dangling
  or unsearchable `.claude/lanes.md` is reported as unreadable, not treated
  as absent (#1714).
- **The flow documents say what to do when a project's gate needs the pushed
  head.** `/flow:auto` Step 6 and `/flow:finish` still run the gate before the
  push. When a project's own gate clones the ref under test from the remote,
  the first gate run on an unpushed commit was red; both documents now say to
  commit and push the branch first (that opens no pull request), then gate. No helper
  changed (#1706).
- **A plan that changes an output names who reads it, and the review judges
  the tests, not only their presence.** When a change alters a response shape,
  file format, status line, exit code or record field, the plan adds a
  `Reader:` row per reader to the lanes table and says whether a test feeds the
  reader the writer's real output; a hand-written copy of the other side is not
  evidence. `/codex:code_review` now also reports a reader the plan does not
  name, and a lane or reader test that uses a stand-in where the real thing
  could be used or that could not fail. The reader rows apply with or without a
  lane file. See `docs/agents/changed-output-readers.md` (#1697).
- **The secret scan now reads scripts and build files with no extension, so
  finding counts can go up.** A file with no suffix that starts with `#!`, and
  `Makefile`, `GNUmakefile`, `makefile`, `Dockerfile`, `Containerfile` and
  `Dockerfile.<x>`, were never opened before. Files the scan already read are
  selected and reported exactly as they were. Binary files, files over 1 MB,
  symlinks and non-regular files in the new group are left unread, and the
  scan says how many extensionless files it did not read on a new `NOT READ:`
  line (`unexamined` in `--json`). The `SECURITY_GATE` line keeps its shape;
  only `secrets-scanned=` rises. A Makefile's `PASSWORD=$(VAR)` lines are
  reported like any other assignment: declare them with a path suppression in
  `.claude/security.yml`, which can be added before upgrading (#1737).
- **Two `/cpp:init` deny rules now match the commands they name.** In the
  Trusted and YOLO permission profiles, `Bash(dd if=:*)` matched only `dd if=`
  followed by a space, so `dd if=/dev/zero ...` was not denied, and
  `Bash(mkfs:*)` did not match `mkfs.ext4`. They are now `Bash(dd if=*)` and
  `Bash(mkfs*)`. If you installed either profile, re-run `/cpp:init` or edit
  the two rules in your settings. The wizard also now says a deny rule is not
  a boundary: the same program run another way is not matched (#1716).
- **A defect now says where it came from.** A defect report carries an
  `Origin:` line - the issue or pull request that delivered the behaviour that
  broke, `never worked`, or `not traced - <what was tried>` - and the pull
  request that fixes it adds `Missed because:` with one of seven fixed reasons.
  The lists are written once, in `docs/agents/closing-report-contract.md`,
  with the one `gh` search that reads them back. `/github:issue-create` asks
  for the origin on its bug path, the bug form has an optional Origin field,
  and `/project:init` now installs a bug form in a new repository (it
  installed no issue templates before). Nothing checks the answer; `not
  traced` is allowed and silence is not (#1697).
- **The ignored-additions guard now names its own remedy.** When
  `check-ignored-additions.sh` reports files the quality gate itself wrote
  (kyle's `dashboard-runs/`, skillc's `reports/`), its message says to declare
  the directory in `.claude/gate-scratch.txt`. One added stderr line; exit
  codes and markers are unchanged (#1706).
- **`codex-skill-sync.py --install` publishes exactly what it checked, and
  says more about where.** It no longer copies `__pycache__` from a named tree
  (`--write --install`, `--output-root DIR --install`); a bare `--install`
  never did. Its "skill(s) in sync" line names the real output root when that
  is outside the checkout, which includes the private build a bare `--install`
  checks; the in-checkout line is unchanged. When `CODEX_HOME` points somewhere
  other than `~/.codex` it prints one stderr `NOTE` that the install wrote
  `~/.codex/skills` and did not use it. A command description over the
  150-character cap now fails the tests unless it has a recorded exemption
  (#1715).
- **The secret scanner is unchanged, and its false positives are now a
  documented declaration.** Test passwords, sentinels and shell substitutions
  such as `pg_password="$(generate_secret)"` are still reported as
  `HARDCODED_PASSWORD`: a pattern cannot tell a harmless one from a real one.
  `lib/security/README.md` shows the two declarations a repository makes in
  `.claude/security.yml`, a path suppression and an exact-value `secret:` pin,
  with the risk of each. An in-scanner exemption for shell substitutions was
  built, failed two reviews on five bypasses and was withdrawn; the README
  lists them. Also corrected: assignment-pattern findings DO carry their value
  and can be pinned with `secret:` (#1717).
- **A project can list its lanes, and plans then say which ones they tested.**
  A lane is a route one behaviour travels: main checkout or linked worktree,
  dev or prod, small fixture or real-size data. With a `.claude/lanes.md`, the
  `/flow:eli5` plan answers every listed lane (will test, will refuse, not
  applicable, not covered), the closing report shows the same rows with
  results, and `/codex:code_review` hands the reviewer the list and asks for a
  lane the plan omits (#1695). `/lane:create` drafts the file from a survey
  checklist and `/lane:update` reviews it; `/project:init` creates it for a new
  project. The plan step also relays a notice when the list was last reviewed
  more than 60 days ago or cannot be dated (`lane-file.py age`). That notice
  never stops a plan. A project with no lane file is asked nothing, and no
  existing output changed (#1696). See `docs/agents/lanes.md`.
- **`/project:next` now carries a `Monthly review` line, and there are two new
  commands.** `/monthly:create` scans the repository (Nit Store, `evergreen`
  issues, this host's friction log, `follow-up` issues with a `Due:` date) and
  writes one `Monthly review: YYYY-MM` issue; `/monthly:review` works it.
  `/project:next` reports open, done, none or unknown in every mode and in
  `cpp_extensions.monthly_review`; nothing existing changed shape and no rank
  moved. There is no scheduler: the report is the prompt. `/project:init`
  creates a new project's first review (#1703).
- **This repository's Nit Store is found by title, not by number.**
  `nit-store-resolve.sh` no longer maps claude-power-pack to #864; it answers
  the one open issue titled exactly `Nit Store`, so the store can roll over
  monthly with no code change (`docs/agents/nit-store-rollover.md`). Two open
  stores answer `unknown` and nothing is posted. `maintain-loop-indicator.py
  --capture` reads the resolved store; pass `--nit-store 864` to read the old
  one (#1673).
- **Upgrading across 10.2.0: record your CI provider before the next merge.**
  Since 10.2.0 `gh-pr-merge.sh` (exit 13) and `flow-ci-status.sh` (exit 2) stop
  when a project has no `pipeline.providers` in `.claude/cicd.yml`. Record it
  once with `python -m lib.cicd pipeline --path <project> --providers NAME[,NAME] --record`
  and commit the file. Where the project git-ignores `.claude/`, record it in
  the MAIN checkout: a linked worktree with no record of its own now reads the
  main checkout's untracked record, so it no longer has to be repeated per
  worktree. A tracked record is never borrowed. The SessionStart hook and
  `/cpp:update` now name a project with no record before a merge is attempted
  (`ci-provider-advisory.sh`; suppress the hook line with
  `CPP_HOOK_SKIP_CI_PROVIDER=1`) (#1677).

### Added

- A word budget for every command document, checked by
  `make command-docs-budget-check`; `flow/auto.md` went from 20,867 to 10,402
  words, with the removed text in `docs/reference/flow-auto-rationale.md`
  (#1681).
- `check-negative-controls.py --verify-provenance` runs in `make verify` and
  on pull requests, counts what it compared, and has its own word for "could
  not look" (#1757, #1736).

### Fixed

- The finish gate's fallback lane reads a failed test id up to its reason
  separator, so a parametrised name with a space is one failure (#1753).
- `flow-ci-status.sh` fallback path: a multi-line step error is one step, a
  stall answer from an earlier poll is not printed beside a later success, and
  stderr from a successful protection read is not a check name (#1766).
- `worktree-remove.sh` no longer honours an inherited `CDPATH`, and its
  `--help` prints its own header (#1734).

### Changed, with no change to output

- The gate path lost unreferenced code and repeated shell paths; no verdict
  line, exit code, marker or runner field changed (#1722, #1733).
- The instrument census moved from ADR 0008 to `controls/census.md`. A
  repository that keeps its census in its decision record resolves as before
  (#1683).
- `docs/scripts.md` is a one-line-per-script index; each script's history is
  in its own file under `docs/scripts/` (#1688).
- The wave helpers' comments, help text and documents say what the code does;
  two wrong statements in `flow/wave.md` and `flow/register.md` are corrected
  (#1776).

### Documentation and records

- Kyle's role-receipt adapter as a worked example of the completion contract
  (#1675).
- The disposition of all 736 comments on the previous Nit Store (#1721).

### Tests

- The two tests that run the real gate use an owned copy of the checkout, so
  a suite run no longer rebuilds the environment it runs from (#1764).
- A stand-in for curl reads the header it is piped (#1777); a pid marker is
  waited for by content, not by existence (#1686).
- Every refusal in the merge and cleanup helpers has a test that the script
  stopped there (#1775), and the claim helper and the guard's leak verdict
  have registered controls (#1781).
- Gate tests build the gate's environment by allowlist, so a knob set where
  the suite runs no longer reaches the gate under test (#1782).

## [10.2.0] - 2026-11-09

Independent host-install capabilities, explicit project CI providers, guarded
consumer workflows, and recoverable wave completion. This section covers 37
merged PRs since annotated v10.1.0 (`626a96d9..f34b9ec0`). The project-init
feature in #1623 was fully reverted by #1625 and contributes no net feature.

### Behaviour changes you may notice

- **AWS Actions deployments need an IAM trust migration before regeneration.**
  The OIDC subject changes from `repo:O/R:ref:refs/heads/main` to
  `repo:O/R:environment:production`. Update the exact IAM subject and restrict
  the GitHub production environment to main. Review/regenerate required checks
  to include `secret-scan`. CI queues are isolated by commit SHA; the dedicated
  production deploy group does not cancel the active deployment, and only the
  newest pending deployment is retained. Deployments that write tags/releases
  need an explicit dedicated-job permission grant (#1663).
- **Deployment targets cannot run as ordinary CI or smoke work.** Both generated
  providers reserve `deploy` for the dedicated main-push stage. Remove it from
  `pipeline.branches.pr` and put it in `pipeline.branches.main`; select a separate
  non-deploy `pipeline.woodpecker.smoke_target` when runtime smoke is enabled.
  Branch and enabled smoke targets must match `[A-Za-z][A-Za-z0-9_-]*`: split
  compound entries and rename targets containing paths, dots, options or variable
  syntax. Main-only application work is retained; deploy-only main adds no
  unconfigured lint/test targets. Woodpecker has no Actions-style serialized
  concurrency group (#1665).
- **New main-app pipelines enforce pinned counter-model enrolment.** Update CPP,
  refresh its install receipt, regenerate the pipeline and review its immutable
  CPP pin. Same-repository PRs need a valid counter-model receipt; known forks
  warn, while missing identity/pins and bootstrap failures stay UNKNOWN/retry.
  Infrastructure-only templates are excluded. Both schema-1 and schema-2 install
  receipts can supply the validated pin (#1659, #1666).
- **Host setup selects capabilities rather than forcing a cumulative tier.**
  Choose independent capabilities in `/cpp:init`; the seven historical tiers
  remain presets. Custom Codex + Gemma selects commands, required scripts and
  their local seam without CI/CD or Claude MCP setup. New schema-2 install
  receipts bind requested/resolved selections to permitted observed outcomes;
  schema-1 records remain readable. Unreadable selection stays unknown, and
  selecting a component is not proof it installed successfully (#1666, #1642).
- **Project setup owns build and CI generation.** `/cpp:init` no longer offers a
  generic project Makefile or generates project CI. Use `/project:init` for a new
  project or `/cicd:init` for an existing repository. Record `pipeline.providers`
  explicitly; a missing choice is UNKNOWN and stops generation/flow dispatch.
  Historical scalar provider records still read. Generated local protection
  does not authorize applying remote GitHub protection (#1645, #1655, #1639,
  #1646, #1653).
- **App-bound protection declarations need explicit intent.** Set a positive
  `checks[].app_id`, or `-1` for any app; null/omitted IDs refuse before apply.
  Required app identity and the immutable head now survive merge waits. Legacy
  name-only contexts remain unbound; status-only app-bound providers can still
  be refused because app authentication is bounded to check runs (#1661).
- **Wave completion requires shared receipts and finite deadlines.** Establish a
  coordinator-visible filesystem store or configured provider-neutral adapter,
  assignment IDs/generations and bounded rework/merge assignments. Arrange the
  coordinator's wake/deadline checks: the helper is not a scheduler. Mail is a
  shortcut; absent or unreadable completion evidence remains unknown (#1660).
- **Helper prerequisites and WIP handoffs are explicit.** Put Bash 4.4+ first on
  PATH (`brew install bash` on macOS); Git 2.36+ is specifically required for
  partial worktree-removal verification. Deliberately preserved pushed work
  needs an issue-visible, read-back branch/tip/provenance handoff (#1630, #1637,
  #1640).

### Added

- Recorded Actions/Woodpecker provider lanes, Actions PR watching, classic and
  ruleset required checks, matrix-aware local protection, and bounded doctor
  reports for provider/files/checks/host consistency (#1606, #1646, #1653, #1654).
- Hardened consumer main-app Actions rendering and maintained templates:
  immutable action commits, a fixed uv version, read-only defaults, credential-free checkouts,
  job timeouts, a redacted full-history secret scan and guarded production
  deployment. CPP-owned and infrastructure workflows are outside this change
  (#1663).
- Independent host capability snapshots and install receipts, with missing,
  stale, failed, deferred and unknown evidence kept distinct from success
  (#1642, #1645, #1651, #1666).
- Project-next always offers a bounded recommendation and reports per-issue
  delivery evidence and resolved cross-repository blockers (#1627).
- Opt-in coordination-service callers; admission remains OFF unless the owner
  explicitly enables the joint rollout (#1631).

### Fixed

- Keep Woodpecker server/token credentials paired with their source, and pass
  merge-queue bearer headers through stdin instead of curl arguments (#1648,
  #1657).
- Preserve Makefile entries and symlinks during project generation; stop on
  generation failure instead of reporting an empty successful result (#1652).
- Share MCP registration per client, honor `SECOND_OPINION_URL` for Codex, and
  retain per-run outcomes and cleanup. Host-install completion now follows the
  observed host-record write rather than retired project generators (#1647,
  #1651).
- Bind required-check observations to the exact head and app; a superseded red
  attempt can yield to a successful rerun, while genuine red/pending duplicates
  remain conservative. Keep unreadable evidence distinct from absent checks
  (#1661).
- Keep interrupted pytest populations failed after filtered retries, and finish
  drift reports without treating unavailable Docker checks as assessed (#1634,
  #1632).
- Release Linux zombie-owned worktree claims and wave roles, name the conditional
  Git floor, and expose unparsed ADR coverage instead of a false clean report
  (#1635, #1637, #1636).
- Install the spec-to-issues converter and project-next entry point with their
  required helper/library context; recognize supported Codex custom-exec HEAD
  probes and skip only proven zero-usage synthetic Claude harness records in
  counter-model evidence (#1620, #1638, #1633, #1616).
- Serialize live control-file tracking scans with deliberate probe writers, and
  keep the permission census hook parseable on stock macOS Bash 3.2 (#1643,
  #1630).

### Documentation

- Record the per-project provider/host-capability architecture and implementation
  plan, and correct README claims about the actual v10.1.0 tag, provider lanes,
  setup boundaries, verification and wave receipt/deadline protocol (#1613,
  #1662).

## [10.1.0] - 2026-10-28

35 commits since 10.0.0 (`b318a14b..cacc4564`; fix 20, feat 6,
unprefixed 6, chore 1, test 1, docs 1). **MINOR by explicit owner ruling:**
"CPP didn't augment anything new. if anything, v10.1". This supersedes
#1278's consumer-action-to-MAJOR rule for this release. Required actions are
listed prominently below because the version number does not signal them.

### Behaviour changes you may notice

- **Silent test success now warns** (#1576; PR #1588). Upgrade the runner and
  declare `steps.<name>.silent_success: "<nonempty explanation>"` per intentional
  quiet command, or emit a recognized summary. Empty/whitespace-only unparsed
  test output is UNKNOWN; finish changes `ok`/0 to `warn`/3. Recognized summaries
  take precedence; failures and nonempty unparsed output cannot be waived.
  Older runners ignore the key. CPP's pytest command needs no opt-in.
- **New counter-model receipts use schema 5** (#1557, #1580, #1584, #1600;
  PRs #1558, #1581, #1597, #1601). Commit a clean implementation checkpoint;
  give diff-only reviewers exact canonical `review-patch` output on stdin, or
  have a full-scope reviewer itself execute exactly `git rev-parse HEAD` with
  a successful runtime result. Emit an unfenced current `## Findings` report.
  Native Codex nonempty unframed stdin is now accepted only on exact byte
  equality; other inputs retain explicit framing. Use independent runtime
  evidence adapters, keep original evidence and a reviewer model distinct from
  every implementer. Historical schemas 1-4 remain valid without migration.
  Binding proves the recorded artifact, not review thoroughness or later coverage.
- **CPP needs installed Python 3.11** (#1571; PRs #1575, #1579, #1582).
  Gate execution uses `uv run --python 3.11 --no-python-downloads`. Repair named
  gh/uv/Git-identity/selected-engine preflight gaps before gated work; missing,
  unsupported and unknown are distinct. Target-project Python policy stays
  separate; init may perform authorized repair. Doctor and flow/allowlist help
  explain the prerequisites and permission choices.
- **Codex bundled helpers need the actual skill directory** (#1542; PR #1546).
  Regenerate/install updated bundles; set/substitute absolute `CPP_SKILL_DIR`
  per invocation. Unset paths fail closed; never run the target project's decoy.
- **Guarded merge and finish contracts stop explicitly** (#1543, #1547;
  PRs #1545, #1548). Repair a missing `gh-pr-merge.sh` (exit 12); raw merge is
  no fallback. Optional `--match-head-commit <40hex>` stops exit 11 on head
  change; reverify rather than retry stale evidence. No `FLOW_FINISH_GATE:`
  verdict means did not run: STOP, never infer skipped from shell/usage errors.
- **Init profiles require deliberate choices** (#1586; PRs #1589, #1592,
  #1594). Standard's GitHub issue/PR read categories allow list/view only.
  Trusted prompts for destructive forms, **every push and every `gh api`**,
  including ordinary pushes and read API calls. Explicit opt-in YOLO keeps
  the former broad policy and inherited denies; Standard stays recommended.
  Existing settings are not automatically migrated. Tier 4/5 inherit the chooser;
  summary reports declared preset/counts, not effective native permissions.
  Missing/malformed/custom/unavailable data is unverified. Custom GitHub choice
  adds PR create/merge only, not issue writes. Patterns are not a security boundary.
- **Consent and results are explicit** (#1586, #1587; PRs #1591, #1595,
  #1598). Review write destinations and credential stores before approval,
  including plaintext Tavily-key storage in user MCP config. Init/update no
  longer probe writability before confirmation. Affected credential/endpoint
  displays withhold values. Final results follow optional extras and observed
  outcomes, preserving failed/deferred/unverified; present is not authenticated
  or ready. General rechecking and framework-first ordering remain pending.
- **Local-tier setup bootstraps one helper** (#1586; PR #1593). Deferred or
  unusable host-write bootstrap stops the selected Tier 6/7 setup, preserves
  existing paths and does not install the rest of Tier 2.
- **Makefile generation is an explicit CLI operation** (#1596; PR #1599).
  Use `python -m lib.cicd detect --generate-makefile --path <project>`.
  Default atomic publication refuses any existing/late entry, even dangling
  symlinks. Explicit `--force` replaces the entry without following a symlink
  and preserves regular-file mode. Hard-link failure has no overwrite fallback.
  Init passes the project path and never forces.
- **Init verification has two new gates and a writer control** (Refs #1587,
  #1596; PRs #1595, #1599, #1602). Maintain supplied-source promises for
  `cpp-init-promises-check` (43 expressions) and parser-valid literal calls for
  `cpp-init-cicd-args-check` (5 calls/14 files). These bounded static checks do
  not prove installation, readiness or runtime values. The guarded-writer
  control runs in the existing battery; verify now has 39 prerequisites.
- **Woodpecker identity and secrets persist** (#1551, #1572; PRs #1553,
  #1574). Set stable `WOODPECKER_HOSTNAME` and `WOODPECKER_AGENT_LABELS`, persist
  `./agent-config:/etc/woodpecker`, retain the shared gRPC secret securely and
  follow startup/maintenance/reconnect steps for 3.19.0. Existing nonempty local
  secret wins over AWS; malformed/ambiguous assignments refuse replacement.
  Repository pins do not establish that live hosts were upgraded.
- **Woodpecker HTTP `stalled` stops merge/deploy** (Refs #1552; PR #1583).
  The detector uses each workflow's start, timeout plus grace(default 10 min),
  returns from `--wait`, and names unavailable checks. Failed/killed pipelines
  with live children remain failure plus diagnostics. Recover/kill manually on
  the server; no automatic reaper shipped. Other CI lanes do not run this check.
- **Wave callers must preserve unknown/error states** (#1562, #1564;
  PRs #1565, #1569). Mailbox absence exit 9 differs from error exit 3/backoff.
  Liveness undeterminable exit 2 is not all roles ended. Wave close is explicit
  opt-in: preview, archive and verify before removal; force cannot override a
  confirmed watcher or unsafe source.
- **Native session and wake identity are explicit** (#1560, #1563, #1567;
  PRs #1561, #1566, #1568). Forward actual `CODEX_THREAD_ID`; do not synthesize
  a Claude identity or use shared PID to adopt another known session's claim.
  Require the intended worker's bounded ACK, not send acceptance as delivery
  proof. Claude shell-watcher ownership remains a separate transport contract.
- **Evaluation exports retain their own evidence** (#1371, #1532, #1554;
  PRs #1549, #1550, #1556). Missing captured-attempt/grading manifests or results
  now refuses; legitimate noncaptured states stay valid. Enrolment is advisory,
  not efficacy/discrimination or installation assurance. Current flow-check
  content is stale; unmapped skills are not evaluated.
- **Resume evidence is bounded producer evidence** (#1555; PR #1559).
  Exact consumed/generated identities and terminal facts do not grant consumer
  admission or authenticate a writer. JSON-safe failure details cover only the
  exact tracked state-operation exception, not all failure telemetry.
- **Retain native CODEX_HOME during verification** (#1585; PR #1590).
  The control explicitly selects both fixture roots; the previous stripping
  workaround is retired. PATH/mailbox readiness fixes are test isolation,
  not production delivery guarantees (#1544, #1506; PRs #1570, #1573).

### Added

- **`lib.cicd detect --generate-makefile --path <project>`** (#1596; PR #1599)
  uses the framework generator and a same-filesystem staged writer. Default
  publication atomically refuses existing or late entries, including dangling
  symlinks. Explicit `--force` replaces the entry without following a symlink,
  preserving an existing regular file's mode. Unsupported hard links fail
  without overwrite fallback. Init passes the project path and never forces;
  the framework-first setup reorder is still #1587 work.
- **Explicit archived wave close and whole-wave watcher status** (#1562;
  PR #1565). Preview and opt into archive/verified removal of finished wave
  runtime. Force cannot bypass a confirmed watcher or unsafe source.
- **Bounded exact resume-state evidence** (#1555; PR #1559): exact consumed
  and generated identities plus in-memory terminal stage facts. JSON reports
  the exact tracked state-operation failure safely, without claiming consumer
  admission or complete failure telemetry.
- **Advisory flow-check evaluation enrolment** (#1371; PR #1550) as checked
  data under ADR 0011. It distinguishes current, stale, unknown and fixture
  evidence without a blocking efficacy threshold. This is not behavioral
  assurance; the current snapshot is stale after later content changes.
- **`cpp-init-promises-check`** (Refs #1587; PR #1595) joins Make verify and CI,
  deriving 43 distinct supplied source expressions without a second asset
  inventory. Missing/unknown/escaping promises fail. It does not prove install,
  permissions, registration or readiness. Guarded-writer controls also join
  the existing negative-control battery (PR #1599).

- **`cpp-init-cicd-args-check`** (Refs #1596; PR #1602) joins Make verify
  and CI, parsing literal init/helper `python -m lib.cicd` calls against the
  real parser without dispatching handlers. Current population is 5 calls
  across 14 examined files; computed module names/dynamic code are outside
  its bounded grammar, and unsupported/unresolved forms fail by name.
  Verify now has 39 prerequisites; the writer control uses the existing battery.

### Changed

- **Init permission choices** (#1586; PRs #1589, #1592, #1594): Standard
  narrows issue/PR access to list/view. Trusted prompts for destructive forms,
  every push and every `gh api` call; explicit opt-in YOLO preserves the former
  broad allow policy and inherited denies. Standard stays recommended.
  Tier 4/5 inherit the chooser; summary reads the declared preset/counts and
  calls missing/malformed/custom data unverified. Custom GitHub choice adds
  PR create/merge only. Existing settings are not automatically migrated, and
  declared patterns do not prove effective native permissions.
- **CI stalled is terminal** (Refs #1552; PR #1583). The Woodpecker HTTP lane
  detects running workflows past their own timeout plus grace(default 10 min),
  stops waiting and stops merge/deploy. Unavailable checks are explicit;
  failed/killed pipelines with live children keep failure plus diagnostics.
  Manual server recovery remains necessary; no automatic reaper is added.
- **Native session ownership and wake guidance** (#1560, #1563, #1567;
  PRs #1561, #1566, #1568). Codex uses real `CODEX_THREAD_ID`; a shared PID
  cannot adopt another known claim session. Native delivery requires the
  intended worker's ACK within the bound; send acceptance is not proof.
  Claude shell-watcher ownership remains a separate transport contract.
- **Real evaluation exports fail closed on missing evidence** (#1554;
  PR #1556). Captured attempts and grading need their own manifests/results;
  legitimate noncaptured states remain valid. Inconclusive/install-readiness
  unknown is retained, not converted into an efficacy or installation claim.

### Fixed

- **Native Codex unframed review stdin accepted exactly** (#1600; PR #1601).
  Its complete nonempty UTF-8 user message must equal the recomputed canonical
  patch byte for byte. Prefixes, supersets, changed bytes and wrong frames
  remain refused. Empty patches still require explicit framing; the relaxation
  is Codex-only and preserves chronology and current report windows.

- **Init success follows command outcomes** (#1586; PR #1591). Silent failures,
  unreadable registration inventories, stale outputs and config-only credentials
  cannot become success. Final summary follows optional extras and preserves
  failed/deferred/unverified outcomes rather than a blanket installed checklist.
- **Fresh local tiers bootstrap the one required host-write helper** (#1586;
  PR #1593). Deferred/unusable bootstrap stops selected local setup without
  overwriting existing paths or installing the rest of Tier 2.
- **Consent precedes disclosed writes and credential stores** (#1586;
  PR #1598). Init names destinations and plaintext Tavily-key storage before
  approval; init/update locators no longer probe writability before confirmation.
  Affected local database/endpoint displays withhold credential values.
- **Stale init promises corrected** (Refs #1587; PR #1595): remove the missing
  hooks.json undo and retired marketplace claims; describe Tier 2 hooks, Qwen
  harness, authentication, smoke checks, idempotence and git allowance within
  their actual bounds. The masking helper remains standalone, unregistered,
  files-at-rest only. Broader tier redesign and rechecking remain pending.
- **Verification isolation** (#1544, #1506, #1585; PRs #1570, #1573, #1590):
  scrub nested virtualenv PATH leakage in the generated-project test,
  synchronize mailbox test readiness, and explicitly select both fixture roots
  for the global-instructions control. Retain native CODEX_HOME; the old
  stripping workaround is no longer needed. These fixes do not claim product
  delivery improvements.
- **Coverage reference refreshed at capture** (#1532; PR #1549). Later closure
  changes are reported stale instead of treating the old snapshot as current.

## [10.0.0] - 2026-10-21

The Nit Store correctness sweep: 34 commits since 9.0.0 (`0203495..7a8941f9`;
fix 25, test 4, feat 2, docs 2, perf 1), almost all absorbed from Nit Store
#864 into issues #1483-#1499 on 2026-10-20. Most of them make a tool stop
reporting a non-answer as an answer. One makes a helper stop escalating
privilege without being asked, and that one is why this is a major bump.

### Breaking - consumer action required

1. **`gh-pr-merge.sh` - and so `/flow:merge` - no longer retries a
   protection-blocked squash with `--admin` on its own** (#1489; PR #1500).
   It used to retry whenever the actor happened to be a repository admin,
   though the caller never asked for `--admin` and had no way to forbid it.
   Without an opt-in, an administrative protection block is now a failed
   merge (non-zero exit, "did not merge"), and `--admin` is never invoked.
   *Action:* if you relied on the automatic retry, pass `--allow-admin-retry`
   (retry with `--admin` only when the protection rule blocks), or `--admin`
   (admin from the first attempt). `/flow:merge`'s own call site passes
   neither, deliberately, so a run that wants the old behaviour has to ask for it.

### Added

- **`flow-plan-record.py declare-salvage <issue> <sha> --reason <text>`**
  (#1504; PR #1514) - the writer side of #1487's `- Salvage: <sha>` line. It
  writes the declaration into the current run's section only, refuses a
  missing or control-character reason, and refuses a sha that is not a commit
  or not an ancestor of HEAD. `/flow:auto` documents when to use it: work
  preserved as a commit before `begin-run`.
- **An automated still-waiting signal for the Step 3 approval wait** (#1527;
  PR #1536) - `flow-wave-mailbox.sh send --awaiting-reply` arms a per-role
  marker, and the supervise loop sends one still-waiting notification after
  `FLOW_MAILBOX_STILL_WAITING_AFTER` (default 600 s) with no reply. A send
  without the flag never arms or clears anything.
- **`lib.cicd verify --release <id>`** (#1479; PR #1481) - an opt-in check
  that the served release, read from `health.deploy_verification.release_probe`,
  is the intended one, rather than keying identity on the local git HEAD. A
  mismatch or an unreadable probe is never PROCEED, and a real probe
  regression keeps `reasons[0]`.
- **`scripts/regenerate-blind-anchor.py`** (#1492; PR #1531) - regenerates a
  constructed negative-control anchor from its gate's current code plus a
  stored `.patch` of only the intentional blinding. Includes the
  `regenerate-blind-anchor(-check)` Make targets.
- **Negative-control fences inside a gate step** (#1503; PR #1511) - a harness
  wrapping a deliberately red invocation in `::cicd-negative-control:BEGIN/END::`
  markers keeps its counts out of run-level `failed`.

### Changed

- **`/flow:deploy` always passes `--release`** (#1497; PR #1530). A repository
  with no `release_probe` configured gets `release_check: not_checked`, and
  the verdict is unchanged. A probe that IS configured and fails stays
  `unreadable`, which gives REVIEW. `verify --summary` now says which of the
  two it was.
- **`flow-start-resolve.sh` refuses to start on a `wayfinder:*`-labelled
  issue, and refuses when it cannot read the issue's labels** (#1490;
  PR #1510). Before this, a failed label fetch read as "no labels, proceed".
  It now stops the run before any worktree, branch or claim is created. A
  consumer with flaky `gh` access will see Step 1 refuse where it used to
  continue. There is no override flag.
- **`FLOW_CI_FAILURE_ORIGIN` can now be `canceled`** (#1486; PR #1512). A
  step that Woodpecker cancelled or superseded used to be blamed on the
  change as `code`. All-canceled steps now report `canceled`, and a mix
  reports `mixed`. The value is additive, so a parser should treat any value
  it does not recognise as non-code. The `/flow:auto` Step 8 contract block and
  `docs/scripts.md` still list four values (Nit Store #864, comment 6308466945).
- **`flow-pr-watch.sh` verdicts** (#1486; PR #1509) - an unresolved
  attribution is now `unknown` rather than red or flake. The failure-id scrape
  reads each failed step's own log. `Error=Canceled` counts as a cancellation
  signal. A watcher killed by a signal no longer prints exit 0.
- **`worktree-remove.sh --allow-dirty` now implies `--force`** (#1491;
  PR #1516). It used to clear only the helper's own dirty refusal, and then
  `git worktree remove` refused separately. The #888 occupancy and #597
  live-claim guards are unaffected.
- **`counter-model-receipt.py` hard-caps review passes at 3 and versions the
  field** (#1495; PR #1515). The cap applies even with a reason. A receipt
  carrying `extra_passes_reason` is schema 2, and the reason is stripped
  before storage. No committed receipt is affected.
- **`skills-check.py` refuses nested `metadata.*` other than
  `metadata.provenance`** (#1496; PR #1535). This applies to CPP's own skills
  only. `check-skill-coverage-map.py` reports unmapped skills as "not
  evaluated" and adds a `pinned` state.
- **The issue contract asks for a `Tier: 1|2|3` line** in agent-authored
  issues (#1499; PR #1533), and the feature-request template carries a
  required Tier dropdown. It is a documented convention for CPP's own issues:
  no checker or gate refuses an issue without one. README and `docs/` now say version headings are
  milestones on rolling `main`, not tags.
- **ADR 0008's unit-test carve-out is amended** (#1492, #1518; PRs #1522,
  #1534). A test that derives its own input population must assert the
  population is non-empty, or carry a control. Seven such tests were guarded.

### Fixed

- `/flow:merge` - see Breaking (#1489; PR #1500).
- **`check-version-consistency.py` no longer scans `docs/flow-runs/`** (#1278,
  found cutting this release). Its "Current version:" phrase scan read every
  tracked `.md` file, including the append-only plan record that the v9.0.0 cut
  wrote, which quotes the version that run planned. So the release after any
  such record failed `make verify`, with every real version site already in
  agreement. The exclusion is exactly `docs/flow-runs/`, beside `vendor/`. A
  stale `CLAUDE.md` still fails, and both verdicts are committed as tests.
- **`worktree-remove.sh` no longer half-deletes a worktree** (#1491, #1520,
  #1524; PRs #1516, #1539, #1540). A pre-scan refuses before anything is
  deleted when a path cannot be unlinked, including a sticky-bit directory
  holding another user's file. For a tree already left half-removed,
  `--finish-partial-removal --owner-repo <path> --allow-dirty` verifies every
  precondition: the named repository must positively list the path as
  prunable, and an unpushed-work check runs against the owner's remote refs.
  It then PRINTS the `rm -rf` and `worktree prune` commands for the operator
  to run, and exits 15 ("verified, not removed"). It deletes nothing itself:
  automatic completion was descoped after three review passes (PR #1539).
- **`check-ignored-additions.sh` no longer blocks on a gate's own scratch
  output** behind a directory-wide ignore rule (#1491; PR #1516). A repository
  can declare its own output prefixes in `.claude/gate-scratch.txt`.
  `flow-stale-check.sh` reports `unknown` when `git diff` fails, instead of
  `moved-clean`.
- **The finish gate's test accounting** (#1485; PR #1502) - a nested pytester
  summary no longer inflates the counts. unittest's unexpected successes map
  to `xpassed`. The #769 failed-id rerun declines on a multi-invocation step.
  A new per-step `expected_red` flag is opt-in.
- **`flow-plan-record.py`** (#1487; PR #1507) - fixes false DIVERGENCE/UNKNOWN
  for a bare backticked path, renamed files (`--no-renames`), a multi-path
  Section C item, PR resolution and snapshot idempotence.
- **`/project:next` dependency parsing** (#1488; PR #1505) - it keeps every
  `#N` on a `Depends on:` line, not only the first contiguous run, and flags
  the line uncertain when it had to look further. An issue with delivered work
  in a merged `Refs` PR is marked uncertain, failing closed when that read
  fails. A failed `git log` no longer discards a known-dirty worktree status.
- **`/project:init` Python template** (#1477, #1478; PR #1482) - the build
  backend is `hatchling.build`, not the nonexistent `hatchling.backends`, and
  ruff/pytest/mypy move to `[dependency-groups] dev`, which `uv run` installs.
  Every scaffolded Python project failed `uv sync` before this.
- **`cicd.yml.example`** (#1476; PR #1480) - the health and smoke schema now
  matches what `lib/cicd/config.py` reads.
- **Checkers that reported green over an empty or unexamined population**
  (#1493; PRs #1523, #1529). `check-control-ci-deps.py` derives the tool
  dependencies of a `.py` gate's subprocess calls. `check-test-binary-guards.py`
  stops a degrading preflight from cancelling an unconditional one. The link
  checks cover more files. `/flow:check` no longer says "Ready for
  /flow:finish" when zero checks ran. The gitleaks scan count is reported.
  The lane-serveability value set is pinned.
- **Codex surface** (#1494; PR #1525) - `/flow:auto` names a real reviewer
  step on a Codex lane instead of a same-model review. `/codex:code_review` no
  longer leaks its diff temp file on refusal paths. Also fixed: description
  truncation, dead mirror links and `CODEX_HOME` handling.
- **Install and host tooling** (#1498; PRs #1521, #1528).
  `playwright-desk.py <verb> --json` works after the subcommand.
  `cpp-checkout-freshness.sh` bounds an SSH fetch on a host with no `timeout`.
  `install-drift.sh` escapes its JSON. `/cpp:init`'s second-opinion
  registration check is three-way, so an unreadable `~/.claude.json` no longer
  reads as absent. `/cpp:init` and `/cpp:update` git-ignore
  `.claude/friction.jsonl` and `.claude/friction/` in consumer projects.
- **Negative-control harness** (#1492; PR #1531) - a warning when two GOOD
  cases share an exit code with no distinguishing signal, resume exact-match,
  and mutation-probe pairing.
- **Test isolation and flakes** (#1483, #1484, #1472, #1473; PRs #1501, #1537,
  #1538, #1474, #1475, #1519). Receipt tests no longer inherit
  `CODEX_THREAD_ID`. The CPU-load-sensitive `flow-wave-mailbox` waits are
  split and made event-driven. `codex-skill-sync.py --list-mirrors` caches its
  AST analysis, fixing a 120 s timeout risk. The intent-to-add negative test
  uses a fixture-owned `index.lock`.

### Removed

- **`scripts/slate-reconcile.py`**, `docs/slate-lanes.json`,
  `docs/slate-lanes.md` and `controls/slate-reconcile/` (#1499; PR #1533).
  Retired under ADR 0008's procedure (census row 84): no Makefile or CI target
  ever called it, and its hand-kept lane file had drifted to `UNACCOUNTED=20
  PHANTOM=31`.

## [9.0.0] - 2026-10-17

### Breaking - consumer action required

1. **`.claude/hooks.json` is deleted and CPP no longer claims to mask tool
   output** (#1206; PRs #1224, #1230). *Action:* remove any reliance on CPP for
   masking secrets in tool output, and drop references to `.claude/hooks.json`
   from installs and settings. Secret handling stays with `/secrets:*` and the
   deterministic scans.
2. **`/flow:auto_codex` is retired** (#1017; PR #1038). *Action:* use
   `/codex:auto` for the Codex-implements lane.
3. **`/flow:auto` commits plan records into the consumer's branch** (#1080,
   #1081, #1082, #1320; PRs #1186, #1187, #1188, #1332):
   `docs/flow-runs/issue-<N>.md` (the approved plan, append-only per run) and
   `issue-<N>.as-read.md` (the issue body as read). *Action:* expect, review and
   keep these files in PRs; do not gitignore `docs/flow-runs/`.
4. **Every CPP pull request must commit a counter-model receipt** (#1452;
   PR #1463). The required CI context fails a PR whose branch has no receipt,
   or recorded skip, at a commit reachable from its head. *Action:* commit the
   receipt `/flow:auto` writes; if no review could run, commit
   `python3 scripts/counter-model-receipt.py write --status skipped --reason <codex-absent|reviewer-unavailable> --issue <N> --branch <branch> --head "$(git rev-parse HEAD)"`.
5. **`counter-model-receipt.py write --status ran` requires `--scope`** (#1461;
   PR #1468). *Action:* pass `/codex:code_review`'s marker:
   `--scope "$CODEX_REVIEW_SCOPE"`. CI also fails a PR's own `ran` receipt that
   lacks `scope`.
6. **A flag-free receipt write with BOTH `CLAUDE_CODE_SESSION_ID` and
   `CODEX_THREAD_ID` set is refused** (#1453; PR #1467). That is what a codex
   process launched from a Claude session sees. Such a write used to attribute
   the work to the Claude session. *Action:* name the implementer:
   `--implementer-thread-id "$CODEX_THREAD_ID"` if Codex wrote the change, or
   `--implementer-session-id "$CLAUDE_CODE_SESSION_ID"` if Claude did.

### Added

- **2026-09-19 - the Codex-consolidation contract: spec, inventory, disposition
  ledger, and a check that the ledger is complete** (issue #1068) - #1067
  proposed retiring codex-power-pack (CxPP) in favour of CPP, and said of itself
  that it was a proposal rather than permission to implement. Nine children
  depend on it, and with no authoritative contract each would have re-derived
  for itself what the migration must protect - so anything no child remembered
  would have been lost without ever being decided. `.specify/specs/codex-consolidation/`
  now holds the spec (trust boundaries, dependency order, release matrix,
  cutover/rollback, archive exit criteria), a rebaselined capability inventory,
  the disposition ledger, the plan, and the independent-review record. Rebaselining
  mattered: #1067 recorded CPP main at `194f7305` and main was already two merges
  past it, so two ledger rows are `already-covered` **because of** cpp#1027, a fix
  a worker verifying against the epic's SHA would have found absent.
  The ledger accounts for 40/40 open CxPP issues and 1/1 open PR; 32 rows are
  `unresolved` and each names the child it blocks, which is the deliverable rather
  than a shortfall - #1068's job was to find out what is undecided, and six owner
  decisions are surfaced as pending rather than resolved on an implementer's
  authority. Two findings the epic did not carry: the vendor dependency is
  **bidirectional** (CxPP's PIN pulls CPP's `codex/skills/` at `f64a654f`, behind
  main), which constrains archival order in both directions; and three consumer
  populations are recorded as **unknown**, which cannot be closed by reading
  either repository.
  `scripts/check-consolidation-ledger.py` (`make consolidation-ledger-check`, CI,
  enumerated in the ADR 0008 census) compares the ledger against a snapshot captured from
  `gh` and **never derived from the ledger** - a snapshot built by scanning the
  ledger would compare it against itself and could never be red.
  `controls/ledger-completeness` carries three cases and a blind anchor. The
  control earned its keep before merge: the gate's first cut matched `cxpp#N`
  anywhere in the file and the known-bad fixture PASSED it, because the fixture's
  prose explains that `cxpp#227` has no row and that sentence contains the token.
  Better prose makes a whole-file text scan more likely to pass, not less. The
  rejected rule is vendored as the anchor, so the blindness is a committed
  artifact rather than a remembered one. Independent review by three non-Anthropic
  models (the reviewer must not be the implementing model) returned 11 accepted
  findings, four of them loss paths the author missed - including that
  `already-covered` required naming a CPP surface but not parity, and that the
  vocabulary had no word for transferring a capability to an owner outside CPP.

- **2026-09-19 - `/project:next` had no engine on a fresh install** (issue
  #1066) - `.claude/commands/project/next.md` states that
  `~/.claude/scripts/project-next.py` "is always present with this command" and
  invokes it there, but both loops that create that symlink - `/cpp:init` Tier 2
  and `/cpp:update` Step 5b - skip non-executable files, and
  `scripts/project-next.py` was committed `100644`. On a fresh host the symlink
  was never created and the command failed at the path its own document calls
  always-present. Invisible on an established host, where the symlink predates
  the current loop, so `make verify`, CI and every existing box looked healthy.
  Fixed by committing the mode, and pinned by
  `tests/test_stable_path_scripts_installable.py`, which DERIVES its population
  from the command documents rather than listing files - the question is "does
  every path a document promises actually install", and a hardcoded list would
  have to be maintained by the same person who forgets the mode bit. It carries
  a positive control (the scan must find its known consumer, since a broken
  extractor's empty result is indistinguishable from a pass) and asserts the
  installer gate is still executability, so the pin cannot outlive the condition
  it exists for. Verified red on the pre-fix mode and green after.
  **How it was found:** inspecting the orphaned `/cpp:update` stash that #1056
  asked someone to decide about. Its entire content was the `644 -> 755` mode
  change on this file, zero content lines - somebody hit this on 2026-09-03,
  fixed it, and `/cpp:update`'s auto-stash swallowed the fix into an entry it
  never restored. The orphan was not junk; it was the repair, eaten by the
  defect #1056 is about.

- **2026-09-19 - the shared-stash guard is ON BY DEFAULT, with an opt-out that
  persists** (issue #1056, owner decision) - shipping the guard and leaving
  installation to the user meant the hazard stayed documented rather than
  prevented: `.git/hooks` is untracked, so a merge cannot place a hook and
  nothing armed it. Three callers now install it, and the first is the one that
  matters: `flow-start-resolve.sh --verify` arms it on **every worktree of every
  lane**, because creating a linked worktree is the exact moment `refs/stash`
  becomes shared across checkouts. `/cpp:init` Tier 1 and `/cpp:update`
  Step 5b.1 install it too - the latter refreshes it, since a hook is a COPY in
  `.git/hooks` and does not follow `git pull` the way the script symlinks do.
  All three are ADVISORY and FAIL-OPEN: the verdict is reported and never
  consumed as a precondition, so a guard that cannot be installed can never turn
  a healthy Step 1, init or update into a failure.
  **The opt-out persists, and that is what makes it an opt-out.** `--uninstall`
  removes the hook AND records `cpp.stashGuard=false` in the repository config;
  `--install` then reports the new `disabled` verdict and changes nothing;
  `--enable` is the deliberate way back on. Without the record, the next
  automatic install would silently undo the user's choice and the prompt would
  return on every update - the oscillation ADR 0009 predicts, arriving as the
  remedy rather than the problem. `disabled` and `absent` are separate verdicts
  because they are opposite facts (nobody installed it, versus somebody turned
  it off), and `disabled` exits 0 so an automatic caller treats it as settled.
  `--install` is now idempotent - it reports `current` rather than claiming a
  fresh install on every run - and `--quiet` suppresses the prose on a no-op but
  NEVER the `STASH_GUARD:` marker: silencing that turned a real `disabled` into
  `unknown` inside the resolver, caught by
  `test_verify_honours_the_stash_guard_optout` rather than by review.
  A counter-model pass (codex/gpt-6-astra) raised four more, all accepted: the
  generated Codex skill bundles shipped the resolver without the guard beside
  it, so a bundled run reported `unknown` and installed nothing; `--uninstall`
  on a repository with no hook yet returned early and recorded nothing, so
  opting out BEFORE the first automatic install silently failed; a `git config`
  write that failed was announced as a recorded opt-out; and the HOOK ITSELF
  never consulted `cpp.stashGuard`, so with an absolute `core.hooksPath` shared
  between repositories a neighbour's install re-armed a repository that had
  opted out while `--check` reported `disabled`. The last one moved the source
  of truth: the recorded PREFERENCE is authoritative, not the hook file's
  presence, and the hook reads it before refusing anything.

- **2026-09-19 - refuse `git stash push` from a linked worktree, and stop
  `/cpp:update` orphaning work on the shared stack** (issue #1056) - a worktree
  isolates the working tree and NOT the refs. `refs/stash` lives in the
  repository's common git dir, so every worktree plus the main checkout share
  ONE stack, and `git stash pop` takes whatever is on top rather than what you
  put there. #635 fixed this for `/flow:auto` and `/flow:finish` by writing
  "never stash here" into those two command documents, which binds only a caller
  reading one of them at that moment - so it did not bind the `/codex:auto`
  worker on #1032 that stashed in its own worktree, popped, and got 67 lines of a
  different session's in-progress #1027 work while its own entry vanished from
  the reflog. It also did not bind `/cpp:update`, whose Step 3 pushed
  unconditionally and had **no restore step at all**, leaving a 2026-09-03 entry
  unclaimed on the shared stack for sixteen days. New
  `scripts/stash-worktree-guard.sh` is a git `reference-transaction` hook
  that refuses the push, so it binds a human, Claude, Codex, Qwen and a shell
  script equally - the rule stops being advice in documents describing the safe
  paths and starts being a refusal at the unsafe one. `/cpp:update` now asks for
  real, tags its entry, captures the SHA at push time and restores with
  `git stash apply <sha>`, never a bare pop, and says the SHA out loud if the
  restore cannot run. `docs/agents/shared-stash-stack.md` is the findable home
  for the mechanism and the three alternatives, since "produce a RED case against
  pre-fix code" is routine here and stash is the obvious wrong tool for it.
  **The guard covers `push` only, and the bound is structural rather than
  unfinished.** Measured on git 2.43.0: on `push` the `refs/stash` transaction
  reaches `prepared` before the working tree is touched, so refusing aborts
  cleanly - exit 128, working tree byte-identical, no entry created. On `pop`
  git applies the stash and prints `Dropped refs/stash@{0}` FIRST and the veto
  fires afterwards, leaving the tree mutated AND the entry gone, which is
  strictly worse than not guarding; `drop` has the same shape. So it acts only
  on entry CREATION, whose signature at `prepared` is unambiguous (`old` is the
  null OID), and the header, the refusal message, the doc and
  `test_pop_is_not_guarded` all say that its silence on a pop is not approval.
  Fail-open everywhere else, because it fires on every ref update in the
  repository. Installation is explicit and per repository (`--install` /
  `--check` / `--uninstall`); it COPIES rather than symlinks, since a symlink
  into a checkout later moved or deleted leaves a dangling hook in every
  worktree. Its negative control lives in
  `tests/test_stash_worktree_guard.py` rather than `controls/`, because git
  is absent from the `negative-controls` CI image by design and a git-dependent
  control there reports UNSIGNALLED and reds the build; it carries both halves
  the issue names - a worktree push refused with the tree byte-identical, and the
  same push from the main checkout succeeding - and verification by mutation
  before shipping reddened exactly those two refusal tests and left the other
  twelve green, the correct signature since a blind guard permits everything.
  Census row 74 of ADR 0008. Two counter-model passes raised eight findings,
  all accepted and fixed with committed red cases: a racy index-based
  `git stash drop` in the restore path (there is no SHA form of `drop`, so
  the entry is now reported rather than raced for), `core.hooksPath` ignored
  by the installer, `--check` calling a non-executable hook `current`, a
  substring tag match that could select a longer sibling tag, and four
  detector defects in the new doc pin - `if git stash pop; then` unmatched,
  a bare `git stash apply` accepted, and quoted text in `echo` read as
  execution in both directions.

- **2026-09-16 - a per-advisory disposition register for the root lockfile**
  (issue #922) - a scanner reporting `pygments 2.19.2` and `pytest 9.0.2` says
  nothing about whether this repository can be hurt by them, so the same two
  findings were rediscovered on every scan with no record of the last person who
  worked them out. `docs/security/dependency-advisory-dispositions.md` records
  the verdict for each advisory - keyed by GHSA/PYSEC/CVE id, so a scan result
  can be looked up rather than re-derived - with the evidence, the as-of date,
  and the condition that would move it. Both were assessed **not exposed**:
  pygments' vulnerable lexer is unreachable (pytest selects from a
  `Literal["python", "diff"]`, and a `sys.modules` probe that can say "yes"
  says no), and pytest's predictable-tmpdir path is live on every run but is
  blocked by `fs.protected_symlinks=1` on the dev host and by CI's single-tenant
  `/tmp` - the kernel sysctl is the control, not a count of login accounts.
  Dispositions are recorded per advisory, not per package - `urllib3 2.6.3`
  carried two bugs of different classes at once. Scope, blind spots and the
  absence of automation (issue #961) are stated in the file rather than implied.

- **2026-09-16 - one vendor module for the two external-repo cores** (issue
  #1012) - `scripts/eli5-vendor.py` (282 lines) and
  `scripts/project-next-vendor.py` (298 lines) were separately-written solutions
  to one job: fetch a core from another repository, compare it against a
  recorded fingerprint, report drift, and re-copy on demand. A third external
  core meant a third ~290-line script. That job now lives once in
  `lib/vendor.py` - manifest IO, hashing, ONE network-error classification
  point, the three modes (`check` / `--upstream` / `--revendor`) and the CLI -
  and each link is a declaration over it. The issue's premise that the two
  differed "mainly in constants" held for the machinery and not for the content:
  eli5 pins one marker-delimited slice of one text file, project-next pins 16
  whole files with two invariants eli5 has no analogue for, so a declaration
  carries a LAYOUT (`MarkerSectionLayout` / `FileSetLayout`) alongside its
  constants. Every CLI, exit code and Makefile/CI invocation is unchanged;
  `Makefile` and `.woodpecker.yml` are untouched.

- **2026-09-16 - both vendor gates are now provable, and carry committed
  negative controls** (issue #1012, ADR 0008) - each script hardcoded its
  manifest path and repository root at module level, so neither could be aimed
  at a known-bad tree. Neither had ever been shown able to fail, and its green
  was the same bytes a blind gate's would be - on two gates that let work
  through (`make verify` for row 31, CI `eli5-vendor-check` for row 34). Both
  now take `--root DIR`, and `controls/eli5-vendor` and
  `controls/project-next-vendor` hold miniature repositories: one pinned, one
  drifted. The registered coverage moves 7 -> 9 of 63 enumerated instruments.
  Both anchors are `constructed` - the honest "before" is a gate that could not
  be aimed at a case at all, which cannot be run against one - and are the
  plausible weaker check written instead: confirm the copy is PRESENT and call
  that vendored. Measured: with the hash comparison removed both controls report
  BLIND and seven tests go red; widening the advisory half's fail-open to
  swallow local defects reddens the one negative-membership test written for it.
  `.gitignore` gained `!controls/*/cases/**/*.json`, because the blanket `*.json`
  rule would otherwise leave the case manifests untracked - discriminating on
  every dev box and absent from a clean clone, the #964/#953 trap in a third
  location.

#### Backfilled from commit titles (#1278)

One line per merged PR, derived from its commit title - not hand-written prose. Each cites its PR and issue.

- `counter-model`: derive the delegated implementer from Qwen Code and OpenCode runs (PR #1470; #1454).
- `ci`: enforce counter-model enrolment on every pull request (PR #1463; #1452).
- `codex`: build Codex global instructions from Claude's, report drift in /cpp:status (PR #1446; #1441).
- `memory`: check-memory-supersession - stale dependents of a superseded auto-memory (PR #1443; #1440).
- negative-control discovery reaches lib/ modules and scripts/ subdirectories (PR #1423; #1394).
- `counter-model`: record CODEX_REVIEW_SCOPE on the receipt; re-measure it, don't trust the pre-run probe (PR #1419).
- `flow-check`: give NOT_RUN its own report state (PR #1391).
- map changed CPP skills to current evaluation coverage (PR #1387; #1370).
- `counter-model`: record a delegated-lane review receipt (PR #1384; #1383).
- `flow`: adopt skillc's evidenced selective flow-check description (PR #1382; #1380).
- `flow`: durable execution evidence for /flow:check (PR #1372; #1366).
- `controls`: optional good_signal, so a warn-exiting good case is judged by what it says; the resume control requires carried/unverified (PR #1354; #1350).
- `instruments`: check-version-consistency reads uv.lock's own-project version (PR #1351; #1348).
- `instruments`: toolchain-provenance dates HEAD; flow-ci-status names pre-code failures and a failure origin (PR #1346; #1342).
- `nit-store`: one resolver for the repository-to-Nit-Store map, verified against GitHub (PR #1338; #1272, #1273).
- `cpp`: capability readiness for flow, second-opinion and browser QA in /cpp:status (PR #1337; #1290).
- `controls`: a Makefile target is a registrable negative-control gate - one closed-schema gate parser, typed census subject (PR #1334; #1276).
- `wave`: residuals gain an append-only amend verb; register/wave docs say when to re-register and that a grant carries its mirrors (PR #1327; #1266).
- `ci-merge`: report-first remote-branch sweeper that deletes only provably landed branches (PR #1319; #1262).
- `cicd`: enumerate consumer components, give lock-less Django its runners, and name what root runners do not cover (PR #1310; #1289).
- `qa`: export a confirmed web-QA bug as a replayable Playwright regression test (PR #1303; #1291).
- `project-next`: delivery verdict for cleanup-candidate worktrees by blob identity (PR #1275; #1257).
- `flow-wave`: supervise --registry-required refuses a never-registered wave at launch (PR #1251; #1107).
- `codex-skills`: --list-mirrors, a non-mutating enumeration of the mirror set (PR #1217; #1151).
- `gates`: say WHY a gate was not deduplicated, instead of saying nothing (PR #1216; #1192).
- `host-surface`: close the git route $HOME cannot reach, and refuse when it cannot be verified (PR #1213; #1182).
- `metrics`: the maintain-loop leading indicator, as a partition rather than a number (PR #1210; #1085).
- `hooks`: a deterministic floor under the Step 3 approval gate (PR #1205; #1083).
- `controls`: let a REPORTER demonstrate blindness on the refusal axis (PR #1204; #1085).
- `install`: verify a bundled helper before installing it (PR #1201; #1185).
- `controls`: a case may declare that its anchor is blind to the refusal (PR #1196; #1157).
- `eval`: consume a verified-result artifact and refuse a forged verdict (#1084 half A) (PR #1194; #1084).
- `flow`: compare the merged diff against the approved plan (PR #1188).
- `flow`: snapshot the issue body as a bounded, sourced, drift-detectable cache (PR #1187).
- `flow`: commit the approved plan as a branch artifact (PR #1186).
- `host-surface`: certify declarations by observation, not by reading (PR #1183; #1150).
- `gates`: make a skipped counter-model review representable (PR #1181; #1171).
- `codex`: a thin AGENTS.md that defers to CLAUDE.md, and the bullet that stops saying they are interchangeable (PR #1156; #1071).
- `project-next`: make CPP the canonical owner of the project-next engine (PR #1144; #1069).
- `gates`: let a case register a gate's REFUSAL, not just its verdicts (PR #1135; #1129).
- `gates`: one home for the argument and verdict conventions (PR #1131; #1126).
- `flow`: derive vantage, and give the contract a consumer that carries it (PR #1130; #959).
- `instruments`: establish a battery by mutation, not by inspection (PR #1128; #970).
- `gates`: split UNAVAILABLE from UNSIGNALLED, and let verify consume the control battery (PR #1125; #1117).
- `gates`: state the coverage RELATION, not two counts, and catch a control CI cannot run (PR #1124; #1036).
- `gates`: read the bandit LOW band, and make an unread rule class visible (PR #1123; #1114).
- `deps`: resolve every undeclared import, and gate the question (PR #1122; #1041).
- `gates`: account for every checker, and make verify say what it skipped (PR #1120; #1028).
- `gates`: adopt bandit, and replace the inherited skip list rather than copy it (PR #1118; #962).
- `counter-model`: attribute the 13 landed receipts to the rollouts that produced them (PR #1112; #1048).
- `gates`: rebuild the slate reconciler as a repository instrument, not a scratchpad tool (PR #1101; #1099).
- `gates`: distinguish a copied reviewer literal from verified uniformity (PR #1098; #1091).
- `agents`: give the evidence-deleting idioms a home, and an instrument that can count deletions (PR #1087; #1031).
- `gates`: derive ADR 0008's census membership from scripts/, with a demonstrated red (PR #1062; #1060).
- `codex`: derive the counter-model reviewer instead of accepting it (PR #1059; #1048).
- `verify`: derive the docs/scripts.md population from scripts/ (PR #1024; #1013).
- `wave`: escalate an unanswered message, and check a diff against its lane (PR #1004; #971, #985).

### Changed

#### Backfilled from commit titles (#1278)

One line per merged PR, derived from its commit title - not hand-written prose. Each cites its PR and issue.

- `flow`: move the plan-record programs out of flow:auto into one tested helper (PR #1252; #1211).
- `gates`: migrate flow-finish-gate onto gate-lib, and ship the library with it (PR #1195; #1061).
- `cicd`: stop running gates an aggregate already runs (PR #1164; #1152).
- `gates`: migrate the four controlled shell gates onto gate-lib (PR #1149; #1127).
- `ci`: take the 30s lint off the critical path and run the suite in parallel (PR #1093; #1086).
- `drivers`: vendor one shared lifecycle into codex/qwen/gemma auto.md (PR #1019; #1011).

### Fixed

- **2026-10-07 - `flow-wave-mailbox.sh` retires "DEAF" from its operator-facing
  roster output** (issue #1403, absorbing Nit Store #864) - the owner asked
  CPP-wide to retire the disability metaphor in favour of the mechanism it
  actually describes (cooneycw/kyle#1369: "not listening" in prose,
  "unlistened" for the state). `list`'s `DEAF: no live watcher that can wake
  role(s)...` line is now `NOT LISTENING: ...`, and the WAKE-UNKNOWN line's
  "deaf cannot be claimed" is now "unlistened cannot be claimed". Checked
  consumers first: no code in either repository parses the literal `DEAF:`
  token, only prose does, so this is a pure rename with no wire-format
  implications. `tests/test_flow_wave_mailbox.py`'s five assertions on the
  literal string, and the one stale `` `DEAF:` `` reference in
  `docs/scripts.md`, move with it. Narrative prose describing past incidents
  ("three workers were deaf for 50 minutes") is left alone - it describes
  what happened, not what the tool prints.

- **2026-09-27 - `/cpp:update` stops leaving stale state unreported** (issue
  #1263) - Step 5b now has a prune half: it lists the dangling helper links
  install-drift already names (a script deleted upstream whose
  `~/.claude/scripts` link survived), asks, and removes each through a new
  `cpp-host-write.sh unlink-orphan`, which re-proves ownership per entry and
  refuses a live link, a host-owned file or a neighbour project's link. The
  Tier 6/7 blocks in `/cpp:update` and `/cpp:init` judge the model only
  against an endpoint that answered, so a powered-off host reads `unknown`
  instead of `missing` with rebuild advice. Step 3.5 compares the on-disk
  command against the literal pre-pull SHA instead of `ORIG_HEAD`, which a
  concurrent pull in a shared checkout overwrites, and Step 10 reports the
  commit the run finished on when the checkout moved under it.
  `eli5-vendor --revendor` fetches the core at the commit it pins rather than
  from the moving `/main/` URL, so the recorded provenance names the bytes
  vendored.

- **2026-09-26 - `/security:scan` no longer reports a gitleaks or npm audit
  that never ran as clean** (issue #1264) - a missing `gitleaks` or `npm`, a
  crashed audit, or an unreadable report used to show as `SKIP`, or for npm as
  `No dependency vulnerabilities found`, which reads as a clean result. Each now
  prints a red `UNKNOWN` error line instead - the shape #1044 gave `pip-audit`.
  The gate's exit code is unchanged, and a project with no `package.json` or
  `package-lock.json` is still skipped as not applicable. A clean npm pass now
  says how many dependencies it examined. The same issue taught the negative-
  control harness to find its census ADR outside `docs/decisions/0008-*` (kyle
  files it at `docs/adr/`), taught `check-control-ci-deps.py` to read
  `env -u NAME cmd` as running `cmd`, and pinned AGENTS.md's Codex facts with a
  test, which found and corrected two false sentences in it.

- **2026-09-24 - `/qwen:auto` and `/gemma:auto` re-delegated on an expired
  serveability pass** (issue #921, half 2 of 2; half 1 was PR #991) - the Step-6
  fix loop re-executed the model on the Step-4 probe's verdict, taken before the
  whole first run and the quality gates and so far past its 120s window. Both
  fix loops now age that verdict with `--check-age` before each re-execute; a
  `stale` or `unknown` answer probes ONCE, immediately before the call, and
  `dead`/`unreachable`/`unknown` stops the loop instead of spending a retry.
  There is deliberately no timer or free-standing re-probe: the owner ruled that
  the serving hosts are to be treated as not pinning their models, so every cold
  probe is a full weight load - the operation observed being killed - and a probe is only
  load-neutral when the call it precedes would load the model anyway.

- **2026-09-22 - `/cpp:init` and `/cpp:update` reported success for host writes
  that never happened** (issue #1198) - #1132 routed every host write in the two
  cpp command documents through `scripts/cpp-host-write.sh`, the declaring seam
  that says what it touches and can be told to defer a surface. That made the
  seam **total**. Nothing checked that it was **reachable**, or that its answer
  was read. The seam returns `0` wrote / `3` deferred-by-request / `1` failed,
  and `127` when it is not installed, and **all twenty call sites discarded it**
  - six in `update.md`, fourteen in `init.md`, every one followed by an
  unconditional success line.

  Measured on a real host, not reasoned about: `/cpp:update` printed
  `✓ Flow allowlist merged (52 total allow rules)` with the seam **absent** and
  zero of 52 rules merged, and printed the same claim over the seam's own
  `DEFERRED ~/.claude/settings.json - not written, by request`. The count made
  it worse rather than better - read after a merge that did not happen it is the
  **pre-merge** total, so the false claim carried a plausible number and read as
  a smaller install rather than as an error.

  The deferred case is **#1139's defect inverted**. There, a caller was told a
  surface was protected and it was written anyway. Here, a caller is told it was
  written and it was protected - and in both halves the seam did its job
  correctly and the document overrode it.

  `init.md` was the worse of the two: its Tier 2 block asked the **not yet
  installed** helper to create `~/.claude/scripts`, the directory that helper is
  linked into two statements later. On the fresh host `/cpp:init` exists for,
  the whole tier silently installed nothing. The bootstrap now runs through the
  seam at its **checkout** path - which always exists when a checkout does - so
  it stays declared and deferrable instead of becoming a carve-out the gate has
  to be taught to ignore.

  Every site now reports which of the four things happened. `scripts/
  check-cpp-host-writes.py` grew a second finding type, `UNREAD-SEAM-VERDICT:`,
  reported and counted separately from `INLINE-HOST-WRITE:` so one red does not
  mean two things. The rule is **always read the status**, not "read it when a
  success message follows": keying on a nearby checkmark excuses the shape that
  actually bit, a `link-into` loop calling the seam ninety times, claiming
  nothing, and leaving 25 scripts unlinked in silence.

  **The remedy was itself an overclaim, twice, and counter-model review caught
  both.** The first draft replaced "claim a write happened" with "the file is
  unchanged" on fourteen failure branches - an unverified rollback claim,
  measured false: given a malformed template and no existing file,
  `settings-merge` exits 1 AND leaves a newly created `settings.json`
  containing `{}`. Three more followed the same shape: a bootstrap that said a
  deferred seam install meant every later write would defer (it says nothing
  about `~/.bashrc`), a Gemma handler asserting "the mechanical fence is NOT
  installed" when a failed re-run leaves an existing fence untouched, and an
  `update.md` bootstrap that created `~/.claude/scripts` and so silently
  upgraded a Tier 0/1 install past the invariant the next step promises.

  **And the gate could not see its own fix.** The bootstrap is a QUOTED
  invocation; the first detector required whitespace immediately after the
  `.sh`, where a closing quote sits - so deleting the bootstrap's handlers
  still produced a clean verdict. Fixing that by requiring the seam at the head
  of the logical line then hid `true && echo ready; <seam call>` entirely: a
  fix for a false positive that created a false negative. The third framing
  decides PER COMMAND, splitting on `;`/`&&`/`||`, because the command is the
  thing that actually has an exit status. All three implementations are
  committed - the two superseded ones under
  `controls/cpp-host-writes/alternatives/`, recovered from the index rather
  than reconstructed - and each committed case names which one it separates the
  gate from.

  Negative control (ADR 0008 - this gate lets work through): 21 cases in
  `controls/cpp-host-writes`, each shown to discriminate. The
  gate reds with 20 findings on the pre-fix documents at `5a4d7fc` and passes on
  the fixed ones - same gate, same run, only the input differs - and
  `tests/test_cpp_host_writes.py` pins that SHA so the regression keeps its
  subject after this lands. Three wrong implementations are committed under
  `controls/cpp-host-writes/alternatives/`, with a test naming which case each
  one excuses; none is registered as an *anchor*, because the battery requires
  an anchor to be blind to the whole register and was measured reporting
  `anchor constructed CAUGHT the known-bad input` when one was.

- **2026-09-20 - the skill surface gets validation that can fail** (issue
  #1034) - three defects in one header, consolidated from the Nit Store (#864).
  (1) The Agent Skills spec requires `name` to be 1-64 lowercase alphanumerics
  and single internal hyphens, and to match the parent directory. **18 of 18
  canonical packages violated it**, carrying human titles (`Code Quality`,
  `CI/CD & Verification`, `Python Packaging (PEP 621 & PEP 723)`) where an
  identifier belongs - and `skills-check.py`, the surface built to catch exactly
  this class, had no rule for it. Each `name` is now its directory slug; the
  human title was never lost, because every package already carried it as the
  body's H1. (2) All 18 packages stored good cue vocabulary in a `trigger:`
  frontmatter key that **is not a spec field, so nothing loads it**, while
  `description` - the only always-loaded pointer, and what decides whether a
  model-invoked skill fires - stated capability alone. The descriptions were
  rewritten to state a triggering condition, and `UNREACHABLE_TRIGGER` guards
  the regression. **That check is a floor, not a quality measure**: one shared
  term satisfies it and 17 of 18 already cleared it before the rewrite, so its
  green says the vocabulary is reachable and nothing about whether the wording
  is good. A share-of-terms rule was considered and rejected - keyword-stuffing
  the field it protects satisfies it. (3) The managed-mirror comparison is
  opt-in through `metadata.source`, a value stored inside the file being
  verified, and `Report.ok` is `not findings` - so a copy that drops that line
  is skipped with no finding, no note, and an unchanged `ok`. The summary now
  names the skipped population; the boundary is unmoved, since unmarked content
  is still never judged, only no longer silent. `install-drift` reports it too,
  and initialises the counter to `?`/null rather than 0, so a parse that never
  ran cannot render as a measured zero.
  **Negative controls, all committed, both halves each.** The unfixed tree was
  the red case for the name rule: 18 `INVALID_NAME` before the rename, 0 after.
  Verified by mutation on the restored tree - blinding the name rule reddens 5
  tests, the trigger rule 1, the skipped counter 2 (and 2 more in
  `test_install_drift.py`), with all 62 green again on restore.
  **A blind spot found by nearly shipping it, and NOT fixed here**: CPP's
  stdlib frontmatter parser splits on the first colon, so a plain scalar
  containing `: ` parses cleanly while any real YAML loader rejects it. Three
  rewritten descriptions hit this and `skills-check` reported `ok` on all three;
  they were reworded, and the gap is filed for its own ticket rather than
  widened into this change.

- **2026-09-16 - root lockfile clears its last two advisories** (issue #922) -
  `uv lock --upgrade-package pygments --upgrade-package pytest` moves
  `pygments 2.19.2 -> 2.21.0` (CVE-2026-4539) and `pytest 9.0.2 -> 9.1.1`
  (CVE-2025-71176). No `pyproject.toml` change: pygments is transitive through
  pytest and pinning it would create a direct dependency this project does not
  carry - the reasoning PR #925 recorded when it declined the analogous urllib3
  pin. OSV now reads **0 of 22** packages with advisories, with `urllib3 2.6.3`
  appended to the same batch as a positive control so the zero is checked
  rather than blind. The bump was made despite both verdicts being "not
  exposed", because a low-exposure assessment is not a reason to leave a line
  every future scanner re-reports. Note the resolved versions are not the
  advisories' minimum fixing versions (2.20.0 / 9.0.3): an unbounded
  requirement resolves to latest, so this crosses a pytest MINOR - verified by
  the full suite and the negative-control register running under the new pytest.

#### Backfilled from commit titles (#1278)

One line per merged PR, derived from its commit title - not hand-written prose. Each cites its PR and issue.

- `counter-model`: a read denied mid-review breaks a full scope claim; scope is required on new receipts (PR #1468; #1461).
- `counter-model`: derive a Codex implementer from its own thread, so reviewer-unavailable is recordable (PR #1467; #1453).
- `codex`: withdraw every credential an ordinary gh/git/ssh call discovers; measure the rest (PR #1466; #1459).
- `ci`: a stager earns exit 75 only for a transient network fault (PR #1465; #1462).
- `codex`: CODEX_REVIEW_NETWORK says blocked only when the probe measured a fence (PR #1464; #1458).
- `counter-model`: record a requested review pass beyond the cap, with its reason; close the #1400 aggregate (PR #1457; #1400).
- `ci`: pytest durations in validate; a stager's fetch failure reads as pre-code (PR #1456; #1411).
- `docs`: fix dead citations and gate relative markdown links in tracked docs (PR #1455; #1413).
- `codex`: measure code_review's network fence and withhold GitHub credentials from the reviewer (PR #1451; #1450).
- `project-next`: ship the ownership pin inside lib/project_next so a scripts+lib-only tree runs (PR #1449; #1448).
- `security`: suppress CPP's own planted control key in flow_finish (PR #1445; #1442).
- codex-skill-sync.py mirror fidelity and over-bundling (PR #1438; #1408).
- cpp.execution-evidence/v1 schema and test gaps (PR #1437; #1410).
- check-test-binary-guards.py masking and classification gaps (PR #1435; #1407).
- `gitignore`: negation maintenance burden (#1406) (PR #1433; #1406).
- install-drift surfaces skipped skills, unlinked helpers, and the orphan third marker (PR #1432; #1401).
- `project-next`: engine routing and classification correctness (#1398) (PR #1431; #1398).
- `flow-plan-record`: directory path matching, self-identity stamp, run-start touched-file computation (PR #1429).
- flow-driver-capability.sh --needs accumulates, list distinguishes abort from empty (PR #1427; #1397).
- `mutation-probe`: combinatorial blind spots and closed blocked_by vocabulary (#1396) (PR #1425; #1396).
- two tests stop sharing real resources that race under xdist (PR #1424; #1420).
- `cicd`: finish-gate execution correctness and diagnostics (PR #1422).
- `gh-pr-merge`: cross-repo closing-keyword recognition + base-move message (PR #1421; #1412).
- `security`: gitleaks allowlist boundary, no-verbose redaction, and suppression docs (PR #1418; #1405).
- `counter-model`: refuse an ambiguous reviewer rollout match; share one model-derivation implementation (PR #1417).
- `security`: close three secret-scan false negatives (PR #1416; #1405).
- `flow-wave`: watch lineage renders its own state when UNKNOWN; cwd and stand-down robustness (PR #1415).
- `controls`: per-case expected_exit and good_signal close two battery blind spots (#1395) (PR #1414; #1395).
- axis 1 digests every shipped file, not only SKILL.md (PR #1392; #1390).
- refresh skill-coverage snapshot for skillc's re-declared flow-check profile (PR #1389; #1370).
- `cicd`: delegated-run-check reports failure on a 1-of-1 all-failed run (PR #1385; #1379).
- `cicd`: delegated-run-check.sh reports failure when every attempted tool call failed (PR #1377; #1365).
- `cicd`: execution-evidence-verify reports unknown, never crashes, on a check missing population (PR #1376; #1373).
- `makefile`: align behavioral-eval-check's pre-committed flip with #1084's owner ruling (PR #1375; #1084).
- `cicd`: count xfailed/xpassed separately so a SUCCESS summary never reads "1 failed" (PR #1363; #1362).
- `deps`: bump urllib3 2.7.0 -> 2.8.0 for CVE-2026-97687/97688/97689 (PR #1361; #1360).
- `codex-skills`: tell Codex which skills' helpers need network, and name the sandbox in project-next's gh failure (PR #1359; #1357).
- `security`: secrets scan skips the runner's own .claude/runs state; pip_audit refuses a None export under -O; conftest anchors on REPO_ROOT (PR #1349; #1341).
- `controls`: the census is its tables, row numbers are unique, retired rows have a home, an excluded control is named not failed, anchors and control.json have closed schemas (PR #1340; #1268).
- `flow`: a second /flow:auto run is not approved by the first run's record - run identity and append-only per-run records (PR #1332; #1320).
- `research`: the sweep's RED bucket control is constructed, not a live specimen; the forced-claim prototype's protections are exercised or honestly accepted (PR #1330; #1268).
- `wave`: a role held on another host is unknown, not stale, so it is never taken over without --force; SAME_OWNER is host-scoped (PR #1329; #1014).
- `research`: retire sweep.py --self-test; the battery exercises the real closure() dispatch and a token-start interp case (PR #1328; #1277).
- `flow`: one written home for the 'unknown' third state; the worktree guard separates clean, leak, unknown and not-applicable, and never advises reverting another session's work (PR #1326; #1014).
- `wave`: the registry's lane delta comes from its own locked transaction; refuse newline paths; --clear-pr; repo-aware re-registration (PR #1325; #1266).
- `ci-merge`: gh-pr-merge waits to a deadline, reports an expired wait as its own verdict, and re-checks the base immediately before the squash (PR #1324; #1300).
- `delegated`: delegated-run-check walks any depth, counts unparsed lines, knows collab tool calls, and carries a negative control (PR #1322; #1265).
- `flow`: plan compliance explains generated manifests and .claude mirrors, never invents a source; an issueless claim names its remedy (PR #1321; #1267).
- `flow`: Step 3 finds the ELI5 spec at a path an installer guarantees, and stops instead of improvising when none resolves (PR #1318; #1301).
- `flow`: the finish gate writes its runner JSON through one descriptor, so a late tee cannot re-create it (PR #1316; #1313).
- `security`: an unreadable security.yml is UNKNOWN, never defaults; suppressions can pin one secret value (PR #1312; #1299).
- `ci-merge`: CI status and merge helpers say what they measured; an already-merged PR deletes only its merged head (PR #1309; #1262).
- `cicd`: quoted -c scripts classify as test steps; env assignments are never evidence (PR #1307; #1298).
- `cpp`: /cpp:status reports when the CPP checkout is behind origin/main; unknown is never up to date (PR #1305; #1282).
- `counter-model`: receipts carry a re-derivable reviewer, read the turn model, and record one run once (PR #1304; #1269).
- `delegated`: review and auto lanes report what they actually covered (PR #1302; #1261).
- `cicd`: is_test_step() ignores directory components of a command (PR #1296; #1294).
- `secret-scan`: print rule/file/line, never the detected value (PR #1293; #1288).
- `codex`: /codex:auto takes its sandbox mode from the caller (PR #1286; #1285).
- `wave`: messaging neither loses nor fabricates state (PR #1284; #1260).
- `instruments`: negative-control lane W1B - pycache isolation, recipe attribution, review format-mismatch, YAML scalars, binary-guard hops (PR #1283; #1259).
- `flow`: gates decide before they act, name what failed, and block a worktree's ignored additions (PR #1279; #1258).
- `eval`: read skillc records v2 in the behavioural-eval consumer, and stop swallowing a crashed gate (PR #1274; #1084).
- `project-next`: keep inboxes, seeds and closed-issue worktrees off the startable route; read the map from worktrees (PR #1270; #1035).
- `negative-controls`: leave derived bytecode out of the tracking axis (PR #1249; #1239).
- `flow-wave`: release clears the lane, and a row describes one piece of work (PR #1248; #1222).
- `shellcheck`: review the sub-error residual to zero and raise the gate to style (PR #1247; #972).
- `cicd`: say WHY a test outcome is UNKNOWN, and let only a declaration quiet it (PR #1246; #977).
- `codex-skills`: make --install safe to observe - swap each skill atomically (PR #1244; #1235).
- `flow-wave`: make the roster tell "polled" from "wakeable", and stop prescribing supervise (PR #1237; #1228).
- `lexicon`: a HOLD must state why, and a ruling can name work with no issue (PR #1233; #1189).
- `flow`: keep the untracked list NUL-delimited through the plan comparison (PR #1231; #1220).
- `security`: remove the two masking claims #1224 missed (PR #1230; #1206, #1224).
- `flow`: track the branch's own name, so a bare push can never offer HEAD:main (PR #1229; #1221).
- `flow`: one unrecordable ruling must not disable the verdict ledger (PR #1223; #1189).
- `flow`: run the codex re-sync on the DIFF, not on a moved base (S4) (PR #1218).
- `gh-pr-merge`: scan each keyword source as one text, not line by line (PR #1215; #1191).
- `flow`: make three FLOW_* contract lines report what happened (PR #1214; #1190).
- `lexicon`: a checker that could not run is not a checker that looked (PR #1212).
- `hooks`: make a masking failure announce itself; registration remains unwired (PR #1208; #1206).
- `controls`: a reporter may omit detect_signal when it declares unknown_signal (PR #1207; #1085).
- `controls`: isolate the six flow-finish-gate controls from the repository they live in (PR #1203).
- `gates`: give the consolidation ledger a LIVE axis, so it can see an obligation it has never met (PR #1202; #1075).
- `gates`: make UNKNOWN the sole verdict when a test file cannot be parsed (PR #1200; #1180).
- `gates`: one line-numbering rule for waivers and sites (PR #1179; #1110).
- `cicd`: one declaration reader, not three, and read a rule whole (PR #1177; #1162).
- `cicd`: settle a resumed run's deferred gates from a fresh derivation (PR #1176; #1166).
- `cicd`: gate subsumption on a positive, closed makefile grammar (PR #1175; #1165).
- `budget`: correct the cap's overclaim, give it a single source, and make the caller guard non-vacuous (PR #1174; #1071).
- `project-next`: make the ownership gate refuse what its docstring claimed, and close the shapes that escaped it (PR #1173; #1069).
- `cicd`: examine what a python gate imports, and answer the question by running it (PR #1172; #1168).
- `cicd`: refuse a manifest that cannot be read, and make the import guard call what it names (PR #1170; #1163).
- `cicd`: let a control reach lib.cicd, by deferring the imports that could not (PR #1169; #1163).
- `cicd`: restore #621 under subsumption, and stop naming a neighbour's target (PR #1167; #621, #1152).
- `cicd`: derive gate-ness and plan membership from one declaration (PR #1161; #1155, #1160).
- `flow`: make the finish gate consume make verify's verdict (PR #1159; #1147).
- `cpp`: guard the PS1 append, and remove the flag that preserved the defect (PR #1154; #1142).
- `claude-md`: replace the stale project-next obligation, and put its checker in CI (PR #1148; #1145).
- `flow`: derive the Codex re-sync trigger from what actually drifted (PR #1141; #1136).
- `cpp`: stop reporting success for an install that did nothing (PR #1140; #1138).
- `security`: disposition bandit's MEDIUM+ residual, closing three of eleven (PR #1121; #1113).
- `counter-model`: derive the implementer from assistant identity, not nested tool arguments (PR #1111; #1109).
- `docs`: make four always-loaded facts checkable, and fix the two that are wrong (PR #1104; #1037).
- `codex`: derive the counter-model receipt's implementer instead of hardcoding it (PR #1103; #1047).
- `flow-wave-registry`: close the pid-recycling identity gap with a start-time witness (PR #1102; #1094).
- `flow`: stage the counter-model receipt immediately after writing it (PR #1100; #1030).
- `flow`: stage untracked files for review, add a nit-store step to auto.md, require red cases in the review contract (PR #1097; #1030).
- `flow-wave-mailbox`: close the orphan-flock gap, fix the relative-$0 daemon, and correct the shutdown-latency docs (PR #1096; #1033).
- `instruments`: make the executed copy say what it holds (PR #1089; #1029).
- `delegated`: count a tool error in every harness's shape, not one (PR #1078; #1054).
- `flow-wave`: a quoted token is a citation, not a transition (PR #1065; #980).
- `codex`: let a skip receipt say "no review happened" (PR #1055; #1046).
- `flow-wave`: report a dropped lane, and refuse the verb that causes it (PR #1053; #1026).
- `flow`: give list's meta axis the 4th argument show/check already pass (PR #1051; #1023).
- `flow`: scope flow-pr-watch to the named status context, not pipeline number (PR #1050; #975).
- `codex`: read the reviewer model from the run, never from this document (PR #1049; #1045).
- `cpp`: report the harness version transition, not npm's exit code (PR #1040; #1022).
- `flow`: say what establishes vantage, and what cannot (PR #1039; #958).
- `flow-wave-mailbox`: -ww does not retire the ps lane's conservatism, and the asymmetry is deliberate (PR #1025; #937).
- `flow`: skip a codex review only when codex cannot run (PR #1018; #1015).
- `verify`: declare what the gate needs, and wire the oscillation detector (#987, #936) (PR #1008; #936, #987).

### Removed

- **2026-09-30 - the tracked root `.mcp.json`, so `second-opinion` has one
  definition instead of two** (issue #1256) - the file defined `second-opinion`
  at project scope beside the user-scope registration `/cpp:init` makes.
  Whenever the two differed (a stdio server, a Tailscale URL, a hand edit)
  Claude Code reported `[Conflicting scopes]`, and which server a session reached
  depended on the directory it started in. The per-host escape,
  `disabledMcpjsonServers`, is keyed per path (every worktree still conflicted)
  and was observed lost to a concurrent rewrite of `~/.claude.json`. User scope
  is now the only registration. `/cpp:update` Step 6b.0 migrates legacy installs:
  it registers `second-opinion` at user scope when none exists (the same derived
  command as `/cpp:init`) and leaves an existing user-scope entry untouched.
  `/flow:doctor` now checks user scope instead of grepping `.mcp.json`.

- **2026-09-19 - the `mcp-evaluate/` subproject, and with it 34 CVEs** (issue
  #943) - #943 asked which of three paths to take on 11 locked packages carrying
  34 advisories: migrate across major versions, add per-package ceilings, or
  accept a residue after assessing exposure. The exposure assessment answered a
  different question. `mcp-evaluate` was **deprecated in CPP's own documentation**
  ("absorbed into /evaluate:issue skill", drift status `LEGACY DEPRECATED`, a
  class defined as *teardown only*), registered in no scope, listening on no
  port, carrying no systemd unit, with `/cpp:init` already scanning for and
  flagging its unit as legacy - and its replacement `/evaluate:issue` declares
  "No separate MCP server required". kyle referenced it zero times across 935
  files (positive control: the same search returns 30 hits for `second-opinion`),
  and codex-power-pack had already listed it under "Removed entirely" and
  executed the deletion. So the advisories were cleared by removing what carried
  them rather than by bumping a server nothing runs.

  **The issue's premise was also measurably wrong, and is recorded as such rather
  than quietly dropped.** #943 argued the remedy "is not free" - that clearing
  `mcp`'s CVEs might need mcp 2.x, which fastmcp 3.x rejects, and that reaching
  zero meant crossing three major boundaries. Measured on 2026-09-19:
  `uv lock --upgrade-package` over the eleven, with `pyproject.toml` untouched
  and fastmcp pinned at 3.2.4, resolves `mcp 1.30.0` and `starlette 1.6.0` and
  reaches **0 of 77 vulnerable**. The subproject was retired because it was
  unused, not because it was hard to patch.

- **2026-09-19 - the CI `dockerfile-lint` step** (issue #943) - retired in the
  same change and for a reason worth separating from the deletion.
  `mcp-evaluate/deploy/Dockerfile` was the **last Dockerfile in the tree**
  (#469 stopped CPP building images but left this one behind), and the step ran
  `find . -name Dockerfile -print0 | xargs -0 -r hadolint`. `xargs -r` does not
  run on empty input, so from the moment the file left, the step would have
  exited 0 having linted nothing - printing a green indistinguishable from a tree
  whose Dockerfiles all passed. A zero-file population is UNKNOWN, not clean
  (ADR 0008), so the step was deleted rather than left standing: an absent
  instrument is visible in the census, a blind one is not. ADR 0008 row 45
  (`hadolint`) is removed, its CI-step population annotated rather than
  backdated, and `hadolint` dropped from the `external-subjects` declaration.
  **Anyone adding a Dockerfile to CPP must restore this step with it; nothing
  will notice its absence for them.**

- **2026-09-19 - `test_convention_parity_with_mcp_evaluate`** (issue #943) - the
  test asserted that `mcp-evaluate/src/config.py` and `.mcp.json` declared the
  same `SECOND_OPINION_URL` default. Its premise was "one variable, two
  consumers"; the second consumer is gone, so there is nothing left to diverge
  from. Removed rather than made tolerant of a missing file - a version that
  skipped when the path was absent would pass unconditionally while still
  reading as a parity check.

- **2026-09-19 - the dependency audit's only allowlist line** (issues #943, #961)
  - `.dependency-audit-allow` carried exactly one entry,
    `deferred mcp-evaluate/uv.lock #943`, and it came out because the gate made
    it: a line accounting for nothing reports `DEP-AUDIT-STALE` and exits 1.
    Demonstrated on this branch rather than asserted - the old allowlist against
    the post-deletion tree exits **1** naming line 55, the new one exits **0**,
    same tree and same command. That is the second time the stale-suppression
    rule has fired on a change its author did not make (the first was #922). The
    ledger is now empty, and its count is still printed on every run so that
    empty never reads as unexamined.

#### Backfilled from commit titles (#1278)

One line per merged PR, derived from its commit title - not hand-written prose. Each cites its PR and issue.

- `security`: stop claiming CPP masks tool output; delete the hooks file (PR #1224; #1206).
- `flow`: run the committed retirement gate, then retire /flow:auto_codex (PR #1038; #1017).

## [8.0.0] - 2026-09-15

> **Scope note.** This section is everything accumulated **since the previous
> version heading**, `[7.3.0]` (2026-07-04) - so it spans 7.4.0 through 8.0.0 and
> includes work released as 7.4.0 (2026-07-18) and 7.5.0 (2026-09-07). Entry
> dates inside it start at 2026-07-04, not at 7.4.0's release date: some entries
> describe work committed before 7.3.0 shipped. The per-release split for those
> two versions lives in the README's version notes. The boundaries are **not**
> reconstructed here:
> assigning entries to releases after the fact would be inference presented as
> record, and a wrong split is worse than an unsplit one that says so.


### Added

- **2026-09-14 - `instrument` is a defined term, and the Negative Control rule
  is bounded so it can be kept** (issue #932, ADR 0008) - the global directive
  defined an instrument as "anything whose output is read as evidence" and
  required every one to ship with a committed case that makes it report the
  other verdict. Taken literally that is 2,408 test functions, 62 scripts, nine
  `make verify` sub-gates and every probe in every wave helper. An unaffordable
  rule is applied to whatever is in front of you and skipped everywhere else,
  which is the exact population the rule exists to prevent: some instruments
  with controls, some without, and no way to tell which from outside.

  `docs/decisions/0008-instrument-negative-control-bound.md` records the bound
  (a committed negative control is owed when the verdict is consumed by a
  decision that will not independently re-derive the fact), the carve-out (a
  unit test the suite would catch is not individually load-bearing), and the
  escalation (a green read by another session or another repo always needs
  one). Its body is the enumeration the issue put first: against a hardcoded
  universe (62 scripts, 39 make targets, 7 CI steps, 2 hooks, the `lib/` entry
  points, the suite as one instrument) the bound captures **61 distinct
  verdict contracts**, each with the consumer that acts on it named - tens,
  not hundreds, so the count is below the rejection threshold the issue set
  and the bound stands. The count measures rows, not the effort of writing
  the controls; that is stated rather than claimed. The Codex counter-model
  review of the branch (Step 5 of the run) found seven omissions and
  mis-attributions in the first enumeration and three more on its second pass - among them that the lifecycle
  security gate never runs gitleaks, that `/project:next` declares the
  engine's verdict authoritative, and that Step 7 does not re-derive the
  stale-check's file-overlap verdict - and the corrected table is what landed.

  `docs/agents/glossary.md` defines `instrument`, `harness` in the systems
  sense - naming the collision with the friction ledger's `harness` tag in
  `lib/cpp_memory/harness.py` (#557) rather than overloading the word - and
  `counter-model` as a property of a review rather than a tool name. `spec` is
  deliberately not renamed. The Negative Control section of the host's global
  directive carries the same bound as a narrowing edit; it lives outside the
  repository, so the ADR quotes it. ADR 0007 is reserved for #934 and lands
  after this one. Nothing here adds a tier, a process or a checker.

- **2026-09-13 - every gate can carry an executable negative control, and the
  control must prove it can fail** (issue #924) - seven open issues are one defect
  in different gates: an instrument returning a confident verdict it is not
  entitled to. A green from a blind gate and a green from a working gate are the
  same bytes, so each instance was found by the next person to rely on the gate
  rather than by its author.

  The catching practice already existed - a hand-run mutation at review time, on
  every merge of 2026-09-13 - and left no artifact. `scripts/check-negative-controls.py`
  makes it durable: a one-line `#: NEGATIVE-CONTROL:` registration in the gate
  itself, a declarative control directory, and a CI step. Each control asserts
  DISCRIMINATION in both directions, and is demonstrated against a vendored ANCHOR
  that must MISS the known-bad input - acceptance step 4 executed on every run.

  Five verdicts, because collapsing any of them loses a distinction that has
  already cost someone work: `PASS`, `BLIND` (the gate stopped discriminating),
  `INERT` (the anchor was not actually blind), `UNRESOLVED` (the control points at
  something not in this checkout - identical in appearance to `BLIND`, opposite in
  response), and `UNPROVEN` (registered but nothing has shown it can fail).
  `UNPROVEN is not PASS` is what makes step 4 mechanical rather than remembered:
  forgetting produces a red, not a silence.

  Anchors are VENDORED rather than fetched with `git show`, because git is absent
  from the CI image - a git-based anchor would have worked where it was written
  and been inert where it gates, which is this issue's own defect class inside the
  tool built for it. Provenance is a separate axis (`ok` / `unverified` /
  `MISMATCH`) and `unverified` never prints as `ok`.

  First consumer: `check-test-binary-guards` against #906. Demonstrated red -
  the control reports `BLIND` against the pre-fix gate (c6df826), `PASS` against
  60f7242, and `BLIND` again on revert.

- **2026-09-13 - `/qwen:auto` and `/gemma:auto` check that the model can be
  SERVED, not merely registered** (issue #895) - both preflights gated delegation
  on `GET /api/version` plus `GET /api/tags`. Those answer *is the daemon up* and
  *is the model in the manifest*; neither asks whether the weights can be loaded,
  and the qwen serving host sat exactly between those facts. Both checks passed in
  ~13ms, the run proceeded, and it died ~18s later inside the delegated call with
  `llama-server process has terminated: signal: killed` - an error naming an
  internal process rather than a lane. `/gemma:auto` carried the identical gate
  and therefore the identical latent defect; it had not fired only because that
  host was healthy.

  `scripts/lane-serveability-check.sh` is the discriminating probe - one
  single-token `POST /api/generate` - and emits
  `LANE_SERVE_STATUS: serving|dead|unreachable|unknown`. Both preflights refuse on
  `dead` AND on `unreachable`, which is not a stylistic pairing: the failure shape
  is not deterministic. Six probes at the same endpoint with the same request
  bytes produced three shapes - HTTP 500 carrying the server's error text, HTTP
  000 with an empty body at ~17s, and an immediate HTTP 000 when a probe landed
  right after a prior failure. A helper keyed on the 500 alone would have cleared
  that host on a third of the samples.

  **The timeout is deliberately not the discriminator.** Measured across both
  hosts: warm and GPU-resident 0.067-0.085s; cold reload 7.0s and 12.2s; healthy
  but with 7.18 GB spilled from VRAM to CPU 18.5-67.3s; broken 17.4-18.6s. The
  last two overlap completely, so no deadline separates a degraded-but-working
  lane from a dead one - only the response does. The 120s ceiling is a
  hung-socket backstop, and a "fail fast" deadline would have condemned a lane
  that was serving real work slowly, which is the mirror-image bug the issue
  named in advance.

  `/qwen:status` is fixed in the same change, because its handoff was broken in a
  way the issue half-recorded. It already ran a real generation probe - and then
  discarded the verdict, computing `READY` from `command -v qwen` plus
  `/api/version` alone. On the broken host it printed `(probe failed or timed
  out)` and `Status: READY` underneath it, while `/qwen:auto` told a user whose
  run had just died to come there and look. It now consumes the shared helper's
  exit, and carries a third state, `UNVERIFIED`, for a probe that could not run -
  which may only ever weaken a `true`, never soften a decided NOT READY.

  Out of scope and unchanged: the qwen host itself. `signal: killed` is SIGKILL
  from outside the process at a constant ~17-18s, independent of GPU or CPU
  target - the loader being reaped by a host memory ceiling. Eliminated while
  diagnosing: the baked `num_ctx 131072` (the parent `qwen3.8:27b`, which bakes
  none, dies identically), VRAM, model size (gemma serves a larger model on the
  same ollama 0.33.3), and ollama's memory preflight (a control on the healthy
  host showed it does not reject an impossible context either, so its silence
  carries no signal). Tracked as kyle#1179; kyle#1178 puts both hosts on the
  health page with the same registered-versus-serveable requirement.

- **2026-09-06 - post-clearance PR pipeline watch with a classified verdict**
  (issue #788) - in a wave the merge-queue critic clears a PR's queue position,
  the PR's next pipeline runs, and nothing watches the result. On the
  `kyle-completion` wave (2026-09-05) the owner noticed a red pipeline on a
  cleared PR before the critic did: issuing the clearance is where attention
  ended, so a stale `CLEAR` stood over a red run.

  Colour alone was not the missing piece either. A red on a cleared PR is one of
  three things whose right responses are opposite - re-pushing a **cancelled**
  run (killed by a superseding push) only lengthens the single-agent queue,
  retrying a **real failure** until it wins hides the defect, and blaming a
  declared **flake** on the PR stalls a clean merge. Triage was done by hand all
  evening: `pipeline ps` for the failed step, `pipeline log show` for the pytest
  summary, then a comparison against the wave's flake baseline.

  `scripts/flow-pr-watch.sh` blocks until a PR's pipeline is terminal (or a newer
  run supersedes it) and emits one verdict - `green` / `cancelled` / `flake` /
  `red` / `timeout` / `unknown` - with the superseding pipeline number, the
  failed test ids, and the first `E` assertion line per test. Run it as a
  background call after a clearance and the harness re-invokes the critic with
  the answer, the same wake shape as the mailbox watch.

  Two decisions are load-bearing. **Cancellation is conjunctive**: a superseding
  run must exist AND the watched run must carry the kill signature (state
  `killed`, or every stopped step sharing one timestamp with no pytest summary).
  Either half alone would excuse a genuine defect that merely happened to be
  re-pushed over - the expensive direction of this error - so a superseded run
  whose log reached a real summary is still classified on its failures, pinned by
  its own regression test. And the helper **never decides what a flake is**: it
  reports whether every failed id is inside the baseline file the wave declared,
  all-or-nothing, always printing the ids it excused.

  Resolution goes through the check rollup's `targetUrl`, not `pipeline ls`: for
  a `pull_request` event Woodpecker records the TARGET branch, not the head, so a
  branch grep finds the wrong run or none. The `woodpecker-cli` lane is a
  fallback and anchors on the exact head SHA, never on list position (the
  #766/#516 lesson). Exit codes reuse the mailbox convention with no new value
  for a new verdict (#674): 0 for green/cancelled/flake/unknown, 1 for red, 5 for
  timeout. Fail-open throughout - no `gh`, no CLI, no pipeline for the head all
  report `unknown` and exit 0, because a watch that cannot see must never be why
  a wave stops. Wired into `/flow:wave` step 4 and its Hazards list, the
  stable-path installer, and the permissions template. Version 7.4.0 -> 7.5.0.

- **2026-09-06 - driver capability is declared data, checkable before assignment**
  (issue #783) - the ELI5 gate (#775) and the delegated drivers' Step 3/8 gate
  (#774/#784) both answer *should this work be done, and is this the right plan?*.
  Nothing answered *can this driver do this work at all?* - and for three of the
  four drivers the answer is structurally **no** for whole classes of issue.

  `/codex:auto`, `/qwen:auto` and `/gemma:auto` each wrap their model in an
  IMPLEMENTATION-ONLY execution fence, so their deliverable is a source diff: a
  research ticket handed to one comes back diff-shaped because that is all the
  model can produce. None can reach a live source either - `codex --sandbox
  workspace-write` blocks network for shell commands, and the `gemma-implementer`
  profile DENIES `webfetch`/`websearch` by name - so a ticket needing current
  terms or an upstream changelog comes back confidently answered from training
  data. Both were observed on the `kyle-completion` wave on 2026-09-05, by two
  workers on two drivers in one evening, and both were caught only because the
  worker read its own fence and refused: discipline, not mechanism, and the same
  gap #774 closed for halting.

  Worse, those fences live inside **prompt-construction** instructions written
  for a different purpose (#735 exists to stop a model self-directing into the
  lifecycle, not to describe what work suits it). A worker checking its own
  capability was reading a document that never set out to answer the question,
  and an orchestrator routing the work had nothing to read at all.

  `scripts/flow-driver-capability.sh` declares all four drivers on the two axes
  the issue names - `scope` (general | implementation-only) and `web` (yes | no) -
  with `show` / `list` / `check <driver> --needs implementation|research|web`.
  Needs are **declared by the caller** out of a closed enum, never inferred from
  issue prose: a classifier guessing at text would invent mismatches nobody
  declared, the #683 failure where an overlap warning stops being believed. An
  unknown need is a usage error rather than a silent `fit`; an unknown driver
  reports `unknown` and exits 0, because failing closed on a downstream driver
  would block a wave over a name.

  A `web_basis` field records **how** each `no` is enforced, because the three
  say `no` for materially different reasons and collapsing them would overstate
  two: gemma's is a named tool denial, codex's is the sandbox, and qwen's is an
  *absence of provision* - Qwen Code CLI has web tools upstream, the CPP lane
  configures none, and `qwen/auto.md` says in as many words that network from
  model-run shell commands is not blocked. A matrix that overstates a block is
  worse than one that admits a soft edge, so the test forbids qwen's basis from
  claiming a denial it does not have.

  **Read back by three consumers, which is what keeps it from being decoration**
  (a capability matrix nobody reads is prose with extra steps - #701's own kill
  condition): `flow-wave-registry.sh register --driver <d>` records what a role
  is running and `list` renders `driver=gemma:auto[impl-only,no-web]`, derived
  from the helper, so an orchestrator sees the mismatch when it **assigns**
  rather than when the worker refuses; each driver's skill file states a
  Capability contract and runs the check as a Step 2/8 pre-flight before any
  prompt is built; and `tests/test_driver_capability.py` derives the expected
  matrix from the driver documents themselves, so a driver that loses its fence
  or whose sandbox flag changes turns the suite red instead of leaving the data
  quietly lying.

  Distinct from the #758 **precondition** split (`auto` needs a filed issue and
  an existing checkout, `exec` does not): that is whether the driver can start,
  this is what it can produce. Both now sit side by side in each help page, in
  that order.

  Non-breaking: `--driver` stays free text as #699 declared it, so
  `flow:auto (Opus 5)` still resolves and an undeclared driver simply carries no
  annotation. A wave that never declares one reads exactly as it did before -
  pinned by test, as is the mutation case where the helper is absent and the
  roster must render **no** fence rather than a remembered one. Verified
  non-vacuous: one wrong row in the matrix turns 4 cases red.

- **2026-09-05 - the wave roster can see whether a role is actually listening**
  (issue #778) - a role could read `[live, verified] brief=current` in
  `flow-wave-registry.sh list` and be completely DEAF. Arming the #676 mailbox
  watch was the one element of participation that left no trace in the roster
  when it was missing, so the orchestrator's one-look health check reported a
  healthy worker while nothing sent to it would ever arrive.

  Observed in the `kyle-completion` wave: a worker skipped step 4 of
  `/flow:register`, sat in that state for over an hour, and never saw its
  six-issue assignment. The orchestrator's ledger said assigned; the worker's
  roster entry said free. Both sides looked healthy. The only tell was
  `flow-wave-mailbox.sh list` showing `CURSOR 0 / UNREAD 2`, found by accident
  during a sweep prompted by an unrelated question.

  The existing guidance was not the gap. `flow:wave` already says an idle
  session is not a stalled one and to check the mailbox before diagnosing a
  stall, and the orchestrator had followed it all evening - the rule requires
  REMEMBERING to cross-reference two tools, per worker, continuously, against a
  failure that is silent, has no deadline, and looks identical to a worker
  legitimately holding.

  `flow-wave-mailbox.sh watch` now stamps a `.watch-<role>` heartbeat on arm and
  on every poll, so a killed watch decays while a blocking one stays fresh, and
  `list` renders `armed` / `stale` / `absent` per role. The registry joins that
  onto every LIVE roster row - `watch=ABSENT`, `watch=stale(42m)`,
  `unread=N since <ts>`, and a loud `** NEVER READ **` for a cursor at 0 against
  a delivered message - plus `WATCH:` / `UNREAD:` summary lines and the
  `FLOW_WAVE_WATCH_UNARMED` / `FLOW_WAVE_UNREAD` contract lines.

  Three bounds keep the new signal honest. The join goes through one call to the
  sibling helper's own `list --json`, never a second parse of the box format.
  That call fails open in every mode, because a broken mailbox must never break
  the roster. And watch state renders only where the mailbox lane is in use: in
  a wave that never touches it, every role would read ABSENT, and a flag firing
  on 100% of the fleet carries zero signal - the #674 rule this repo has already
  paid for once. A mailbox-free wave emits byte-identical text and JSON to
  pre-#778.

### Fixed

- **2026-09-13 - `worktree-remove.sh` read every squash-merged branch as
  unpushed once the merge helper deleted its remote ref** (issue #916) - #905's
  unpushed check asks `git log HEAD --not --remotes`: "reachable from a remote
  ref". After a SQUASH the branch's commits are rewritten onto main under a
  different sha, so they are ancestors of nothing and the verdict rests entirely
  on `refs/remotes/origin/<branch>` surviving - which `gh-pr-merge.sh` deletes on
  the ordinary path. This repository squash-merges exclusively, so every merged
  worktree read as holding commits that "exist nowhere" and refused with exit 7.
  #887's sweep - whose entire population is exactly that state - classified
  correctly, concluded correctly, and removed nothing; it was inert in production
  from #905 landing until this. Same shape as #566: the check answers
  "reachable" and the reader takes it for "landed", and squash is where they
  part. Reproduced live on this repo's own main at `6b39af8` the morning this
  merged.

  Offline git holds no evidence after the delete and no wider ref pattern
  recovers it, so the answer comes from the one caller that both knows the
  branch landed and destroys the proof: `gh-pr-merge.sh` now writes
  `branch.<name>.cpp-merged-head <oid>` inside its MERGED block, **before** the
  `push --delete`, and `worktree-remove.sh` accepts that record as a second,
  offline signal - `WORKTREE_REMOVE_UNPUSHED: landed` - **only when it equals
  HEAD exactly**. The OID equality is the guarantee, not the cleanup: measured,
  `git branch -D` clears the `branch.<name>.*` section but `git update-ref -d`
  does not, so a record can outlive its branch and is harmless anyway because a
  surviving record names an OID that genuinely landed. The fix is future-only by
  nature - nothing can retroactively record a merge that already happened
  without asking the network which merges happened - so a branch squash-merged
  some other way, or before this landed, still reads `unpushed` and stays
  refused; that residual is asserted by a test rather than hidden. Two markers
  stop lying by omission in the same change: `--allow-dirty` printed
  `WORKTREE_REMOVE_DIRTY: clean` for a tree it never measured (the echo sat
  outside the guard) and `--allow-unpushed` printed nothing at all; both now say
  `overridden`, because never-checked and checked-and-empty are different facts.
  `tests/test_worktree_sweep.py`'s characterization test that pinned the inert
  sweep is flipped to assert removal.

  One HIGH finding from the cross-model review (Codex, via `/flow:auto_codex`)
  changed WHICH commit is recorded. The first cut recorded the local branch tip;
  `MERGED` only proves the PR's **remote** head landed, and the local branch can
  be ahead of it - a commit made after the push, or one that landed while the
  merge waited on checks. Recording the local tip would mark that unmerged
  commit as landed, the reader would find an exact HEAD match, and the worktree
  holding the only copy would be deleted - the #899 data-loss path reopened by
  the fix for its false refusal. The helper now records the PR's `headRefOid`,
  and only when the PR's `headRefName` is this branch, so a wrong PR number
  records nothing rather than a foreign OID; a branch that has moved past the
  recorded head no longer equals it and is refused, which is the protection
  working. Regressions on both sides: the writer records the PR head and not the
  local tip, and refuses to record for another branch; the reader refuses a
  squash-merged branch that gained one unpushed commit after its head landed.

- **2026-09-13 - the finish gate's #769 retry graded the RE-RUN INVOCATION, not
  the retried id** (issue #915) - when a test failed, the gate re-ran it once and
  then decided "the failure reproduces" from whether the re-run *process* exited
  non-zero. The re-run executes the whole test target, so any unrelated failure
  anywhere in it made the gate name the retried id as reproducing - an id that
  had PASSED. Worse than a plain false negative: it pointed a reader at an
  innocent test while the failure that was genuinely there went unnamed.

  Observed on kyle #1176's third gate cycle: the retried Playwright id passed on
  re-run; a different non-Playwright test failed in the same invocation because
  a commit landed in *another repository* between the two runs (kyle's surface
  test reads `~/.claude/commands` through a symlink into claude-power-pack); the
  verdict line named the innocent id.

  `lib/cicd/runner.py` now parses the re-run's failed ids and grades three ways:
  `failed` only when a retried id is in the re-run's failed set;
  `new-failures` when it is not but other ids failed - naming them, because a
  test that changes verdict inside one run with no edit to the tree points
  *outside* the tree; and `failed-unattributed` when the invocation failed and no
  id could be read, which is UNKNOWN and says so rather than claiming a
  reproduction. `flow-finish-gate.sh` clears only on an exact
  `passed-in-isolation`, so both new verdicts stay `fail` by construction, and
  `tests/test_flow_finish_gate.py` pins that. The red case - an innocent id
  retried while a different test fails - is committed in `tests/test_runner.py`
  and fails against the pre-fix runner.

  The first cut went through a two-pass cross-model review (Codex, via
  `/flow:auto_codex` - the first PR in this repo to carry one) and five of its
  six findings were accepted and fixed before the PR existed: failed ids are now
  read from **both** stdout and stderr on both attempts, not `parse(out) or
  parse(err)`, which discarded a reproduction sitting on the other stream; a
  retried id absent from the re-run's failed set is recorded as **unobserved**
  with its reproduction status UNKNOWN, never as "did not reproduce" - a
  collection error in another module leaves it unexecuted; newly appearing ids
  are named and recorded (`reproduced` / `appeared` / `unobserved` on the rerun
  record) even when a retried id also reproduces, where the mixed case had
  dropped them; the log no longer asserts that a changed failing set "points
  outside the tree", a cause the detector never measured; and
  `parse_failed_node_ids` now reads a node id up to pytest's ` - <reason>`
  separator rather than to the first space, because `\S+` collapsed
  `test_v[hello world]` and `test_v[hello there]` onto one truncated id - cosmetic
  while ids only labelled a re-run, a false "reproduced" once sets are compared.
  Each fix carries a regression that fails against the code before it. The sixth
  finding - the suite-summary parser in `steps.py` has the same `or` shape - is
  deferred to #939 because its fix changes the #621 / #900 semantics.

- **2026-09-07 - `flow-wave-mailbox` reported a dead watch as `armed`**
  (issue #801) - `watch --status` printed
  `(state: armed); 0 live watcher process(es)`: two halves of one line
  contradicting each other, with the reassuring half leading. The state came
  from the `.watch-<role>` heartbeat **stamp** alone, and a stamp is only as
  fresh as the last **wake** - while the watch is one-shot, delivering one
  message and exiting. For the whole stale window after a watch fired and died,
  every surface reported `armed` about a role that was deaf.

  Three sessions went silently deaf in one `docker-list` wave on 2026-09-07.
  The orchestrator broadcast "check `--status`; if it is still holding, do
  nothing" to three workers on the strength of that word. Worker-C held a Step-3
  gate request unheard for ~50 minutes and was found only because a human asked
  "what about worker C", then went deaf a second time immediately after
  reporting a PR done - self-reporting "standing by idle" while its next
  assignment sat unseen in its box. Worker-A sat blocked on a ruling that was
  already written, and the orchestrator's own watch died repeatedly.

  The state is now **fused** from the live watcher count and the stamp: `armed`
  (watcher live, stamp fresh), `stale` (watcher live, stamp not refreshing -
  hung or stopped), `dead` (a stamp with no live watcher - the case that read
  `armed`), `absent` (never armed), and `unknown` when the process table cannot
  be enumerated, which is never rounded down to zero. The heartbeat age is still
  reported in every state: separating "died just now" from "died an hour ago" is
  what the stamp is genuinely good for, and all it was ever trustworthy for.

  `list` gains a `WATCHERS` column and `watches[].watchers` in `--json` (`null`,
  never `0`, when unreadable), with separate `DEAF:` and `UNKNOWN:` advisories -
  kept apart because `unknown` is not a claim that nobody is listening, it is
  the refusal to make either claim. The `/flow:register` roster renders
  `watch=DEAD(0 watchers)` and `watch=UNKNOWN`, and counts both into
  `FLOW_WAVE_WATCH_UNARMED` and the `WATCH:` summary, where only
  `absent`/`stale` counted before.

  Making the count load-bearing exposed two counting defects, both the #792
  item-5 failure in new clothes: a `watch --status` query shares the watcher
  argv shape but watches nothing, so it was counted as a live watcher - enough
  to make a concurrent real arm refuse as a `duplicate` against a process that
  was only a question; and a command-substitution subshell is forked, not
  exec'd, so it inherits the watcher's argv verbatim and one live watcher read
  as up to four while it ran its own poll. Both are now excluded structurally:
  `--status` in argv disqualifies, and any match whose parent also matched is a
  subshell of a watcher rather than a second one.

- **2026-09-07 - delegated-model lanes reported success on failed runs**
  (issue #798) - every local/delegated lane (`/qwen:*`, `/gemma:*`,
  `/codex:*`) decided whether a run had failed by testing `$?` against zero,
  and in all six command documents that test could not observe the CLI's exit
  status. A dead endpoint, a timeout, or an API error therefore read as a
  completed task, and `/*:auto` marched on into review, quality gates,
  `/flow:finish` and `/flow:merge` on an empty diff.

  Three independent causes, and the third is the one no exit-code fix reaches.
  `... | tee "$OUT"` makes `$?` the status of **tee**, not the CLI; `pipefail`
  was set nowhere (grepped: zero hits across all three lanes), so the
  documented `exit 124 = timeout` branch was literally unreachable. In the
  three `auto` files the invocation and the check sat in **separate fenced
  blocks with prose between them** - separate shells, so `$?` had no
  relationship to the run at all and merely reflected whatever ran last in the
  new shell. And the Qwen CLI reports success on a failed run outright:
  verified 2026-09-07 against an unreachable endpoint
  (`@qwen-code/qwen-code` 0.15.10), `EXIT=0`, `subtype: "success"`,
  `is_error: false`, `num_turns: 1`, with the only evidence of failure being
  `[API Error: Request timeout after 154s...]` inside the terminal `result`
  string.

  All six documents now redirect rather than pipe, and capture the exit code
  in the **same** fenced block as the invocation. `scripts/delegated-run-check.sh`
  then judges the payload the run produced, because a clean exit is not
  evidence on these lanes - it reports `timeout`, `api-error`, `output-empty`,
  `error-payload`, `no-turns` and `no-tool-use` signals with a
  `DELEGATED_RUN_STATUS: success|failure` verdict. The three `auto` lanes pass
  `--expect-tools`, which promotes a tool-free run to a failure: they
  delegated an implementation, so a run that touched nothing wrote no code.
  They also now fail **closed** on an empty diff, at Step 4 and again at Step 7
  - counted with `git status --porcelain`, so a model that only added files is
  not killed as having changed nothing.

  Two decisions are worth stating. The helper is deliberately **not fail-open**,
  unlike every other advisory in the flow family: it exists because an
  unassessable run was being reported as a success, so an unreadable stream
  reports `failure` rather than shrugging. And the `[API Error` check parses
  JSON per line and anchors to the start of a known payload field - a bare grep
  would match the model's own prose, turning a guard against false success into
  a source of false failure.

  `/codex:auto`'s quality-gate fix loop carried the same `| tee` shape and is
  fixed too, so a silently failed retry can no longer burn both attempts and
  then report the original gate failure as the diagnosis.

  A cross-model review (Codex `gpt-5.5`) of this change caught six defects in
  it, three of which would have made the check WORSE than none - failing runs
  that succeeded. The helper recognized only `tool_use`-shaped events, so every
  successful `/codex:auto` run (which signals work as `command_execution` /
  `file_change`) would have failed as tool-free; a recursive error scan made a
  DENIED tool call fatal, though a denied command is the `/gemma:auto` fence
  working as designed; and matching `[API Error` anywhere meant a model quoting
  the banner read as a failed run. Format facts are now verified against
  redacted slices of five real captures in `tests/fixtures/delegated_runs/` -
  including the original 2026-09-07 incident - rather than assumed. The review
  also found the helper invocation itself sitting in a separate fenced block
  from the variables it referenced: this change's own defect, one level up. The
  six documents now invoke it bare with literal values, which the pins enforce.
  Two review suggestions were NOT taken as given: requiring a terminal event
  unconditionally would have failed 2 of 5 real codex captures, so that signal
  is gated on `--expect-tools`. Found while
  diagnosing why `/qwen:*` had been pointed at an offline MacBook: the endpoint
  had been wrong long enough to matter, and nothing surfaced it, because the
  harness reported success throughout.

- **2026-09-06 - flow-wave-mailbox: seven ways `watch` reported confidently
  and wrongly** (issue #792, follow-on to #778) - found across the
  `kyle-completion` wave (2026-09-05) by 8 workers and a critic, each hitting
  a defect rather than reading the script. `watch` used to consume-by-default:
  arming with 42 unread across six inboxes printed one message and advanced
  every cursor to the end, marking 41 messages read without ever showing them.
  There is no default now - `watch` requires an explicit `--peek` or
  `--consume`, and prints a `NOTE -` line up front when it fires on mail that
  was already unread at arm rather than a fresh wake. A one-shot `watch`
  also made a bare unread count undiagnosable (zero meant both "just woke"
  and "blind"); `watch --status` reports the heartbeat plus a
  `re-armed: yes/no` verdict from a corrected, self-excluding live-watcher
  count (the old `pgrep -cf` shape double-counted a background launcher's
  `bash -c` wrapper and the measuring pipeline itself - published counts
  were uniformly 2x reality). `watch` now refuses a second live watcher on
  the same role+wave (exit 4, `duplicate`) instead of letting them
  accumulate silently and compete for the same mail. `read --from <role>`
  narrows the orchestrator's drain to one correspondent's inbox, and a
  consuming orchestrator-wide read run non-interactively now refuses without
  an explicit `--out FILE` destination, closing the gap that once destroyed
  13 messages' content in one piped command. Documented, not code-fixed: a
  watcher launched from a since-removed worktree can print its mail and then
  have a harness's trailing `pwd -P` report exit 1 anyway - the discriminator
  is in the captured output (mail present means delivered), not the exit
  code, since that trailing command runs after this script has already
  exited. `codex/skills/flow-register/scripts/` and
  `codex/skills/flow-wave/scripts/` mirrors resynced; `register.md`/`wave.md`
  examples updated to the required `--consume`.

- **2026-09-05 - the delegated drivers' Step 3/8 gate has no bypass either**
  (issue #784) - `/codex:auto`, `/qwen:auto` and `/gemma:auto` kept the
  invoker-typed `--yes` / `--auto-approve` that #774 shipped their gate with,
  hours before #775 removed every bypass from `/flow:auto`'s equivalent gate.
  That left a split standard across four gates in one repo, not a design.

  #774's flag was the right call at the time: it shipped a gate where there had
  been none, and a flag the caller chooses is strictly better than the trailer
  channel it declined to propagate. #775 then established that invoker-typed is
  not the bar - a flag is passed *before* the Step 2 plan report exists, so it is
  standing consent to whatever plan the run later produces rather than an
  approval of the plan. That argument is not specific to ELI5, so it now applies
  here: the flags are recognized and refused out loud, the trailer channel stays
  unread, and `auto-approved (--yes)` leaves the Step 3/8 report line.

  `/gemma:auto`'s OpenCode `--auto` flag is untouched and stays - it governs tool
  approval *inside* Gemma's own run, which #774 was careful to distinguish from
  the orchestrator-level gate and which this change preserves.

  `tests/test_delegated_driver_gates.py` now forbids the escape hatch it used to
  require, importing the block splitter and grant/refusal vocabulary from
  `tests/test_eli5_gate_not_bypassable.py` so there is one implementation of
  "named, but not honored" rather than two that drift silently. Verified
  non-vacuous: 9 cases fail against the pre-change drivers.

- **2026-09-05 - the ELI5 gate has no bypass** (issue #775) - `/flow:auto`'s
  Step 3 is the only checkpoint between reading an issue and writing code, and
  it could be skipped three ways: `--yes`, its `--auto-approve` alias, and an
  `eli5: auto-approve` trailer read from the issue body or the HEAD commit
  message. All three are removed.

  The trailer was the channel no invoker controlled. An issue body is written by
  whoever filed the issue - in a fleet, routinely another agent - and on a
  worktree freshly branched off main, HEAD *is* main's tip commit, written by
  whoever merged last. One merged commit carrying the trailer disarmed the gate
  for every later run branched from that tip, across unrelated issues and
  unrelated sessions, with no flag passed and no invoker at fault. The issue
  measured this as latent; in CPP it was already live on both channels. Main's
  tip when #775 was filed was `dbf72bf` - the commit that closed #774 by
  *declining* to propagate the trailer to the delegated drivers - and it
  contains the literal string, as does the body of #775 itself. The run that
  implemented this fix would have been auto-approved twice over.

  The flags go with it under one structural argument covering all three: a
  bypass is chosen before Section C exists, so it can never be an approval **of**
  the plan, only standing consent to whatever plan the run later produces.
  `--yes` / `--auto-approve` stay recognized, and are refused out loud rather
  than ignored silently; the trailer is not read at all. `auto-granted` leaves
  the Step 3 report vocabulary entirely, since a field that can still be
  produced means something can still skip the gate.

  A fourth channel the issue did not name is closed too: the governance ladder
  let **Tier 1 (Surgical)** auto-approve by change size. Scope is a dial for
  spec ceremony, not a reason to implement a plan nobody approved
  (`project/init.md`, `.specify/memory/constitution.md`,
  `ISSUE_DRIVEN_DEVELOPMENT.md`).

  The rule lives in eli5.md's **vendored core**, so it is the gate's own
  behavior rather than a CPP-local override that the next re-vendor would
  discard. Canonical `cooneycw/eli5-gate` was updated first (commit `6b10d79`,
  a breaking change there too) and re-vendored here via `make eli5-revendor`,
  which moved the core and its manifest pin together;
  `tests/test_eli5_gate_not_bypassable.py` (17 cases) pins the result. Naming a
  removed channel is allowed - both are named on purpose, so a future editor
  reinstates one deliberately rather than by accident - but describing one as
  functional turns the suite red. Following #772's lesson, a nearby negation is
  not enough to vouch for a block: the pre-change text carried "to proceed
  without pausing" and "Auto-approve never overrides" in the same paragraph, so
  the guard requires the absence of a grant phrase as well as the presence of a
  refusal. Verified non-vacuous - 15 of 17 cases fail against the pre-change
  tree, the two that pass being tokens those files did not yet contain.

  Note the deliberate contrast with the delegated drivers (#774), which keep an
  invoker-typed `--yes` for their own `Step 3/8: Approve` gate.

- **2026-09-05 - `gh-pr-merge.sh` re-checks the base after waiting for required
  checks** (issue #767) - `/flow:auto` synced and re-gated before invoking the
  helper, but a busy repository could advance `origin/main` during the helper's
  several-minute required-check wait. The checks then went green for a tree
  that was no longer the tree the squash would land, ending in a late merge
  conflict after the caller's stale-base guard had already passed. The helper
  now snapshots the fetched full remote base ref before the non-admin wait and
  re-fetches it afterward. An unchanged tip, or a new tip already contained in
  `HEAD`, proceeds; unreadable snapshots fail open with
  `GH_PR_MERGE_BASE_MOVED: skipped`. A new tip not contained in `HEAD` prints
  both SHAs and exits 6 as a clean pre-review, pre-squash stop, leaving the PR
  open for sync, re-gate, push, and retry. `--allow-base-move` is the loud
  per-invocation override, while explicit `--admin` skips the guard with the
  waits it already bypasses. `/flow:auto` and `/flow:merge` document exit 6 as
  a first-class clean stop and name the full recovery path.

- **2026-09-05 - `/flow:auto` Step 8 verifies CI by commit SHA, not by grepping a
  shared pipeline list** (issue #766) - Step 8 was the last un-helpered step in
  the flow: it inlined a `curl`+`jq` Woodpecker lookup gated on
  `WOODPECKER_API_TOKEN` already being exported, which it usually is not because
  the token lives in an AWS secret. Left to improvise, a run grepped
  `woodpecker-cli pipeline ls` and reported `STATUS=failure` from an unrelated PR
  pipeline belonging to a **different concurrent session** while its own pipeline
  was still queued (kyle flow:auto #516). New `scripts/flow-ci-status.sh` selects
  the pipeline whose `.commit` equals the SHA, fetches the token from AWS Secrets
  Manager when it is not exported (never echoing it, never putting it in argv),
  names the failed **steps** so a red `deploy` is distinguishable from a red
  `test-unit`, supports `--wait` / `--event` / `--exit-code`, and falls back to
  GitHub Actions. It is fail-open - no credentials, network, provider or checkout
  yields `unknown` and exit 0 - so CI verification can never block a flow it
  cannot assess. Registered in the helper family and the permission allowlist so
  it runs prompt-free at the stable `~/.claude/scripts/` path.

- **2026-08-11 - `mcp-drift.py` no longer reads an unreadable docker socket as
  an empty host** (issue #673) - `docker ps` refused for permission emptied the
  container inventory silently, so every curated server classified `ABSENT` and
  the report printed `No orphaned Docker MCP servers detected.` on a host where
  `sudo docker ps` showed two retired containers running; `/cpp:update` relayed
  that as a positive finding. A refused read is now its own state: every curated
  server is `UNKNOWN`, the clean banner is replaced by a `DOCKER UNREADABLE`
  block naming the error, and the exit code is a **new 3** - distinct from 0
  (clean) and 1 (orphans found), so `/cpp:update` Step 6c, `/cpp:status` and
  `scripts/drift-detect.sh` branch on "could not assess" instead of on silence.
  A permission-shaped refusal is retried once via non-interactive `sudo -n
  docker` (`--no-sudo` opts out); when that retry is what succeeded, `--plan`
  and `--teardown` both carry the `sudo -n` prefix so the elevation is visible
  before confirmation. A **missing** docker binary stays a clean read - nothing
  runs under a runtime that is not installed, and CPP has shipped none since
  #469 - but is now named in the report rather than passing silently. New third
  status `NAME COLLISION` covers what the #520/#634 container-provenance guards
  cannot see: a would-be orphan whose declared port answers on localhost, or
  which a live `claude`/`codex` registration targets, is reported with its
  evidence and hard-refused for teardown instead of being called an orphan.

### Changed

- **2026-08-11 - CPP plugin-marketplace distribution retired** (issue #662,
  ADR 0005) - removed `.claude-plugin/`, all 15 `plugins/<family>/` trees, and
  `scripts/plugin-sync.sh`. The package stamp did not move with command content,
  so `/plugin update` refreshed the marketplace clone while executed caches
  remained stale; the model had no bulk reconciliation path. Existing installs
  should run `/plugin uninstall <family>@cpp` for all 15 families. The tiered
  `/cpp:init` + `/cpp:update` symlink command surface returns as canonical via
  issue #663. External marketplaces and Claude Code's native `/plugin` remain
  supported for third-party content.

### Added

- **Installed-plugin-vs-checkout drift detection** (issue #622) - the copy of a
  command the Skill tool loads is not the copy this repo maintains.
  `/plugin install <family>@cpp` snapshots the commands into `~/.claude/plugins/`
  and that snapshot moves only on re-install, while the checkout moves on every
  pull. Nothing compared the two, so a box sat 15 commits / 7 days behind in
  silence: on `flow:auto #65` the session ran the **pre-#595** verifier
  invocation, re-diagnosed a bug #595 had already fixed on 2026-07-24, worked
  around it, and was about to file a duplicate issue for it. Among the 15 commits
  it did not have: #595, #610, #577, #613, #617 - every one a fix for friction
  the stale session was still exposed to. The failure is worse than ordinary
  staleness because the install is **split** and the halves drift independently:
  `~/.claude/scripts/` was current (the #597 worktree claim fired correctly in
  Step 1 of the same run) while the markdown driving those helpers predated #597
  landing, so the run got new helpers driven by old instructions with no signal
  in either direction. New **`scripts/install-drift.sh`** compares the
  marketplace clone by commit distance - resolved in the CHECKOUT, which has both
  ends of the range, since the clone was fetched at install time and does not -
  the version-stamped plugin cache by per-file content parity (no git there at
  all, and it is the copy sessions actually execute), and the host helpers, so
  the SPLIT case is named explicitly rather than left to be inferred from a
  symptom that reads as a helper bug. It is read-only, network-free, and treats
  `skipped` as a first-class non-failing answer for a marketplace-only host with
  no checkout and a checkout-only host with no plugins. The opt-in SessionStart
  reminder (`scripts/hook-pending-retro.sh`, #530) now carries it as a **second,
  independent** advisory - gating it on pending retro material would hide it on
  exactly the clean boxes most likely to be running week-old commands - fail-open
  past a missing, failing or slow check and suppressible alone with
  `CPP_HOOK_SKIP_INSTALL_DRIFT=1`. `/cpp:update` gains **Step 7.10**, which
  reports the gap and names the stale command files, and is explicit that it
  cannot fix that half: a `/plugin` install is refreshed by `/plugin update`, not
  by `/cpp:update`. Also `make install-drift-check` / `install-drift-list` and an
  allowlist rule for the read-only helper; deliberately NOT part of `make verify`,
  since it inspects HOME and a CI container legitimately has no install at all.

- **Flow plugin is self-sufficient for marketplace-only installs** (issue #590)
  - the flow commands invoke ~14 helper scripts that only the repo-local
  `/cpp:init` / `/cpp:update` installer ever placed at `~/.claude/scripts/`, so
  a `/plugin install flow@cpp` user with no CPP clone hit exit 127 at Step 1 of
  `/flow:start` and `/flow:auto` (and silently lacked the whole #578 cross-repo
  lane, which lives inside `flow-start-resolve.sh`). `plugins/flow/scripts/` now
  bundles the load-bearing family via `plugin-sync` `EXTRA_FILES` - the same
  mechanism `secrets` uses for its masking hook - and a new **`/flow:repair`**
  (`scripts/flow-helpers-install.sh`, also bundled) installs it to
  `~/.claude/scripts/`, the stable path the #581 allowlist rules match;
  bundling alone would have traded exit-127 breakage for a prompt on every
  helper call. The installer symlinks from a CPP checkout (following `git pull`
  like `/cpp:init` Tier 2) and copies from a plugin bundle (a symlink into a
  version-stamped plugin cache would dangle at the next upgrade), with
  `--check` reporting `ok|missing|stale` read-only. `/flow:doctor` now calls
  that check, hard-FAILs on a missing helper when no checkout exists to fall
  back to, and surfaces stale copies after a plugin upgrade; `/flow:help` gains
  a Prerequisites section; `/flow:auto` and `/flow:start` name
  `${CLAUDE_PLUGIN_ROOT}` and `/flow:repair` in their exit-127 fallbacks.
  Recorded as the ADR 0001 amendment 2026-07-19. flow plugin 1.0.0 -> 1.1.0.

- **Top-level commands folded into families + discovery-completeness gate**
  (issue #582) - the six loose top-level commands shipped in NO plugin and NO
  Codex skill because both generators discover sources via
  `.claude/commands/<family>/*.md` only (field-confirmed: `/project:next` was
  "Unknown skill" on a clean plugin-only install). Disposition (a), recorded in
  the ADR 0001 amendment (2026-07-18): `project-next`/`project-lite` ->
  `project/next.md`/`project/lite.md` (`/project:next`, `/project:lite`);
  `dockers`/`happy-check`/`load-best-practices`/`load-mcp-docs` -> the `cpp`
  family (`/cpp:dockers` etc., so the cpp plugin is no longer help-only; the
  init/status/update installer exclusion is unchanged). The cpp plugin bundles
  `docs/reference/CLAUDE_CODE_BEST_PRACTICES_FULL.md` so
  `/cpp:load-best-practices` works without a CPP checkout. Both `--check` gates
  now fail on any top-level `*.md` (unless in an explicit, empty-by-design
  `TOP_LEVEL_EXCLUDE`) and on family dirs absent from `FAMILIES` +
  `UNPACKAGED_FAMILIES` (`spec`; `codex` on the Codex surface), tests pin the
  gate plus help-consistency (family help.md may only advertise commands that
  exist) and the retirement of the six bare invocations, and
  `scripts/commands-mirror-sync.sh` (+ `/cpp:update` Step 7.8) guards
  out-of-repo commands mirrors like `~/Projects/.claude/commands/`. Version
  7.3.0 -> 7.4.0 (user-facing invocation renames).

- **Explicit Codex-skill drift gate** (issue #556, CPP side of the pull-model
  cutover) - `.woodpecker.yml` gains a dedicated `codex-skills-check` step
  (`python3 scripts/codex-skill-sync.py --check`) so a `codex/skills/` tree left
  out of sync with its `.claude/commands/` source fails CI loudly on its own
  line, not just via the pytest suite. ADR 0001 section 5 now records the
  reconcile rule (edit the SoT in `.claude/commands/`, never a generated copy)
  and the PULL consumption model: codex-power-pack vendors `.claude/commands/` +
  `scripts/codex-skill-sync.py` (codex-power-pack#75), so the harness transform
  is versioned with the generator; CPP never pushes into codex-power-pack.

- **Codex SKILL.md skill generation** (issue #555, companion to codex-power-pack
  epic cooneycw/codex-power-pack#64 story B1) - `scripts/codex-skill-sync.py`
  evolves the flat custom-prompt surface into per-command Codex skills under
  `codex/skills/<family>-<cmd>/`: SKILL.md frontmatter with JSON-escaped
  name/description (trigger words front-loaded for Codex's truncated skill
  lists), a generated harness-adaptations block translating detected
  Claude-only constructs (native worktrees, AskUserQuestion, MCP tools,
  `/plugin` refs, CLAUDE.md paths), progressive disclosure (long bodies split
  to `reference.md`), and referenced helper scripts bundled byte-identical.
  Same ownership rules as the sibling generators: GENERATED markers only,
  hand-curated skill dirs untouched, git-free `--check` pinned in CI by
  `tests/test_codex_skill_sync.py`. `make codex-skills`/`codex-skills-check`
  added; `make codex-init` installs the skill surface to `~/.codex/skills/`.

### Changed

- **Retired the deprecated flat `codex/prompts/` Codex surface** (issue #556) -
  the generated flat prompts, `scripts/codex-prompt-sync.py`, the
  `codex-prompts`/`codex-prompts-check` Make targets, and
  `tests/test_codex_prompt_sync.py` are removed; the `codex/skills/` surface
  (#555) is the only Codex output. The hand-curated `/cpp-memory` prompt moved
  to `codex/cpp-memory.md` (out of the retired dir; `install-memory-harness.sh`
  repointed). The `/flow:auto` + `/flow:finish` post-merge re-sync (#506) and the
  `flow-stale-check.sh` hint now regenerate `codex/skills/` via
  `codex-skill-sync.py` instead of the retired prompt generator, extending the
  sibling-merge drift guard to the surviving surface.

### Fixed

- **The `finish`/`check` quality gates run typecheck, so a green gate means a
  green CI again** (issue #617) - `/flow:auto` Step 6 reported
  `FLOW_FINISH_GATE: ok`, the PR opened, and CI then failed on **typecheck**, a
  step the local gate never ran (hit twice in agentic-poker, `flow:auto #98` and
  `#176`, both after the PR was already public). The audit the issue asked for
  found all four shipped CI templates run exactly lint + test + typecheck and
  `PipelineConfig.branches["pr"]` defaults to the same three, so typecheck was
  the only missing step - but it was missing in FOUR places, not the one the
  issue named: `BUILTIN_PLANS` in `lib/cicd/steps.py`; `generate_manifest()` in
  `lib/cicd/manifest.py`, which built a typecheck **step** and referenced it
  from no plan; CPP's own `.claude/cicd_tasks.yml`, carrying the same dead
  step; and the `make lint` + `make test` fallback in
  `scripts/flow-finish-gate.sh`. The last three are load-bearing because the
  runner **prefers** `.claude/cicd_tasks.yml` and only falls back to
  `BUILTIN_PLANS` when no manifest exists - so the issue's proposed fix, applied
  to the built-ins alone, would have been a no-op for CPP itself and for every
  manifest-carrying project. That was caught by dogfooding rather than reading:
  with the built-ins fixed the gate still reported `3/3` steps
  (`FLOW_GATE_CPP_DIR=<worktree>` runs the gate against the worktree's own
  runner + manifest), and reports `4/4` with `typecheck: SUCCESS` now.
  `/flow:check` ran lint + test inline with no typecheck and had the gap
  independently of the runner; it gains a Step 3b and a results-table row. Every
  step is `skip_if`-guarded on its Makefile target, so a repo with no
  `typecheck:` target is unaffected - the contract lint and test already had.
  The tests pin the invariant rather than the one step:
  `TestPlansCoverCITemplates` parses the shipped CI templates and asserts the
  plans cover every `make` target they run, `TestFinishGateFallbackParity`
  asserts the shell fallback matches the plan, and
  `TestManifestPlansIncludeTypecheck` covers the generator and CPP's own
  manifest - so a step added to the templates can no longer silently skip the
  local gate.

- **`gh-pr-merge.sh` no longer refuses to merge over contexts it could not
  enumerate** (issue #610) - the #577 required-check wait read ONE endpoint
  (classic branch protection) and discarded gh's exit code. `gh api` prints an
  error body on STDOUT with `--jq` unapplied, so a 404
  `{"message":"Branch not protected"...}` was mapped straight into the
  required-contexts list; the wait then polled ~10 minutes for a context named
  after the JSON itself and hard-stopped. It fired two ways - on a repo with no
  protection, and on one whose `main` is guarded by a repository **ruleset**,
  which the legacy endpoint cannot see. The ruleset case was the worse of the
  two: the check genuinely was required, it had already passed, and the helper
  still refused. Measured cost in agentic-poker alone: **25 `/flow:auto` runs
  over six days, ~4h of wall-clock**, every one worked around by hand with
  `gh pr merge --squash`. Resolution now unions both mechanisms
  (`/branches/{b}/protection/required_status_checks` and
  `/repos/{o}/{r}/rules/branches/{b}`) and counts only a 2xx as data, giving
  three states: `declared` (wait, exactly as #577), `none` (a source answered
  and nothing is required -> skip the wait outright), and `unresolved` (neither
  readable -> the checks the PR itself reports decide: green merges, RED is
  still a hard stop, pending waits then fails open). Failing open is safe
  because GitHub enforces a ruleset server-side at squash time, so a plain
  squash cannot bypass the posture - the client-side wait is defence in depth,
  not the gate (ADR 0004 amendment). The `--admin` break-glass and the hard
  stops for genuinely red or genuinely missing declared checks are unchanged.
  The issue's secondary claim - that the helper exits 0 while refusing - did not
  reproduce on any refusal path; a test now pins non-zero on all five.

- **Friction ledger attributes Claude captures as `harness=claude`** (issue #563,
  completing #557) - #557 added the `harness` dimension end to end, but the Claude
  capture side never set it, so every flow-captured and permission-census row
  landed `unattributed` and the retro "By harness" split was empty in practice (a
  drain of an 855-row buffer reported `{unattributed: 855}`).
  `scripts/friction-log.sh` now defaults an unset harness to `claude` when
  `$CLAUDECODE` is set, mirroring `resolve_harness()`'s precedence (flag ->
  `$CPP_HARNESS` -> `$CLAUDECODE` => `claude` -> empty), and
  `scripts/hook-permission-census.sh` passes `--harness claude` explicitly (the
  census is a Claude Code PermissionRequest hook by construction). A plain-shell
  caller with none of the three signals still records an empty harness, so the
  change is backward compatible.
- **`/cpp:update` re-reads itself after the pull** (issue #545) - the command is
  self-modifying: Step 3 pulls the CPP repo, and that same pull can change
  `.claude/commands/cpp/update.md` itself, leaving the model executing the
  **pre-pull** steps it loaded into context against a repo the pull already
  changed (a removed step run against a deleted script, a renamed step acting on a
  changed tree). A new **Step 3.5 (Re-read Self)** diffs the command across
  `ORIG_HEAD..HEAD`, prints the self-diff when the pull touched it, and directs the
  model to STOP following the in-context copy and re-read the on-disk command
  before continuing with Step 4 onward. Uses `ORIG_HEAD` (set by `git pull`) so no
  variable needs to survive between bash blocks; relies only on already-allowed
  `Bash(git:*)`.
- **`/cpp:update` no longer reports a stale version** (issue #544) - Steps 2/3
  derive the version from CLAUDE.md's `Current version:` line (the maintained
  source of truth), falling back to the newest bracketed CHANGELOG release,
  instead of grepping the CHANGELOG head - where a digit-less `[Unreleased]`
  block made the grep fall through to the previous release and print a
  misleading no-op like "Updated: v7.2.0 -> v7.2.0" for a real 19-commit
  upgrade. A same-version pull now reports the commit movement and points at
  the `[Unreleased]` delta explicitly. Also promoted the accumulated
  `[Unreleased]` block below to `[7.3.0]` so CHANGELOG and CLAUDE.md agree.

## [7.3.0] - 2026-07-04

### Added

- **Plugins now bundle the masking hook and the second-opinion MCP pointer**
  (issue #479, Phase B3 of ADR 0001) - the `secrets` plugin ships the
  PostToolUse output-masking hook (`hooks/hooks.json` plus a plugin-local copy
  of `hook-mask-output.sh` resolved via `${CLAUDE_PLUGIN_ROOT}`), so a plugin
  install masks credentials with no host script setup, and the
  `second-opinion` plugin ships the `.mcp.json` streamable-http client pointer
  matching the repo-root one (#469). The SessionStart staleness hook is
  deliberately NOT bundled (obsoleted by `/plugin` update handling; retires
  with the legacy surface in B4). `scripts/plugin-sync.sh` gains per-family
  extra-artifact sync so the bundled script copy is drift-guarded like the
  command bodies.

### Removed

- **Retired the dual command/skill surface (issue #480, Phase B4 of ADR 0001)** -
  now that all 15 families install via `/plugin` (parity guarded by
  `scripts/plugin-sync.sh` and `tests/test_plugin_marketplace.py`), the legacy
  global-skill mirror machinery is gone. Deleted `scripts/flow-skill-sync.py`
  (the `~/.claude/skills/flow-*` mirror generator), `scripts/skill-drift.py` and
  `.claude/deprecated-skills.yaml` (the mirror drift/prune tooling), and the B1
  `scripts/plugin-flow-sync.sh` shim (superseded by `plugin-sync.sh`). Removed
  the `.claude/skills` symlink paths from `/cpp:init|update|status` and the
  `/cpp:update` skill-drift prune step (renumbering the later Step 7.x steps),
  and dropped the flow-mirror re-sync blocks from `/flow:auto|finish|merge` plus
  the mirror-drift check from `/flow:doctor`. `.claude/commands/<family>/*.md`
  stays the permanent single source of truth. KEPT (not packaging drift, per ADR
  resolution 2): `scripts/mcp-drift.py`, the Docker/host portions of
  `scripts/drift-detect.sh`, and `.claude/bootstrap.yaml`. The live host
  `~/.claude/skills` mirror is left in place (a B5 / `/cpp:update` concern);
  follow-up #506 rewires the post-merge re-sync onto `plugin-sync.sh`.

### Changed

- **`gh-pr-merge.sh` handles branch-protection blocks on owner merges**
  (issue #517) - on branch-protected `main` (the #449 posture: PR + review + CI
  required), a repo owner's squash was rejected by GitHub until it was re-run
  manually with `gh pr merge --squash --admin`. The helper now accepts an opt-in
  `--admin` flag (forces the override from the first attempt) and, when a squash
  fails with a branch-protection message, the caller did not pass `--admin`, and
  the actor is a repo admin (`gh repo view --json viewerPermission`), retries the
  squash once with `--admin`. The override is bounded to a single retry, never
  fires for a non-admin or a non-protection failure, and the post-merge
  MERGED-state check stays authoritative. No caller change is needed - the
  `/flow` merge paths pick up the auto-retry transparently.
- **eli5 gate report depth floor + /flow:auto full-spec load** (issue #509) -
  the vendored eli5 core (re-vendored from canonical cooneycw/eli5-gate
  `f2a0b2e`) now sets an explicit depth floor: Section B must enumerate the
  actual commit SHAs / PR numbers / issue numbers inspected (or an explicit
  "none"), Section C must list every file on its own numbered line with a scope
  estimate and a named risk, and the output template is a floor, not a ceiling,
  regardless of the model's verbosity profile. `/flow:auto` Step 3 no longer
  points only at the repo-relative `.claude/commands/flow/eli5.md` (absent in
  non-CPP projects, which silently degraded runs to the condensed inline
  summary); it now loads the full gate spec from whichever installed surface
  exists (global `flow-eli5` skill, `flow` plugin command, or the repo file)
  and mirrors the depth floor in its orientation bullets. Global skill and
  plugin mirrors regenerated.
- **Browser automation migrated to upstream `@playwright/mcp`** (issue #423) -
  `/qa:test` and the `browser-tiered` skill now drive the official Microsoft
  `@playwright/mcp` server instead of CPP's fork. The server is registered by
  `/cpp:init` as an npx/stdio MCP (no container, no `browser` compose profile);
  it exposes one implicit browser context per connection, so the old
  `create_session`/`session_id`/`close_session` calls are gone. Named concurrent
  sessions - a feature no CPP consumer used - move to the separate
  `browser:session` wrapper skill (#421). Version bumped to 7.3.0.

### Removed

- **Retired `mcp-second-opinion` + `aws-secrets-agent` and CPP's entire Docker MCP
  runtime** (issue #469) - the multi-model code-review server moved to its own
  external repo (https://github.com/cooneycw/mcp-second-opinion), so CPP now consumes
  it as a client via a root `.mcp.json` (streamable-http `127.0.0.1:8080/mcp`)
  instead of building it. Because second-opinion was the last containerized MCP
  server, this removed the whole Docker runtime: the `mcp-second-opinion/` and
  `aws-secrets-agent/` directories, all three `docker-compose*.yml` files, every
  `make docker-*` target + `docker-secrets-check` + the compose-based
  `deploy`/`docker-refresh` chain (`make deploy` is now an informative no-op), the
  `.woodpecker.yml` compose-policy / image-security / runtime-smoke stages (dropping
  the second recurring Trivy CVE drift tax), the `renovate.json` image pins, and the
  Docker smoke/guard scripts (`runtime-smoke.sh`, `fake-secrets-agent.py`,
  `check-docker-aws-env.py`, `docker-health-check.py`,
  `docker-refresh-transactional.sh`, `assert-prod-env.sh`, `check-aws-secret-keys.py`,
  `ci-docker-login.sh`) plus their tests and `docs/AWS_SECRETS_SIDECAR.md`.
  `mcp-evaluate` stays (it reaches second-opinion over HTTP). Added both components to
  `.claude/deprecated-mcps.yaml` - deliberately with NO registration entries for
  `mcp-second-opinion`, since the new external server reuses that registration name -
  so `/cpp:update` offers a user-confirmed teardown of any leftover container or
  image; `scripts/mcp-drift.py` now treats a missing compose file as a known-empty
  service set so that teardown still fires post-removal. `.claude/bootstrap.yaml`
  drops the Docker/AWS prerequisites (only `jq` remains).

- **Retired the `mcp-playwright-persistent` server** (issue #423) - deleted the
  823-line server, its Dockerfile, deploy scripts, the `browser` compose
  service/profile, its Woodpecker image-security + hadolint gate scope (dropping
  one of the two recurring Trivy CVE drift taxes), and its `renovate.json` /
  `pyproject.toml` / `drift-detect.sh` entries. Added it to
  `.claude/deprecated-mcps.yaml` so `/cpp:update` offers a user-confirmed
  teardown of any leftover container, image, or registration on existing hosts.

### Added

- **Concurrent live-driver guard on the /flow:auto resume path** (issue #503) -
  `scripts/flow-live-driver-guard.sh` inspects the dirty-file mtimes in a
  worktree that `/flow:auto` is about to resume into and reports
  `FLOW_LIVE_DRIVER: suspected` when any file was modified within a freshness
  window (default 30m, `--threshold-minutes N`), the signature of ANOTHER live
  session mid-implementation in that checkout. On a box running several Claude
  sessions this stops a second driver from entering a worktree the first still
  owns, whose Step-7 cleanup could then delete the first driver's cwd. The guard
  is advisory and fail-open (exit 0 unless `--exit-code`); Step 1's "Worktree
  exists" branch now runs it plus `gh pr list --head "$BRANCH"` and requires
  explicit confirmation before entering when either flags a hazard. Pinned by
  `tests/test_flow_live_driver_guard.py`.

- **Multi-harness skill generation** (issue #446, epic #417 Phase C) - surviving
  CPP command families are now consumable from Codex CLI off the same single
  source Claude Code uses (`.claude/commands/<family>/*.md`, ADR 0001 section 5).
  `scripts/codex-prompt-sync.py` emits checked-in Codex custom prompts under
  `codex/prompts/<family>-<command>.md` (Codex `/<family>-<command>`): YAML
  frontmatter stripped, `/family:cmd` cross-references rewritten to their Codex
  names, and a harness note prepended when a command references Claude-only
  surfaces. `--check` is the drift gate (pinned by
  `tests/test_codex_prompt_sync.py`), `--write` regenerates, `--install` copies
  to `~/.codex/prompts/`. New Make targets: `codex-prompts`,
  `codex-prompts-check`; `codex-init` now generates + installs. The generator
  only manages marker-bearing files - the hand-curated `cpp-memory.md` (#433)
  is never overwritten or orphan-deleted. Replaces `scripts/codex-skill-gen.py`
  (deleted) and its `.agents/skills` wrapper/symlink approach.

- **Plugin-marketplace scaffold + `flow` proof-of-concept plugin** (issue #477,
  epic #417 Phase B1, ADR `docs/decisions/0001-plugin-marketplace-packaging.md`) -
  first implementation phase of the migration off the legacy symlink installer to
  the Claude Code plugin-marketplace distribution model. Adds
  `.claude-plugin/marketplace.json` (marketplace name `cpp`) and packages the
  `flow` command family as an installable plugin under `plugins/flow/`, so the
  install path is `/plugin marketplace add cooneycw/claude-power-pack` then
  `/plugin install flow@cpp`. During the parallel B1->B4 window the source of
  truth stays `.claude/commands/flow/*.md`; `plugins/flow/commands/` holds
  byte-identical copies kept honest by `scripts/plugin-flow-sync.sh`
  (`--check` guard / `--write` regen), covered by `tests/test_plugin_marketplace.py`.
  Both manifests pass `claude plugin validate`, and `/plugin install flow@cpp` was
  verified end to end against a local marketplace. **Nothing is retired** - the
  installer runs untouched until parity is proven in Phase B4.

- **Pluggable common-memory store backend + `/cpp:init` mini-tier** (issue #472)
  - `lib/cpp_memory` now sits behind one `StoreBackend` interface with three
  `/cpp:init`-selectable tiers: **i `md`** (best-effort local dedup, no
  federation; promotes `.claude/learnings.md` from a fallback to a first-class
  backend, with a `.claude/learnings.rejected.jsonl` reject sidecar), **ii
  `local-pg`** (full SQL dedup on a stock `postgres:17`,
  `lib/cpp_memory/docker-compose.yml`, no federation), and **iii `remote-pg`**
  (today's fleet-federated Postgres). Backend resolves from
  `CPP_MEMORIES_BACKEND` / a backend file / DSN inference; **federation is a
  surfaced per-tier property** (`cpp-memory ping` reports `backend` +
  `federation`; the `/cpp:init` step-8d selector shows the federation column) so
  no one picks md/local-pg expecting cross-VM sharing. Existing fleet VMs are
  unchanged (a resolvable DSN still infers `remote-pg`). Adds `lib/cpp_memory/
  NOTICE.md` attributing the stock `postgres:17` image (tiers ii/iii only).

- **Early stale-base detection in the flow** (issue #473) - a new advisory,
  fail-open `scripts/flow-stale-check.sh` surfaces a base that moved on
  `origin/main` at **Step 4 (start of implement)** and **Step 6 (before the
  commit)** of `/flow:auto` (and in `/flow:finish`), instead of first discovering
  it at the Step-7 #462 guard. It NAMES the file(s) you have already edited that
  also changed upstream (committed or dirty in the work tree), so you can
  `git merge --no-edit origin/main` before more edits pile onto a stale base -
  the rework tax seen on flow:auto #444/#463/#461. The Step-7 #462 guard remains
  the final backstop. When a merge (early or at Step 7) pulls in
  `.claude/commands/flow/*.md` changes, the guards now re-run
  `scripts/flow-skill-sync.py --write` so the global `flow-*` mirror does not
  drift (#457/#461). Covered by `tests/test_flow_stale_check.py`.

- **`/flow:eli5` extracted to the standalone `eli5-gate` plugin** (issue #443,
  epic #417 Phase C) - the necessity gate (plain-language intent ELI5 +
  staleness/necessity verdict + plan-approval pause) now lives in its own public
  canonical repo, https://github.com/cooneycw/eli5-gate, packaged both as a
  self-hosting Claude Code plugin marketplace (`/plugin marketplace add
  cooneycw/eli5-gate`) and as an open-standard Agent Skill (`npx skills add
  cooneycw/eli5-gate`), so any user can install the gate without cloning CPP.
  CPP now VENDORS the gate's core: `.claude/commands/flow/eli5.md` carries the
  canonical section between `eli5-core:begin`/`end` markers with CPP's
  /flow:auto wiring outside them, and the new advisory
  `scripts/eli5-core-drift.sh` (fail-open, network-tolerant) warns when the
  vendored copy drifts from canonical. This is the first application of the
  standalone-extraction pattern (documented in CLAUDE.md): extracted skills are
  improved in their own repos - issues route there, incl. via the #463
  learnings->issue bridge - and CPP consumes them.

- **Learnings->issue bridge** (issue #463, epic #417 Phase C) - actionable
  portable learnings can now be promoted from the retro/common-memory loop into
  tracked GitHub issues, so a learning that names a concrete fix becomes work
  instead of sitting inert in the store. `lib/cpp_memory` gains an `issue_url`
  column (with an in-place `ALTER TABLE IF NOT EXISTS` upgrade for existing
  stores), an `is_actionable`/`should_file_issue` decision pair (portable AND
  non-empty `proposed_fix`; permission/local notes never qualify), an issue-body
  renderer that embeds a `<!-- cpp-learning: <fp> -->` marker for marker-based
  dedup, a first-write-wins `link-issue` CLI command, and
  `record --emit-issue-candidate`. Filing is human-confirmed per learning
  (never automatic) and routes to the repo the FIX targets - including skills
  extracted to standalone plugin repos (#443) - not the repo where the friction
  surfaced. Dedup is belt-and-suspenders (`issue_url` column + marker search);
  everything fails open without `gh`, network, or the store. Wired into
  `/self-improvement:retro` (Step 5b), `/self-improvement:memory`,
  `docs/skills/common-memory.md`, and the Codex `/cpp-memory` prompt.

- **Deploy verification / `/cicd:verify`** (issue #444, epic #417 Phase C) - a
  deploy-confidence skill that validates the *deployment*, not just the code.
  Captures a baseline of `health.endpoints` / `health.smoke_tests` before a
  deploy, re-runs them after, diffs the two, and emits one actionable verdict:
  **PROCEED**, **REVIEW**, or **ROLLBACK** (a probe that passed pre-deploy
  failing now). New `lib/cicd/verify.py` (baseline capture, persistence,
  regression diff, verdict logic - zero new deps, reuses the existing
  health/smoke runners), a `verify` CLI subcommand (`python -m lib.cicd verify
  [--baseline] [--summary] [--json]`), and a `health.deploy_verification` config
  block (latency-regression thresholds, `on_latency_regression`,
  `require_baseline`). Wired into `/flow:deploy` (Step 8) and `/flow:auto`
  (Step 9, which deploys inline and would otherwise skip verification): baseline
  captured before `make deploy`, verdict emitted after. Fail-open and inert
  unless `deploy_verification.enabled` is set; the baseline
  (`.claude/deploy-baseline.json`) is per-workstation state and git-ignored.
  A ROLLBACK verdict is surfaced but never rolls back automatically.

- **Woodpecker self-hosted CI skill** (issue #445, epic #417 Phase C) - packages
  CPP's self-hosted Woodpecker CI knowledge as a distinct, reusable skill. The
  ecosystem assumes GitHub Actions; this is the uncovered ground. New
  `/cicd:woodpecker` command generates a **hardened** `.woodpecker.yml` with
  opt-in stages that self-hosted CI has no Marketplace for: `secret-scan`
  (gitleaks), `image-security` (Trivy `config` + `fs` CVE scan, self-contained -
  no image build), and `runtime-smoke` (a `make <smoke_target>` stage). Stages
  are wired via new **opt-in, default-off** `WoodpeckerConfig` flags
  (`secret_scan` / `image_security` / `runtime_smoke` / `smoke_target` /
  `secret_scan_config`), so an unconfigured project still gets the byte-identical
  plain lint/test/deploy pipeline (`generate_woodpecker()` relies on emission
  order, no `depends_on`, to stay out of DAG mode). New knowledge doc
  `docs/skills/woodpecker-ci.md` documents the server+agent architecture, AWS-SM
  secrets bootstrap, and the hard-won gotchas (two-layer Trivy DB drift, the
  git-less `validate` container, gitleaks-first, gRPC port hygiene, digest
  pinning). New install templates in `templates/woodpecker/` (parametrized
  `bootstrap-secrets.py.example`, server + agent compose examples, README).
  `/cicd:pipeline` and `/cicd:help` descriptions corrected from "GitHub Actions
  only" to note the Woodpecker provider. 11 new codegen tests (backward-compat
  byte-identity + each hardening stage + ordering). Ships as a CPP-native skill;
  folds into the cicd plugin when the marketplace packaging (#442) lands.

- **Browser session wrapper - named concurrent sessions (lease-desk)** (issue #421) -
  new `/browser:session` + `/browser:help` commands recover named **concurrent**
  browser sessions over upstream `@playwright/mcp` (the one feature upstream lacks,
  microsoft/playwright-mcp#1530) as a thin wrapper - no fork, no custom image. A fixed
  pool of pre-registered upstream instances ("desks", `playwright-desk-1..N`, run via
  `npx --isolated`) is leased by user-named sessions; each session's identity lives in a
  portable storage-state file (`.claude/playwright-state/<name>.json`), so sessions
  outlive desks - N desks multiplex unlimited named sessions, surviving restarts.
  The deterministic ledger `scripts/playwright-desk.py` (zero-dep stdlib) owns lease /
  release / idle-cleanup (`create`/`resume`/`save`/`close`/`list`/`cleanup`/`pool`,
  `--json` contract, 14 tests); the model drives each desk's `browser_*` MCP tools and
  the state files. `/cpp:init` gains an **opt-in** "browser pool" step (Full tier) that
  seeds `.claude/playwright-pool.json` from `templates/playwright-pool.example.json` and
  registers the desks. Design A (static pool) per the #419 spike - mid-session MCP
  registration is infeasible in Claude Code, so desks are pre-registered at startup;
  ratified by the #422 closure (owner chose the local wrapper over waiting on upstream).
  Guide: `docs/skills/browser-session-wrapper.md`.

- **Grill-me cycle: post-run friction retro (issue #426)** - the capture + local
  codify half of the compound-engineering loop (plan -> work -> assess -> codify).
  New always-on **capture** helper `scripts/friction-log.sh` (fail-open JSONL
  append to `.claude/friction.jsonl`) is woven into `/flow:auto` and `/flow:merge`
  so friction is recorded on every step of every run - success OR failure - because
  the richest friction (permission prompts, gate retries, red output) clusters on
  runs that fail partway, where a terminal retro would be blind. New **retro**
  command `/self-improvement:retro` grills the captured buffer + session, classifies
  the four friction classes, dedups against a persistent local ledger
  (`.claude/learnings.md`, seed `templates/learnings.md.example`) so applied/rejected
  fixes are never re-proposed, then proposes and (user-confirmed) applies codified
  fixes. Acceptance case demonstrated: run against the recorded pre-2026-07-03
  `/flow:auto` transcript (`tests/fixtures/retro/flow-auto-pre-eli5.md`) it emits
  exactly the 32-rule allowlist of `templates/claude-settings-permissions.json`
  (#427) unaided, excluding shipping/secret actions. Scope is bounded by trust
  boundary: per-machine `permissions.allow` fixes stay local and are never pushed to
  a shared store; portable knowledge/infra traps delegate to `/self-improvement:memory`
  (issue #433, common-memory substrate) when installed and degrade gracefully when
  not. Generalizes `/self-improvement:deployment` beyond deploys; standalone-
  extraction candidate (Phase C, alongside `flow-eli5`).
- **Flow read-only permission allowlist template** (issue #427) - new
  `templates/claude-settings-permissions.json` (+ rationale doc
  `templates/claude-settings-permissions.md`) codifies the 32 user-level
  permission rules that stop `/flow:*` from prompting for its read-only
  git/gh plumbing (issue reads, worktree creation, the branch-slug pipeline)
  on every run in every repo. `/cpp:init` gains an optional user-confirmed
  step that jq union-merges the template into `~/.claude/settings.json`
  (additive, idempotent - existing settings and rules preserved);
  `/cpp:update` Step 7.6 detects and offers to merge rules the template
  gained since the last update; `/flow:doctor` reports installed/missing
  rule counts with remediation. Shipping actions (`git push`, `gh pr
  create`) and `cat` stay deliberately excluded so the gate policy and
  secret-read prompts remain intact; the `sed -i` caveat is documented with
  a one-line opt-out. First codified-learning artifact for the grill-me
  cycle (#426).
- **C4 diagram rendering engine** (issue #411) - new zero-dependency Python
  renderer `scripts/c4-mermaid.py` replaces the removed `nano-banana` MCP server
  (#401) as the engine behind `/documentation:c4`. It consumes a JSON C4 model
  and emits **GitHub-renderable Mermaid**: L1-L3 as `flowchart` (with `subgraph`
  boundaries and C4 `classDef` colors) and L4 as `classDiagram` - deliberately
  avoiding the Mermaid C4 extension, which GitHub does not bundle and renders as
  raw text. Output is one `.mmd` per level plus an `index.md` (embeds every
  diagram in a ```mermaid fence, so the model renders inline on GitHub) and a
  `c4-manifest.json`. Restores an edge-validity QA gate (every edge/relation
  endpoint must reference a defined node; the command exits non-zero on invalid
  references) and flags dense diagrams (>20 nodes) for splitting. Rewires
  `.claude/commands/documentation/c4.md` and updates the `/documentation:c4`
  capability text in `.claude/skills/documentation.md` and
  `.claude/commands/documentation/help.md` (removing the interim "descoped"
  notes). Covered by `tests/test_c4_mermaid.py` (render output, QA validation,
  index/manifest, CLI exit codes, and a command-doc contract check). No new
  runtime dependency.
- **`/codex:ask` command** (issue #393) - new `.claude/commands/codex/ask.md`
  delegates a **read-only** question to Codex (`gpt-5.5`) via `codex exec
  --sandbox read-only` and relays the answer attributed to Codex - the
  question / second-opinion counterpart to the code-mutating `/codex:exec`
  and `/codex:auto`. Documents network opt-in (`--sandbox workspace-write -c
  sandbox_workspace_write.network_access=true`, scoped to a scratch dir, with
  prompt-injection / exfiltration caveats; only on explicit request) and
  background / long-running guidance. Promotes the personal `delegate`
  prototype skill into a first-class, shipped command listed in `/codex:help`,
  `/cpp:help`, `/cpp:init` (Tier 5), and the CLAUDE.md Codex Orchestration
  section.
- **Orphaned Docker MCP teardown in `/cpp:update`** (issue #405) - `/cpp:update`
  now detects and offers guided teardown of stale Docker MCP infrastructure left
  behind when a server is removed from `docker-compose.yml`: the old container,
  its `mcp-<name>:*` images, and any `claude`/`codex mcp` registration. Step 6c
  detects, Step 7 tears down per-server with confirmation (keeping the newest
  image tag as a restore point unless prune-all is chosen), mirroring the skill
  drift design (#395). `/cpp:status` surfaces orphaned Docker MCPs too, closing
  the blind spot where a removed server kept running unreported.
- `scripts/mcp-drift.py` - classifies deprecated MCP servers against the curated
  `.claude/deprecated-mcps.yaml` as ORPHANED DOCKER MCP / OK / ABSENT / UNKNOWN,
  with `--check`, `--json`, `--list-orphans`, `--plan`, and a guarded
  `--teardown` (`--prune-all-images` to drop the restore point). A server is
  orphaned only when it is on the list **and** gone from
  `docker compose config --services` (all profiles) **and** still present locally;
  teardown hard-refuses anything still shipped, absent, or not on the list - so a
  user's own custom MCP registration is never removed. Detection is curated-list
  driven, not a blanket "not in compose" sweep.
- `.claude/deprecated-mcps.yaml` - curated retired-MCP list of record (companion
  to `.claude/deprecated-skills.yaml`), seeded with `mcp-nano-banana` (#401),
  `mcp-woodpecker-ci` (#404), and the retired `mcp-coordination` server.
- `scripts/drift-detect.sh` - derives the current service set dynamically from
  `docker compose config --services` and flags orphaned Docker MCPs via
  `mcp-drift.py`, so a removed server is torn down instead of silently forgotten
  by the hardcoded server arrays.

### Changed

- **Trim `second-opinion` to OpenAI/Anthropic/Google** (issue #402) - the
  multi-provider experiment is retired. The second-opinion MCP server now
  exposes only the three reliable providers (Gemini, OpenAI, Anthropic) and no
  longer ships Mistral, Groq, OpenRouter (`:free` models), or DeepSeek. Removed
  their secret loaders, model/pricing catalog blocks, provider routing, and the
  now-unused OpenAI-compatible client machinery from `mcp-second-opinion/src/`;
  trimmed `DEFAULT_MODELS` to `gemini-3-pro, gpt-5.2, codex, o4-mini`. Dropped
  `MISTRAL_API_KEY`/`GROQ_API_KEY`/`OPENROUTER_API_KEY`/`DEEPSEEK_API_KEY` from
  the `docker-compose.yml` passthrough, the Makefile `codex_llm_apikeys`
  required-key set, `.env.example`, and the AWS secrets docs (the four keys can
  be deprovisioned from the `codex_llm_apikeys` secret separately). Deleted the
  `scripts/smoke-model-catalog.py` smoke test and its `second-opinion-model-smoke`
  Makefile target (they existed solely to exercise the removed OpenAI-compatible
  providers). Updated README/CLAUDE.md provider lists and the catalog/token-limit
  tests accordingly.

### Removed

- **Retire the `/skills:*` command family** (issue #437, epic #417 Phase A) - the
  six-command wrapper (`/skills:find|add|list|update|check|help`) around the
  `npx skills` CLI is fully absorbed by the native ecosystem: `npx skills`
  directly, the `/plugin` marketplace, auto-loaded `.claude/skills`, and
  `/reload-skills`. Deleted `.claude/commands/skills/` (all six command files)
  and the `skills-patterns` knowledge skill (`.claude/skills/skills-patterns.md`
  + `docs/skills/skills-patterns.md`). Docs repointed to the native path
  (`CLAUDE.md`, `README.md`, `/cpp:help`, `/cpp:init`, `/documentation:pptx`,
  `load-best-practices`, `best-practices`); the retirement is recorded in
  `.claude/deprecated-skills.yaml` for `/cpp:update` user-confirmed teardown.
  Note: no generated `skills-<verb>` skill mirrors ever existed - the family was
  hand-authored command files, so there was nothing extra to prune.
- **Retire the PreToolUse dangerous-command hook; keep PostToolUse secret-masking**
  (issue #439, epic #417 Phase A) - Claude Code's native destructive-git
  auto-blocking (v2.1.154) plus OS sandboxing now cover the cases the custom
  `hook-validate-command.sh` guarded (force-push to main, `git reset --hard`,
  `rm -rf /`, recursive `chmod`/`chown` on system dirs, `mkfs`/`fdisk`,
  kill-all), so the hook is redundant. Deleted `scripts/hook-validate-command.sh`
  and the `PreToolUse` block from `.claude/hooks.json` (leaving `SessionStart` +
  `PostToolUse`), and swept every reference in `.claude/commands/cpp/{init,status,update}.md`,
  `.claude/commands/flow/doctor.md`, `CLAUDE.md`, and `README.md`. The
  **PostToolUse secret-masking hook (`hook-mask-output.sh`) is retained** for
  both Bash and Read output: native tooling blocks credential *reads* but does
  not *mask* secrets that surface in output, so it stays additive. `/cpp:update`
  gains a guarded, user-confirmed cleanup step (Step 4.7) that removes a
  now-dangling `~/.claude/scripts/hook-validate-command.sh` symlink and strips
  the stale `PreToolUse` block from an already-copied project `hooks.json` - a
  dangling hook command exits non-zero and would otherwise block every Bash
  command. **Deliberate tradeoff:** the retired hook also carried best-effort SQL
  heuristics (`DROP TABLE`/`TRUNCATE`/`DELETE`-without-`WHERE`); these were regex
  warnings, not a real guardrail, and are **not** replaced by native
  blocking/sandbox - the #417 ecosystem review accepted this when it voted RETIRE.
- **Retire the `mcp-woodpecker-ci` MCP server** (issue #404) - the optional
  Woodpecker CI pipeline-management MCP (`cicd` profile, port 8085) was never
  adopted: not registered in any Claude/Codex client, no skill referenced its
  tools, and the one Woodpecker-touching workflow (`/flow:auto`) already calls
  the Woodpecker API directly via `curl`. Deleted `mcp-woodpecker-ci/` and
  removed the server from `docker-compose.yml` / `docker-compose.dev.yml`, the
  now-empty `cicd` compose profile membership (`aws-secrets-agent` is `core`-only
  again), the `.woodpecker.yml` MCP port export / build target / path filters,
  `renovate.json`, and the drift-detect / docker-health / runtime-smoke /
  check-docker-aws-env / codex-skill-gen scripts. Dropped the `cicd` profile
  from the user-facing Makefile targets and docs (`CLAUDE.md`, `README.md`,
  `.claude/commands/cpp/{init,status,update,help}.md`,
  `.claude/commands/dockers.md`, `docs/AWS_SECRETS_SIDECAR.md`) and pruned the
  matching `mcp-woodpecker-ci` assertions from
  `tests/test_docker_compose_config.py`. **Woodpecker CI as the deploy platform
  is unchanged** - the `.woodpecker.yml` pipeline logic (it still passes the now
  harmlessly-empty `--profile cicd`), `woodpecker/` server/agent configs,
  `lib/cicd/*`, the pipeline templates, `scripts/setup-woodpecker-cli.sh` /
  `scripts/assert-prod-env.sh`, and the `essent-ai` secret (`WOODPECKER_URL` /
  `WOODPECKER_API_TOKEN`, consumed by `/flow:auto`,
  `woodpecker/bootstrap-secrets.py`, and `scripts/setup-woodpecker-cli.sh`) are
  all retained.
- **Remove `nano-banana` MCP server; PPTX moves to the native Anthropic pptx skill**
  (issue #401) - the non-Anthropic (Gemini-backed) diagram + PowerPoint MCP experiment
  is retired. Deleted the `mcp-nano-banana/` server and its 7 tools
  (`list_diagram_types`, `generate_diagram`, `validate_diagram`, `split_diagram`,
  `create_pptx`, `validate_pptx_slides`, `diagram_to_pptx`), the `mcp-nano-banana`
  service from `docker-compose.yml` (port 8084, `core` profile), and every reference
  across `.woodpecker.yml` (image build/CVE/SBOM + smoke path filters), `pyproject.toml`,
  `Makefile`, `renovate.json`, `scripts/runtime-smoke.sh`, `scripts/drift-detect.sh`,
  and the docs/inventory commands. `/documentation:pptx` now delegates PowerPoint
  authoring to the native **`anthropics/skills@pptx`** skill (install via
  `npx skills add anthropics/skills@pptx`) and embeds only user-supplied diagram images.
  **C4 diagram image rendering is descoped**: `/documentation:c4` now writes a text C4
  model (`docs/architecture/c4-model.md`) and no longer renders HTML/PNG or runs density
  QA gating/splitting - choosing a replacement rendering engine is tracked in **#411**.
  Deleted the seven nano-banana-specific test modules (`test_dual_transport`,
  `test_c4_integration`, `test_split_diagram`, `test_density`, `test_wcag_contrast`,
  `test_validate_diagram`, `test_sanitize`) and pruned incidental nano-banana assertions
  from `test_docker_compose_config.py`, `test_docker_health_check.py`, and
  `test_deploy_scripts.py`. Drive-by: dropped the dead `mcp-coordination` entry from the
  mypy `exclude` (its directory was already removed). Follow-up orphan-teardown
  automation for machines that still have the old container/image is tracked in **#405**.

### Fixed

- **`/flow:auto` + `/flow:merge` no longer false-fail merging from a worktree**
  (issue #461) - run from inside a linked worktree (native `.claude/worktrees/`
  or a legacy sibling dir), `gh pr merge <N> --squash --delete-branch` errored
  with `fatal: 'main' is already checked out` AFTER the remote squash had already
  succeeded: gh tried to switch the worktree off the merged branch onto the
  default branch, which is checked out in the primary worktree. The non-zero exit
  read as a failed merge and stopped the flow (it cost a full re-diagnosis on
  flow:auto #433). New `scripts/gh-pr-merge.sh` makes the merge layout-aware -
  in a linked worktree it drops `--delete-branch` and deletes the remote branch
  itself, in the primary repo it keeps `--delete-branch`, and either way it
  verifies the PR reached `MERGED` before reporting failure. Both flow surfaces
  (`/flow:auto` Step 7, `/flow:merge` Step 3) call the helper with an inline
  fallback; local worktree/branch cleanup is unchanged, so the native
  `ExitWorktree` path is unaffected. Complements the #462 stale-branch re-gate
  guard (same Step 7). Covered by `tests/test_gh_pr_merge.py`.
- **Prune dangling references to removed MCP servers** - follow-up cleanup of
  stragglers left after #401 (`nano-banana`) and #404 (`mcp-woodpecker-ci`) that still
  described removed tooling as current:
  - `scripts/drift-detect.sh`: removed the `check_go_binary` category that probed the
    deleted `~/go/bin/woodpecker-mcp` binary (it printed a phantom skip/drift line on
    every `make drift-check`); renumbered the remaining categories and the `--help`
    list. `tests/test_drift_detect.py`: dropped the removed `cicd` profile and
    `mcp-woodpecker-ci` service from the mocked `docker compose` output.
  - `docs/HOST_MANAGED_ARTIFACTS.md`: dropped the "Go Binary (Woodpecker MCP)" section
    and its `setup-go-binary.sh` timing-table row (the script was deleted with the
    server).
  - `.claude/commands/documentation/pptx.md`: replaced the "diagrams descoped,
    replacement tracked in #411" note (now shipped, PR #415) with guidance to render C4
    diagrams via `/documentation:c4` and embed the exported image.
  - `.claude/commands/cpp/update.md`: genericized the "new server in repo" example that
    named the removed `mcp-woodpecker-ci`.

### Removed

- **Retired CPP's home-grown spec pipeline** (issue #420, epic #417 Phase A) - deleted
  `lib/spec_bridge/` (~1.4K LOC: parser, issue_sync, status, CLI) plus its tests
  (`tests/test_spec_bridge_parser.py`, `tests/test_spec_bridge_status.py`), and the four
  legacy command files `.claude/commands/spec/{create,sync,init,status}.md`. Spec-driven
  development is now **the official GitHub spec-kit** (installed via `/spec:adopt`) for
  authoring plus `scripts/speckit-tasks-to-issues.sh` (gh-CLI issue sync) and `/flow:auto`
  for shipping - spec-kit's prompts are community-iterated and ship verification stages
  CPP lacked (`/speckit-clarify`, `/speckit-analyze`, `/speckit-checklist`). The spike
  (#418) confirmed no label adapter was needed and cut `/spec:status` (its bidirectional
  drift view queried `lib/spec_bridge`'s label scheme and had no upstream equivalent).
  The generated `spec-*` skills (`spec-create`, `spec-init`, `spec-status`, `spec-sync`,
  from the defunct `manifests/spec/` architecture; `spec-status`/`spec-sync` still
  targeted the retired Plane/Wiki.js backend) are recorded in
  `.claude/deprecated-skills.yaml` as a `spec` family so `/cpp:update` prunes them on
  installed machines. `/spec:adopt` and `/spec:help` survive; all consumers
  (`CLAUDE.md`, `README.md`, `/project-next`, `/project:init`, `/evaluate:*`,
  `mcp-evaluate`) were repointed to the spec-kit path.

## [7.2.0] - 2026-06-28

### Added

- **`/flow:eli5` command + `/flow:auto` approval gate** (issue #398) - new
  `.claude/commands/flow/eli5.md` runs after Analyze and before Implement and
  emits a reviewer-facing report: a plain-language (ELI5) restatement of the
  issue's intent, a necessity/staleness verdict (Still needed / Partially
  addressed / No longer needed / Needs reframing) backed by evidence from
  commits and PRs landed since the issue was filed, and the proposed changes
  pending approval. `/flow:auto` inserts it as Step 3 (lifecycle renumbered
  8 -> 9) and treats it as a gate: it pauses for plan approval by default
  (`--yes` / `--auto-approve`, or an `eli5: auto-approve` trailer, for
  unattended runs), and a `No longer needed` verdict routes to a close-issue
  recommendation instead of implementing. Registered in `flow/help.md`,
  `CLAUDE.md`, and `README.md`.
- **Skill drift/orphan detection in `/cpp:update`** (issue #395) - new Step 7.5
  detects retired and orphaned generated skills in `~/.claude/skills/` and offers
  guided, per-family, user-confirmed removal, mirroring the existing MCP/systemd
  drift handling.
- `scripts/skill-drift.py` - classifies generated skills against the curated
  `.claude/deprecated-skills.yaml` (DEPRECATED / ORPHANED / OK / IGNORED), with
  `--check`, `--json`, and a guarded `--prune` that moves skills to a timestamped
  backup (never `rm -rf`), refuses to touch OK/hand-authored skills, and blocks
  path traversal. Classification is curated-list driven, not a repo diff - a
  blanket diff would delete live skills since every generated skill references a
  retired `manifests/` source.
- `entire_family` flag in `.claude/deprecated-skills.yaml` - gates ORPHANED
  detection so a partially-deprecated family never flags its live members.

### Fixed

- **`drift-detect.sh` false "deployment model conflict"** (PR #400) - systemd
  unit presence is now derived from `systemctl show -p LoadState` (with an
  on-disk unit-file fallback) via a new `systemd_unit_exists` helper, instead of
  `systemctl is-active`, which returns `inactive` (exit 0) even for units that
  were never installed. On Docker-only hosts with no MCP systemd units, every
  running MCP server was wrongly flagged as a Docker/systemd deployment-model
  conflict and `make drift-check` exited non-zero. Adds a regression test.

## [7.1.0] - 2026-06-07

### Added

- **Skills ecosystem integration** - New `/skills:*` command family for discovering, installing, and managing agent skills from the [skills.sh](https://skills.sh/) ecosystem
- `/skills:find [QUERY]` - Search for skills by keyword or domain with quality vetting (install count, source reputation, GitHub stars)
- `/skills:add PACKAGE` - Install skills from GitHub or skills.sh with trust verification for third-party sources
- `/skills:list` - Show installed skills at project and global level
- `/skills:update` - Update all installed skills to latest versions
- `/skills:check` - Check for available updates without installing
- `/skills:help` - Skills commands overview
- Skills commands registered in `CLAUDE.md`, `cpp/help.md`

## [6.0.0] - 2026-05-31

### Breaking

- Docker with local builds is now the only supported MCP deployment model.
- Legacy systemd and venv-only MCP runtimes are removed as supported paths.

### Changed

- `/cpp:status` reports the deployment model as `Docker (local build)`.
- `/cpp:status` relabels systemd checks as `Legacy Systemd (migration required)`, reports `none (ok)` when clean, and points active legacy services to `/cpp:update`.
- `/cpp:update` is the migration path for tearing down legacy systemd units before Docker refresh.

## [5.2.0] - 2026-03-08

### Added - C4 Diagram QA Framework

- **`validate_diagram` MCP tool** - Diagram quality checks: duplicate IDs, edge validity, viewport fit, readability, orphan nodes, WCAG AA contrast, long labels (#255)
- **Node density scoring** - Automatic overflow detection based on viewport capacity heuristics; status levels: ok, warning, overflow, critical (#262)
- **`split_diagram` MCP tool** - Auto-splits large diagrams (>15 nodes) into summary + detail sub-diagrams with three clustering strategies: `c4_boundary`, `connectivity`, `type_group` (#263)
- **Multi-diagram L3/L4 generation** - `/documentation:c4` generates L3 for all containers and L4 for top 3 components per container (#258)
- **`c4-manifest.json`** - Tracks all generated diagrams with parent-child relationships, node/edge counts, and split roles (#259)
- **`index.html` navigation page** - Hierarchical browser for all C4 diagrams with level badges and metadata (#260)
- **Shared theme token system** - `ThemeTokens` dataclass provides consistent color palette across all diagram types via `theme_id` and `theme_tokens` parameters (#261)
- **QA gating in c4 and pptx skills** - Post-generation warning inspection: EDGE_INVALID triggers retry (max 2), OVERFLOW triggers split, ORPHAN/LABELS logged as warnings; QA summary in final reports (#264)
- **Playwright session optimization** - PPTX skill uses ONE browser session for all diagram screenshots (#264)
- **Comprehensive test suite** - 285 new tests: validation, density scoring, split strategy, XSS sanitization, WCAG contrast, C4 integration (#265)

### Fixed

- **XSS vulnerability** - HTML-escape all node labels and descriptions in diagram HTML output (#256)
- **WCAG AA color contrast** - All C4 and generic palettes updated to meet 4.5:1 minimum contrast ratio (#257)
- **test_wcag_contrast.py import** - Updated to use `_c4_color()` after theme token refactor (#264)

### Changed

- Version bump: 5.1.0 -> 5.2.0
- Nano-banana MCP tools: 4 -> 7 (added `validate_diagram`, `split_diagram`, `validate_pptx_slides`)
- Test count: 211 -> 496

---

## [5.0.0] - 2026-03-05

### Added - Wave 6: Polish, Quality & DX

- **`/secrets:delete` command** - Delete secrets from dotenv and AWS providers with audit logging (#121)
- **Stack-specific Makefile templates** - Django template (`django-uv.mk`) with manage.py targets; `/flow:doctor` now suggests framework-appropriate templates when no Makefile found (#122)
- **Django framework detection** - `lib/cicd/detector.py` promotes Python→Django when `manage.py` is present
- **Security gate documentation** - Expanded `/flow:help` and `/security:help` with gate behavior details (#123)

### Added - MCP Nano-Banana Server

- **MCP Nano-Banana** (`mcp-nano-banana/`, port 8084) - Diagram generation + PowerPoint creation (#161):
  - 4 MCP tools: `list_diagram_types`, `generate_diagram`, `create_pptx`, `diagram_to_pptx`
  - 6 diagram types: architecture, flowchart, sequence, orgchart, timeline, mindmap
  - 1920x1080 HTML diagrams with professional CSS themes
  - python-pptx integration for `.pptx` file creation
  - `/documentation:pptx` and `/documentation:c4` commands (replaces `/pptx:*`)

### Changed

- **Wave 6 Waves 1-4** completed:
  - Removed orphaned files and stale commands (#117)
  - Generalized QA skill for any project via `.claude/qa.yml` (#118)
  - Added 211 unit tests for Python libraries (`lib/cicd`, `lib/creds`, `lib/security`, `lib/spec_bridge`) (#119)
  - Consolidated MCP health checks into `/flow:doctor` and `/cpp:status` (#120)
- Fixed all 81 pre-existing ruff lint errors across codebase (#175)
- Version bump: 4.2.0 → 5.0.0

---

## [4.2.0] - 2026-03-04

### Added - Tier 4: CI/CD & Verification

- **`lib/cicd/` package** - Framework detection, Makefile generation, health checks, smoke tests (#141-#156):
  - `detector.py` - Auto-detect Python/Node/Go/Rust/Multi frameworks + package managers
  - `makefile.py` - Parse, validate, and generate Makefiles from templates
  - `health.py` - HTTP endpoint and process port health checks
  - `smoke.py` - Shell command smoke tests with exit code/output assertions
  - `pipeline.py` - GitHub Actions and Woodpecker CI pipeline generation
  - `container.py` - Dockerfile and docker-compose.yml generation
  - `config.py` - `.claude/cicd.yml` configuration schema
  - `models.py` - Framework, PackageManager, MakefileTarget, HealthCheckResult data models
- **7 Makefile templates** in `templates/makefiles/`: python-uv, python-pip, node-npm, node-yarn, go, rust, multi
- **CI/CD commands**: `/cicd:init`, `/cicd:check`, `/cicd:health`, `/cicd:smoke`, `/cicd:pipeline`, `/cicd:container`, `/cicd:help`
- **Tier 4 in `/cpp:init`** wizard - CI/CD tier added to installation flow (#152)
- **Post-deploy verification** - `/flow:deploy` and `/flow:finish` run health/smoke checks when configured (#147)
- **CI/CD diagnostics** in `/flow:doctor` (#153)
- **Woodpecker CI** local pipeline support alongside GitHub Actions (#155)
- **`/cicd-verification` skill** and updated CLAUDE.md (#154)
- **GitHub Actions workflow templates** in `templates/workflows/`
- **Container templates** in `templates/containers/`

### Added - Wave 7: Evaluate Flow

- **`/evaluate:issue` command** - 4-phase multi-model evaluation pipeline (#133-#135):
  - Phase 1: Multi-model divergence scan
  - Phase 2: Sequential reasoning (uses Sequential Thinking MCP if available)
  - Phase 3: Multi-model validation
  - Phase 4: Spec output to `.specify/specs/`
- **MCP Evaluate server** (`mcp-evaluate/`, port 8083) - Composite server with domain-aware prompting (#135)
  - 3 tools: `evaluate_start`, `evaluate_validate`, `evaluate_produce_spec`
  - Supports 5 domains: architecture, concept, algorithm, ui-design, workflow

### Added - Project Scaffolding

- **`/project:init` command** - Zero-to-GitHub-repo in one command (#156):
  - Framework-specific scaffolds (Python/uv, Node/npm, Go, Rust)
  - Auto-generates Makefile from detected framework
  - Installs CPP commands, skills, and hooks
  - Initializes `.specify/` for spec-driven development
  - Idempotent - safe to re-run if interrupted

### Changed

- **MCP servers switched to stdio transport** (recommended) with SSE as fallback (#138)
- **bash-prep workstation tuning** added to CPP install flow (#139)

---

## [4.0.0] - 2026-02-16

### Added - Wave 5: Simplified Workflow

- **`/flow` command set** - Stateless, git-native workflow (#87-#102):
  - `/flow:start` - Create worktree for issue
  - `/flow:status` - Show active worktrees
  - `/flow:finish` - Lint, test, commit, push, create PR
  - `/flow:merge` - Squash-merge PR, clean up worktree
  - `/flow:deploy` - Run `make deploy` with deploy logging
  - `/flow:sync` - Push WIP to remote for cross-machine pickup
  - `/flow:cleanup` - Prune stale worktrees and branches
  - `/flow:auto` - Full lifecycle in one command
  - `/flow:doctor` - Diagnose workflow environment
- **Makefile integration** as first-class deployment concept (#89)
- **`/security:*` commands** - Novice-friendly security scanning (#99):
  - `/security:scan`, `/security:quick`, `/security:deep`, `/security:explain`
  - `lib/security/` package with native scanners (gitignore, permissions, secrets, debug flags, env files)
  - External tool adapters (gitleaks, pip-audit, npm audit)
  - Flow gate integration (block on CRITICAL, warn on HIGH)
- **Enhanced secrets management** (#98):
  - Tiered architecture: dotenv-global → env-file → AWS Secrets Manager
  - `lib/creds/` package with bundle API, audit logging, project identity
  - FastAPI web UI for secret management
  - `/secrets:*` commands (get, set, list, run, validate, ui, rotate)
- **GPT-5.3-Codex and GPT-5.2-Codex** added to MCP Second Opinion (#85)

### Changed

- **Simplified hooks.json** - Removed session/heartbeat overhead (#90)
- **Redis coordination demoted to `extras/`** - No longer required for solo dev (#91)
- **`/project-next` simplified** to be worktree-focused (#92)
- **`/cpp:init` tiers updated** for simplified architecture (#95)
- **Package recommendations modernized** for uv compatibility (#97)

### Updated

- IDD docs and README for flow-based workflow (#94)
- Worktree/branch cleanup for stale local branches (#82)

---

## [3.0.0] - 2026-01-11

### Fixed

- MCP Second Opinion: systemd service missing User directive (#75)
- MCP Second Opinion: Missing hatch wheel build config (#74)
- MCP Second Opinion: Missing README.md causing uv sync failure (#73)
- MCP Second Opinion: google-genai API key property error on Python 3.14 (#76)
- MCP Second Opinion: Session tool-calling not functioning with Gemini 3 Pro (#83)
- MCP Coordination: Module import error (#70)
- `session-register.sh` cleanup command fails after first session (#69)
- Dead sessions not auto-cleaned from coordination registry (#81)
- `lib/secrets` renamed to `lib/creds` - no longer shadows Python stdlib `secrets` module (#59)
- Hardcoded absolute paths in `/load-best-practices` command (#49)

### Added

- MCP server discovery, health endpoints, and logging consistency (#62)
- Migrated from conda to uv with pyproject.toml (#65)
- Playwright-persistent accessibility improvements (#67)
- `/project-deploy` skill for deployment guidance (#57, #61)
- `/project-qa` commands for automated web testing (#58, #60)
- Browser-tiered capabilities architecture (#51, #55)
- `/cpp:init` handles full MCP server setup (#46)
- Disclose system environment changes during `cpp:init` (#47)

---

## [2.8.0] - 2025-12-24

### Added

- **Full README Documentation Update** - Comprehensive update covering all features:
  - **Quick Start: /cpp:init** - Promoted as main entry point with tiered installation
  - **Spec-Driven Development** - Full `.specify/` workflow with `/spec:*` commands
  - **MCP Playwright Persistent** - 29 browser automation tools (port 8081)
  - **MCP Coordination Server** - Redis-backed distributed locking (port 8082)
  - **Secrets Management** - `/secrets:*` commands with `lib/secrets/` Python module
  - **Environment Commands** - `/env:detect` for conda environment detection
  - **Security Hooks** - Secret masking and dangerous command blocking

### Changed

- Updated Quick Navigation to include all new sections
- Reorganized MCP section with three servers (Second Opinion, Playwright, Coordination)
- Updated Repository Structure tree to match CLAUDE.md
- Condensed What's New section for clarity

---

## [2.2.0] - 2025-12-24

### Added

- **MCP Coordination Server** (`mcp-coordination/`) - Redis-backed distributed locking:
  - 8 MCP tools: `acquire_lock`, `release_lock`, `check_lock`, `list_locks`, `register_session`, `heartbeat`, `session_status`, `health_check`
  - Wave/issue lock hierarchy: lock at issue, wave, or wave.issue level
  - Auto-detection: use "work" to lock based on current git branch
  - Session tracking with tiered status (active/idle/stale/abandoned)
  - Auto-expiry via Redis TTL for locks and heartbeats
  - Systemd service template for deployment

- **Redis installation** - Native Redis server for distributed coordination

### Changed

- Updated CLAUDE.md with MCP Coordination Server documentation
- Updated repository structure to include all 4 MCP servers
- Added port reference for all MCP servers (8080, 8081, 8082)

---

## [2.1.0] - 2025-12-24

### Changed

- **Replaced terminal labeling with shell prompt context** - More reliable approach:
  - Removed `terminal-label.sh` (unreliable due to TTY detection issues)
  - Added `prompt-context.sh` for PS1 integration
  - Context is always visible in shell prompt, no escape sequences needed

### Added

- **`scripts/prompt-context.sh`** - Generate worktree context for shell prompt
  - Auto-detects project prefix from `.claude-prefix` or repo name
  - Supports issue branches: `issue-42-auth` → `[CPP #42]`
  - Supports wave branches: `wave-5c.1-feature` → `[CPP W5c.1]`
  - Works with Bash and Zsh

### Removed

- **`scripts/terminal-label.sh`** - Replaced by prompt-context.sh
- Terminal label hooks from `.claude/hooks.json`

### Updated

- All documentation updated to reflect shell prompt approach
- CLAUDE.md, README.md, ISSUE_DRIVEN_DEVELOPMENT.md, CLAUDE_CODE_BEST_PRACTICES.md

---

## [1.9.2] - 2025-12-22

### Added

- **Tiered session staleness** - Realistic thresholds for team workflows:
  | Status | Heartbeat Age | Behavior |
  |--------|---------------|----------|
  | Active | < 5 min | Fully blocked |
  | Idle | 5 min - 1 hour | Blocked with warning |
  | Stale | 1 - 4 hours | Override allowed |
  | Abandoned | > 24 hours | Auto-released |

### Changed

- Threshold defaults updated to workday-appropriate values
- `claim_issue()` uses tiered logic instead of binary check

### Fixed

- Session coordination marking 3-minute-old sessions as "stale"

---

## [1.9.1] - 2025-12-22

### Fixed

- Terminal label state pollution across sessions

---

## [1.9.0] - 2025-12-21

### Added

- Project commands (`/project-lite`, `/project-next`)
- Session coordination scripts
- Terminal labeling system

## [1.8.0] - 2025-12-20

### Added

- GitHub issue management commands
- Issue-driven development documentation
