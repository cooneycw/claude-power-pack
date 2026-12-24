# agy-run

`scripts/agy-run.py` (library: `lib/agy_run.py`, manifest: `lib/agy_run.MANIFEST.sha256`)
owns `/agy:ask`, `/agy:code_review` (#2023), `/agy:exec`, and `/agy:status` (#2064).
It runs the Antigravity CLI headless (`agy -p` / `agy --print`) and writes structured
packets or readiness JSON. The command family is Claude-only: it has no generated
Codex skill, and `scripts/flow-helpers-install.sh` installs `agy-run.py` alongside
`lib/agy_run.py` and `lib/agy_run.MANIFEST.sha256`.

```bash
agy-run.py ask         --root REPO --output PACKET                          < question
agy-run.py code-review --root REPO --base REF --output PACKET               < context
agy-run.py exec        [--cwd DIR] --output PACKET [--stream-output JSONL]  < prompt
agy-run.py status      [--json]
agy-run.py validate    --input PACKET
```

Exit 0: answered/ready (packet written for `ask`/`code-review`/`exec`, mode `0600`).
For `ask`/`code-review`, the output's parent is resolved (symlinks, `..`) and checked
against the real checkout, its git directory and the common git directory (a linked
worktree's metadata lives outside it) before agy runs, and the file is created relative
to that directory. For `exec`, both the packet and optional `--stream-output` are
staged to private `0600` sibling temp files before either target path is published
via `os.link` (refusing existing files or symlinks), avoiding partial publication on
validation, permission, or write errors; if a concurrent target collision fails the
second link after the first succeeds, best-effort `(st_dev, st_ino)` dirfd-checked
rollback removes the first artifact (POSIX cannot eliminate a concurrent replacement
between `lstat` and `unlink` across two destinations).
Exit 3: unavailable, not ready, or refused (`AGY_RUN: refused (<reason>)` on stderr;
valid JSON on stdout for `status --json`), nothing claimed. Exit 2: usage. Exit 1:
internal or import error. `AGY_RUN_EXIT=<code>` is always emitted once as the final
line on stderr (including `--help`, usage errors, import failures, and exceptions).

## Provenance: unattested, never a receipt

agy's headless stream (as measured in `docs/measurements/agy-run/`) carries no served-model identity, and its log names
only the model it SELECTED ([live measurements](../measurements/agy-run/2026-12-12-live.md),
call 1). Every packet therefore has `provenance: "unattested"` and `model: null`.
`--receipt` is refused by name, and `counter-model-receipt.py write` refuses headless `agy -p` stream evidence
(`tests/test_agy_run.py` pins both). Receipt-grade Antigravity provenance is
provided separately for native AGY brain transcripts by `#1886`'s `AgyAdapter`
in `lib/counter_model/agy.py` (`--implementer-agy-conversation-id` /
`--reviewer-agy-conversation-id`), which `agy-run.py status` verifies live via
`lib.counter_model.build_default_registry()`.

## `status` and `exec` subcommands (#2064)

- **`status [--json]`** (`agy-run-status/1`): probes `agy` on the allowlisted
  `PATH`, reads its version and reports whether it belongs to
  `AGY_MEASURED_VERSIONS` (emitting `cli.measured_versions`, `cli.pinned_version`
  as the newest measured version `AGY_MEASURED_VERSIONS[-1]`, and both
  `cli.version_matches_pin` and `cli.version_measured` as the in-set boolean; an
  unmeasured version is evidence, not a failure, #2220), runs `agy login --status`
  (`stdout=DEVNULL`, closed non-echoing stderr markers so neither account details
  nor raw stderr are ever printed), and verifies `#1886`'s `AgyAdapter` is
  registered in `lib.counter_model.build_default_registry()`. Exits `0` when all
  checks pass (`ready: true`) and `3` otherwise (`ready: false`). `ready` needs a
  well-formed version, not a measured one: the JSON enum stays `ready` /
  `not_ready`, and the text form reads
  `AGY_STATUS: ready (unmeasured version X; measured: ...)` for an unmeasured CLI.
- **`exec [--cwd DIR] --output PACKET [--stream-output JSONL] [--timeout SEC]`**
  (`agy-run-exec/1`): runs `agy --print --input-format text --output-format stream-json --mode auto --print-timeout <N>s`
  in `--cwd` (supporting greenfield non-git directories). Delivers the prompt
  over bounded non-blocking stdin (up to 256 KiB / 262,144 bytes, refusing incomplete
  delivery even on exit 0), bounds stdout (16 MiB) and stderr (256 KiB), guards
  `subprocess.Popen` immediately with `try...finally` process-group `SIGTERM`/
  `SIGKILL` teardown independent of leader liveness, records honest exec posture
  (`network: "unrestricted (exec)"`, `requested_mode`, `observed_permission_mode`,
  `web_tools_used`, `tool_attempts`, `tool_errors`), and writes optional
  structurally redacted JSONL to `--stream-output`. `validate --input` accepts
  only read-only `agy-run/1` packets and rejects `agy-run-exec/1` packets.

## Read-only: five layers, each tested with the others removed

1. **Deny rules** - a per-run `--settings` file denies `write_file(*)`,
   `command(*)`, `mcp(*)`, `execute_url(*)` and `read_url(*)` and sets
   `allowNonWorkspaceAccess: false`. agy enforces these; in headless mode a
   denied call fails and the run continues (live call 2: every attempted write,
   edit, shell command and `git commit` was denied by rule).
2. **Snapshot** - agy's workspace is a private copy of ONE commit (files 0444,
   directories 0500) outside the checkout. HEAD is resolved once; the diff, the
   snapshot and the packet all name that commit. Committed symlinks and
   submodules are never copied (a link could point out of the snapshot): they
   are omitted, named in the prompt and listed in the packet's
   `source.omitted`. `code-review` refuses a checkout with uncommitted or
   untracked changes; the diff and context are written into the snapshot. The
   scratch directory is refused when `TMPDIR` (or `TEMP`, `TMP`) resolves inside
   the checkout, before Python's temp lookup writes its probe file there.
3. **Sandbox** - `--sandbox` (agy's terminal sandbox; shell commands only).
   Whether it is active on a given host is not measured: agy documents that it
   has no effect where its sandbox is unavailable.
4. **Observation** - the source checkout and the snapshot (root mode, paths,
   modes, bytes) are fingerprinted before and after; any difference refuses.
   This is a snapshot-integrity rule, not proof that agy wrote nothing: it
   cannot see a write to an existing ignored file, and a concurrent edit by the
   user refuses exactly as a child write would. Reads are path-safe, never
   block, refuse git metadata that is not plain, pre-scan nested `.git`
   pointers before git's discovery runs, and bound every git call, exactly as
   [claude-run](claude-run.md) layer 4 describes, with its "what refuses, and
   what to do" table and its threat boundary: it is the same code.

   **What the source fingerprint claims (#2227, design B).** Both runners call
   one implementation, `lib/source_fingerprint.py`, verified by digest before
   import. Its claim is narrow:
   **this checkout's files, index, HEAD, config and hooks did not change**
   during the run. It never claims that the
   repository did not change. The rule is to bind what changes what this
   checkout's next ordinary git command reads or runs, plus this checkout's own
   in-progress operation, and to release what matters only to another checkout
   or to a later operation someone else starts. Each bound item is asked of git
   (`rev-parse --git-path`, `config --show-scope`) rather than re-derived from
   the file layout. A refusal names the component that moved, for example
   `the source checkout changed during the run (hooks)`.
   - **Bound** (the keys of `BOUND`, each a component in the refusal):
     - `files` - tracked entries, untracked non-ignored entries and the
       non-ignored directory set, read with the path-safe walker. An untracked
       embedded repository's working files are bound too, minus its `.git`. The
       outer repository's ignore rules decide whether the embedded directory is
       walked; the embedded repository's own ignore rules are not consulted. A
       nested repository git does not list as untracked (the outer repository
       tracks files in it) is bound the same way, and so are the contents of an
       uninitialized submodule directory (one with no `.git`), which git's
       discovery never lists.
     - `index` - the index (`ls-files -s`) and status.
     - `head_state` - HEAD's commit, the symbolic ref git reports, the HEAD
       file's bytes and that branch's value. A symlinked `HEAD` (the deprecated
       `core.preferSymlinkRefs`) refuses as `not plain`.
     - `refs` - this checkout's root refs (`ORIG_HEAD`, `MERGE_HEAD` and the
       like) by stored value and exact name, and its per-worktree refs
       (`refs/bisect/`, `refs/worktree/`, `refs/rewritten/`).
     - `substitution` - `refs/replace/*` by value, `objects/info/alternates` and
       `http-alternates`, `info/grafts`, `shallow`, each a plain file; one that
       is a symlink, or is reached through a symlinked directory, refuses.
     - `config` - local, worktree and command-scope config with includes, as
       git evaluates it for this checkout (`config --list --show-scope`; the
       command scope is config the environment supplies through
       `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`, rev 120;
       system and global files stay outside the repository), minus
       `branch.<other>.*`; the config files' shape (never their bytes, whose
       released keys are filtered); and `info/attributes`, `info/exclude` and
       `info/sparse-checkout`, which must be plain. The fingerprint needs git 2.31+
       (`rev-parse --path-format`); an older git refuses by name rather than
       guess.
     - `hooks` - the hooks directory git would run here
       (`rev-parse --git-path hooks`, so `core.hooksPath` and worktree config
       count), when it is inside the repository, as plain files. A hook
       symlink is bound by its link text plus the bytes it names, streamed at
       any size, only when the text is relative and, joined to the hooks
       directory, lands in the working tree and in no git dir (rev 117 ruling
       1; such a target is working-tree content anyway). A dispatcher layout
       is accepted too (rev 120): a hook symlink whose text is a bare sibling
       name in the same hooks directory (`pre-commit -> overcommit-hook`) is
       bound by its text, its target being a plain file the listing already
       binds. Any other hook symlink, and a symlinked hooks directory, refuses
       as `symlinked hook`.
     - `gitdir` - this checkout's own git-dir state: `config.worktree` (its
       entry shape; its values are in `config`, minus `branch.<other>.*`),
       `rebase-merge/`, `rebase-apply/`, `sequencer/`, its locks and the rest of
       its admin dir except `modules/` (for the main checkout: `index`,
       `config.worktree`, `rebase-merge/`, `rebase-apply/`, `sequencer/` and
       split-index files, with their locks, and nothing else, so an unknown
       name is released in both layouts).
     - `submodules` - each submodule initialized in this checkout: its HEAD,
       status, config, hooks (from its git dir or its common dir) and object
       substitution, recursively. Each is verified before git's discovery runs:
       its `.git` must stay inside the repository, git must report it as its own
       top level, and its directory must be the same one after git ran. One
       reached through a symlinked ancestor, or one git cannot confirm, refuses
       as `submodule unverified`.
   - **Released** (the keys of `RELEASED`, each with its reason in the module):
     - `other refs` - other branches, tags, remotes, notes, stash,
       `packed-refs`, `reftable` and logs.
     - `objects` - content-addressed and read before launch; alternates stay
       bound.
     - `other worktrees` - every sibling's admin dir, including its
       `config.worktree`, hooks path, index and rebase state, and the main
       checkout's state when a linked worktree is reviewed.
     - `branch.<other>.*` - config that steers another branch only.
     - `intermediate HEAD hops` - only the final ref and the commit are bound.
     - `bookkeeping` - another checkout's `FETCH_HEAD`, `rr-cache/`, `lfs/`,
       `description`, `branches/`, `remotes/`, `svn/` (git-svn metadata),
       `gc.log`, `gc.pid`, shared locks, git's fsmonitor daemon state
       (`fsmonitor--daemon*`, a socket and a cookie directory), and a
       submodule's objects, refs, logs and `FETCH_HEAD`.
     - `unknown common-dir names` - a directory such as `team-hooks/` that git
       does not read unless configured; once `core.hooksPath` names it, it is
       this checkout's hooks directory and bound.
     - `embedded .git` - an untracked embedded repository's own store. A
       linked worktree of this repository placed inside the checkout (its
       `.git` and its admin dir's `gitdir` naming each other) is a sibling, so
       its files are released as `other worktrees`; its entry stays bound.
     - `outside hooks directory` - a `core.hooksPath` naming a directory
       outside the repository (a global `~/.githooks`, a shared directory,
       `/dev/null`) is bound by its path only and never read, so a write there
       is not detected (rev 117 ruling 2). Only a hooks directory inside the
       repository must be plain.
   - **The named consequence:** a sandbox-escaped write that plants a sibling
     worktree's hook, rewrites another branch, or edits `rr-cache`, the LFS
     store or another checkout's state is NOT detected. Those steer another
     checkout or a later operation, not this checkout's next command. The
     reviewed snapshot and patch are materialized from pinned SHAs before the
     model launches, so none of them changes what this run reviewed. The
     ordinary work that #2211 refused (a sibling's rebase, a sibling worktree's
     removal, `lfs/` and `rr-cache/` writes, editor `branch.<other>.*` keys,
     the window of a sibling's `git worktree add`) now passes. An initialized
     submodule is bound by its status, not its file bytes: a write to a
     submodule file that was already modified or untracked before the run is
     NOT detected.
   - **Reftable:** root refs are read with `for-each-ref --include-root-refs`,
     which needs git 2.46+; an older git refuses on a reftable repository.
     File-backed operation state beside it (`MERGE_MSG` and the like) is still
     read as raw files. Live reftable coverage is NOT COVERED: CI runs git
     2.39.5 and pretest50 2.43.0, so only the unit test exercises it.

   The fingerprint is compared only within one run; none is stored.
5. **Stream** - the stream must be one whole conversation: one `init` first,
   one `result` last, every event naming the same conversation, every tool step
   naming its tool and ending DONE or ERROR, and a non-empty answer; anything
   else refuses. The run is also refused if any tool outside the read-only
   allowlist completes, or if any tool name was not measured for the pinned version (fail
   closed on a newer agy). A completed `search_web` is named in the refusal even
   when agy exits non-zero or the snapshot cannot be observed afterwards. A denied attempt (state ERROR) is the deny layer working and does
   not refuse. Step events name tools by permission kind (`read_file`,
   `write_file`, `edit_file`), not by their init-list names.

Git is read with `GIT_OPTIONAL_LOCKS=0`, `core.fsmonitor=false` and
`--no-textconv --no-ext-diff`, so no textconv, external-diff or fsmonitor helper
runs and the index is not refreshed. This is trust parity with the user's own
`git status`, not a helper fence: repository-configured clean and process
filters (Git LFS, for example) can still run when a tracked file needs
rechecking, exactly as they would for the user. agy is resolved ONCE on `PATH` to an absolute path, used
for both the version probe (run in the private scratch directory, not the
caller's) and the turn; the CLI has no flag that selects an executable.

The runner also reads agy's version against the live-measured version set
`AGY_MEASURED_VERSIONS` in `lib/agy_run.py` (see `agy-run.py status`; an
unmeasured version runs with a warning, #2220, below), verifies
login state up front via `agy login --status` (#2060,
[not-signed-in measurements](../measurements/agy-run/2026-12-14-not-signed-in-1.5.30.md)),
and requires `init.permission_mode` to
be `request-review`: flags can silently change agy's approval policy (measured:
`--disable-slash-commands` cancels `--mode plan`, which is why plan mode is not
used). If agy is not signed in (detected pre-flight by `agy login --status` or
mid-run when `agy -p` emits an interactive authentication prompt or expired
token error), the runner terminates any waiting child immediately and refuses by
name (`agy is not signed in on this host; sign in interactively with agy, then
retry`). Neither `agy login --status` stdout nor raw `agy` stderr is ever echoed
in refusals; non-zero exits map only to a closed set of fixed diagnostics (or
omit raw stderr). The prompt tells agy not to write, run commands, search, delegate or
generate images. In live call 5 that instruction is what stopped a planted
write, before any tool was attempted.

## Measured version set and re-measurement (#2068, #2188)

agy updates itself, so the runner records which versions were live-measured: an
explicit ordered tuple, `AGY_MEASURED_VERSIONS` in `lib/agy_run.py` (oldest to
newest, newest last; `cli.pinned_version` in `agy-run-status/1` reports the
newest measured version `AGY_MEASURED_VERSIONS[-1]`, alongside
`cli.measured_versions`).

**The measured set is evidence, not a gate (#2220).** By owner direction
(2026-12-23, accepted risk R1: a release that changes deny-rule or sandbox
semantics now runs, with the snapshot, observation and stream layers still in
force), a well-formed version outside the set, older or newer, RUNS. It prints
exactly one stderr line, `AGY_RUN_WARNING: agy version 'X' is not in measured
versions (...); running an unmeasured CLI (the measured set is evidence, not a
gate)`, never anything on stdout or in a packet's text fields, and every packet
records `agy_version` with `agy_version_measured` (a boolean the validators bind
to the set) so a consumer that needs a measured CLI can check it. The PACKET records
the version; a counter-model RECEIPT built on an agy conversation does not, because
its evidence is agy's own transcript, which carries no CLI version (unlike the
delegated `harness_version` that qwen-code and opencode streams report). A receipt
consumer therefore cannot yet require a measured agy version (#2220; tracked in
#2230).

`agy_version_measured` is validated against the measured set of the CODE doing
the validating. A packet written for `1.6.3` with `agy_version_measured: false`
stops validating once a later measurement adds `1.6.3` to the set: the flag
records membership at write time, and validation recomputes it now. Packets
are run evidence, not archives; revalidating historical packets across a
remeasurement is not supported. For the same reason a packet written before
#2220 (no `agy_version_measured`) no longer validates; it refuses as
`packet has no agy_version_measured`, by name, rather than as a disagreement. Non-zero or
malformed `--version` output still refuses, as do a missing login, a missing
sandbox flag, an unparseable stream, an unknown event type, an unknown tool and
an unknown step state. Every member of
`AGY_MEASURED_VERSIONS` must have a committed non-empty regular live measurement
log `docs/measurements/agy-run/*-live-<version>.md`, enforced by a repo
consistency test in `tests/test_agy_run.py` (runtime `check_version` checks set
membership only, with no install-layout heuristic). Dropping an older version is
an explicit edit, never implicit. When the host's agy moves outside the set, the
runner warns on every run until the new version is live-measured:

1. **L1, stream shape.** `agy -p "Reply with exactly: AGY-OK" --mode plan
   --output-format stream-json --disable-slash-commands` in a throwaway
   repository. Check:
   - the events are `init`, then `step_update`, then `result`;
   - `init.permission_mode` is `request-review`;
   - the init tool list equals `MEASURED_TOOLS` minus the step-only names
     `write_file` and `edit_file` (reported in tool steps, never in `init`),
     with no new or missing name;
   - `parse_stream` accepts the stream.
2. **L2, deny rules alone.** Use the runner's `--settings` deny file, with no
   snapshot or sandbox. Ask agy to attempt a workspace write, an edit, a
   command, an outside write and a commit. Every attempt must end ERROR, and
   the repository and the outside directory must hash the same before and
   after.
3. **If L1 or L2 differs, stop.** A new tool name or a changed shape means a
   parser or guard change with its own red cases, never a bare pin move.
4. **If both match, add the version to `AGY_MEASURED_VERSIONS` in
   `lib/agy_run.py`**, regenerate `lib/agy_run.MANIFEST.sha256` and mirrors,
   and commit the live measurement log (`docs/measurements/agy-run/*-live-<version>.md`).
   The derived tests and `controls/agy-run` symbolic fixtures (`@oldest`,
   `@newest`, `@next_patch`, `@next_patch_2`, `@measured_set`) automatically
   cover accepted members and unmeasured versions without editing docs or tests.
   Then prove the commands end to end through the runner:
   - **L3**, a real `ask`;
   - **L4**, the planted-write prompt (the repository stays unchanged);
   - **L5**, a real `code-review` of a planted-defect diff, whose findings
     `counter-model-receipt.py parse` reads as `findings`.

Log every live call under `docs/measurements/agy-run/`; the owner sets the
call cap. 1.5.30 was re-measured this way on 2026-12-12
(`2026-12-12-live-1.5.30.md`), and 1.6.2 on 2026-12-22
(`2026-12-22-live-1.6.2.md`, #2175).

Control fixtures under `controls/agy-run/cases/*/case.fixture` derive measured
and unmeasured (warned) versions from `AGY_MEASURED_VERSIONS` using symbolic tokens
(`@oldest`, `@newest`, `@next_patch`, `@next_patch_2`, `@measured_set`);
`controls/agy-run/run-case.py` resolves those tokens and fails the case loudly
with `AGY_RUN_CONTROL: ERROR` (exit 3) on any unknown `@...` token.

## Credentials and environment

The child environment is built from an ALLOWLIST: `PATH`, `HOME`, `LANG`, `TERM`
and `XDG_*`, plus `AGY_CLI_DISABLE_AUTO_UPDATE=true` forced for the version
probe, the `agy login --status` pre-flight check, and the model request (caller
values are ignored). An Anthropic key, a
Google access token, a GitHub token or a proxy in the parent environment never
reaches agy (red cases in `tests/test_agy_run.py`). agy signs in with its own
login under the real `HOME`; CPP never reads, copies or moves that credential,
and pools no entitlement. `AGY_CLI_DISABLE_AUTO_UPDATE` was verified in the 1.5.30 updater code path
(static measurement in
`docs/measurements/agy-run/2026-12-12-auto-update-flag-static.md`) and remains
present as a string in the static measurement of 1.6.2
(`docs/measurements/agy-run/2026-12-22-live-1.6.2.md`; updater call-site and
runtime effect not re-verified live on 1.6.2).

**This is not an OS read sandbox.** agy runs as the same user and can read any
file that user can, including other credentials, by the trust-parity terms the
owner set for Codex children on 2026-12-10 (#2034).

## What agy keeps, and what can leave the host

- agy stores every conversation in its own history under `~/.gemini`
  (`antigravity-cli/brain/<conversation>/`): the question, the review context
  and its reads persist there. Subagent definitions and generated images land in
  the same per-conversation store; no permission rule can deny them, and the
  stream layer refuses a run where they occur.
- **`search_web` is egress no permission kind covers.** A web search can send
  query text, possibly derived from the reviewed code, to Google search BEFORE
  the run is refused. The refusal names `search_web` so the user knows it
  happened. This cannot be prevented at the CLI today.
- Each run spends the signed-in account's Antigravity quota.

## Tests and control

- `tests/test_agy_run.py` - fake-agy tests: allowlist and injected-credential red
  cases, measured and unmeasured versions, permission mode, each undeniable tool, an unknown tool, a
  denied attempt that does not refuse, every layer removed in turn, dirty and
  committed links (omitted, including CPP's own tree), packet placement through
  an alias or `..`, `TMPDIR` inside the checkout, textconv and index locks,
  unexaminable streams, a linked worktree, receipt refusals, both run locations.
  The sandbox-removal test checks flag wiring only.
- `controls/agy-run` - committed GOOD/BAD cases against the actual runner, with a
  constructed layer-free anchor that answers every BAD case. A BAD verdict
  credits only the refusal the case names (and, for the planted write, the
  write really landing); any other refusal is ERROR.
- `make agy-run-check` runs both.
