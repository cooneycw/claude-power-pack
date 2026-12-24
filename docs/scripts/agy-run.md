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
   user refuses exactly as a child write would. What the source fingerprint
   binds and what it releases (#2196/#2211) is the whole claim this layer makes:
   - **Bound:** HEAD, and the branch it points through by name and by value;
     the index, status, tracked file/dir modes and bytes and untracked
     non-ignored content of this worktree; this worktree's own git-dir except
     its reflogs; `refs/replace/*` by value, loose or packed, because a replace
     ref makes git substitute one object for another wherever it reads it; and,
     from the shared common dir, the files that change how git behaves: the
     effective `config` (includes followed; a symlinked `config` also by its
     link target), `hooks/`, `info/`, `objects/info/alternates` and
     `http-alternates`, `description`, `branches/`, `remotes/`, `rr-cache/`
     (rerere replays its resolutions in later merges) and `shallow` (it strips
     parents from the commits it names), and any unknown top-level name, so a
     hooks directory kept elsewhere in the common dir stays bound. For every
     worktree entry, its `commondir` (accepted while it resolves to this common
     dir, so an ordinary `git worktree add` passes; a surviving entry without
     one is bound), its `config.worktree` with its includes followed, and its
     `rebase-merge/`, `rebase-apply/` and `sequencer/` (todo lists hold commands
     git executes on `--continue`); the same for the main checkout. This
     checkout's root refs (`ORIG_HEAD`, `MERGE_HEAD`, `MERGE_AUTOSTASH` and the
     like) are bound by stored value and exact name: raw files under the files
     backend, `for-each-ref --include-root-refs` under reftable (git 2.46+, else
     the run refuses).
     The main checkout's `config.worktree` includes are followed in every review,
     and both a configured `core.hooksPath` and a symlinked default `.git/hooks`
     resolving inside the common dir are walked even under released metadata.
     While the shared config holds any `includeIf`, no
     `branch.<other>.remote` entry is released. Exemptions for temp and lock
     names cover plain files only, never a directory of that name. When the main
     checkout is the reviewed root, its own `FETCH_HEAD`, its per-worktree refs
     (`refs/bisect/`, `refs/worktree/`, `refs/rewritten/`, walked with their
     lock files) and its per-worktree lock files. In both layouts this
     checkout's per-worktree refs are also bound by value, whatever the ref
     backend.
   - **Released**, because sibling worktrees change them during ordinary work
     and the review never reads them after launch (`RELEASED_GIT_PATHS` in
     `lib/agy_run.py`, pinned by a test as a superset of `lib/claude_run.py` by
     `modules/* (bookkeeping)` until #2227, with executable exclusions derived
     from pinned constants):
     `refs`, `packed-refs`, `logs`, `objects`, `reftable`, `info/refs` (and its
     `info/refs_*` temp file), `FETCH_HEAD` (in a linked review), `worktrees`,
     `gc.log`, `gc.pid`, `packed-refs.new`, `*.lock` at the common-dir top level
     (only shared-file locks in the main checkout's review), `branch.<other>.*`
     config entries (only `remote`, `merge`, `rebase` and `description`, and
     `remote` only while every value it has names a configured remote, so a
     redirect to a URL, a path or `.`, or one exposed by removing an override,
     stays bound), `<main checkout state>` (its all-caps pseudo-ref files,
     `index` and `sharedindex.*`, `info/sparse-checkout`) when the reviewed root
     is a linked worktree, and `modules/* (bookkeeping)` (shared object, ref,
     reflog, reftable, `FETCH_HEAD`, `packed-refs`, `info/refs`, `info/packs`,
     and lock bookkeeping inside initialized `.git/modules/` submodule gitdirs,
     while submodule `config`, `hooks`, `objects/info/alternates`, `HEAD`, and
     `index` stay bound). A sibling's `gc` packs even this worktree's own loose
     branch ref and expires its reflog, which is why the branch is bound by
     value and reflogs are released everywhere.
   - **What this no longer detects:** an escaped child writing an unrelated ref
     (any ref outside `refs/replace/`) or a reflog, or deleting objects. In a
     shared common dir those writes cannot be told apart from a neighbour's
     commit, fetch or `gc` prune, so binding them refused every review in a busy
     repository. It is acceptable because such refs and reflogs are not
     executable and do not change how git reads objects, and this run's snapshot
     and reviewed patch are materialized from pinned SHAs before agy launches,
     so no ref or object removal can change what this run reviewed. Nor does it
     detect a moved shared ref pointing at content an escaped child wrote:
     sibling workers would then merge or push that content, so the integrity of
     other workers' inputs is a residual risk this layer does not cover. The
     integrity of the source repository's object store is not part of this
     claim, and binding `refs/replace/*` does not close object substitution: a
     planted pack that shadows an existing object, or a rewritten commit-graph
     that changes parent lists, is not detected, because a sibling's `gc`
     rewrites both in ordinary work. Similarly, switching a sibling's
     `branch.<other>.remote` from one already-configured remote to another
     already-configured remote is released alongside `push -u` bookkeeping.
   - **What still refuses in ordinary work (known limits):** these bind on
     purpose, because the released set is an allowlist of state proven
     sibling-only, and widening it is a follow-up decision (#2227):
     - a sibling with any rebase in progress. The default backend writes a todo
       list for every `git rebase` and `pull --rebase`, so under `pull.rebase`
       or `branch.autoSetupRebase` that includes a routine `git pull`. The same
       applies to a `git am`, a multi-commit cherry-pick or revert, and, with
       rerere enabled, a sibling `gc` that prunes `rr-cache`. In a parallel wave
       that rebases onto main, this is common, not rare;
     - in a Git LFS repository, a sibling writing the shared `lfs/` store;
     - a `branch.<other>.*` key other than the four released ones, such as a key
       an editor writes;
     - a fingerprint taken inside the brief window of a sibling's
       `git worktree add` (an entry without its `commondir` yet);
     - removing a worktree that carries a `config.worktree`, because the
       fingerprint cannot tell that from deleting the file to drop a setting;
     - a deepening or unshallowing fetch in a shallow clone;
     - in a linked review, a sibling checkout, commit, or `git submodule update`
       that changes the main checkout's submodule `HEAD` or `index` under
       `.git/modules/` (submodule fetch bookkeeping is released, while submodule
       `HEAD` and `index` stay bound; tracked for parity in #2227).

     Each one fails closed.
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
