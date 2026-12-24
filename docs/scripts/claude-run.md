# claude-run

`scripts/claude-run.py` (library: `lib/claude_run.py`) owns `/claude:ask` and
`/claude:code_review` (#2061). It runs the Claude Code CLI headless (`claude -p`)
as a read-only second opinion from non-Claude harnesses (Codex, Antigravity/AGY,
pi, Qwen Code) and writes a structured packet.

```bash
claude-run.py ask         --root REPO --output PACKET [--network] [--model MODEL] < question
claude-run.py code-review --root REPO --base REF --output PACKET [--model MODEL]  < context
claude-run.py validate    --input PACKET
```

- **Exit 0**: answered; packet written outside the checkout and its git
  metadata (mode `0600`).
- **Exit 3**: unavailable or refused (`CLAUDE_RUN: refused (<reason>)` on
  stderr); nothing claimed and no packet written.
- **Exit 2**: usage error.

## Five read-only layers

1. **Tool allowlist & policy** (`tools`): `--tools Read,Glob,Grep` (plus
   `WebFetch,WebSearch` only on `ask --network`; `code-review` refuses
   `--network`), `--disallowed-tools` covering mutating/command/agent tools,
   `--permission-mode dontAsk`, `--permission-prompts none`,
   `--strict-mcp-config`, `--disable-slash-commands`, `--no-chrome`.
2. **Restricted & safe mode** (`restricted`): `--restricted` and `--safe-mode`
   confine file tools to the snapshot workspace, disable user/project/local
   settings, hooks, and plugins, and keep operator OAuth login active (unlike
   `--bare`, which disables OAuth/keychain).
3. **Committed snapshot** (`snapshot`): private `0700` scratch directory outside
   the checkout and its linked-worktree git metadata (`--absolute-git-dir` and
   `--git-common-dir`, checked before probing `TMPDIR`/`TEMP`/`TMP`), holding a
   `0444`/`0500` copy of ONE committed tree materialized via interleaved
   `git cat-file --batch` I/O (no pipe deadlock on large repos) with symlinks
   and submodules omitted. Prompts are delivered over bounded child stdin (never
   argv) so large diffs never hit Linux `MAX_ARG_STRLEN`. `code-review` refuses
   dirty checkouts.
4. **Observation** (`observation`): before/after fingerprints of the source
   checkout and snapshot; any change refuses. Cleanup never follows a swapped
   workspace symlink. The fingerprint reads safely (#2227): every checkout
   path is opened one component at a time beneath the checkout root without
   following links, so a symlinked or non-directory ancestor is recorded by
   kind and by its full path prefix (so `a/a/file` tells the outer `a` from
   the inner one), hashed once as the link or file it is, and never traversed,
   and no byte outside the checkout is read. The root's own metadata comes from
   its open descriptor, so search permission on its parent is enough (on
   Linux; search-only traversal needs `O_PATH`, and elsewhere a traversed
   directory must also be readable). The
   directory walk lists directories through descriptors and never looks up a
   symlink's target: a symlink is bound by its link text as the tracked or
   untracked entry git lists, so its target vanishing, changing type or sitting
   on a stalled mount does not move or block the fingerprint. The
   nested-repository probe opens its directory beneath the root the same way,
   and opens a `.git` file's `gitdir:` target only when it lies beneath
   a descriptor already held (the root, its git dir or common dir), one
   component at a time without following links; a target anywhere else is
   never opened by the fingerprint's own reads. Git's own untracked discovery
   (`status`, `ls-files --others`) may still read a nested `.git` pointer and
   check its target, read-only and time-bounded, exactly as a user's
   `git status` in that checkout does; a timeout refuses, never a partial
   listing. The repository check reads only beneath those held
   descriptors, as git's own check does (a valid `HEAD`, and `objects/` and
   `refs/` in the common dir that `commondir` names); git is never asked to
   resolve the pathname again, so a component swapped in between cannot steer
   it. A target through any symlink, one that cannot be read, or one that is
   not a repository means the directory is not treated as a nested
   repository, never a refusal: its directories are walked and bound, and its
   files are bound as git lists them. Every git-dir read (root refs, `HEAD`,
   config and info files, hooks, the per-worktree state) walks the same way
   from a held descriptor of the git dir, the common dir or a submodule's git
   dir, so a git-dir subdirectory replaced by a symlink is bound by its link
   text and never read through. The walks
   open each directory beneath the root and close it at once, so a wide
   checkout needs only a few descriptors. Every entry git lists (tracked or
   untracked) and every directory the walk enumerates is classified with
   lstat before anything opens it, and a file is read only after it is proven
   a regular file (and still the same one once open), so a FIFO, socket or
   device among them is recorded by type and mode and never opened. An
   untracked special file is outside that population: git does not list it,
   so it is not bound. A root ref (`HEAD`,
   `ORIG_HEAD` and friends) is read whole, with no size cap (`FETCH_HEAD`
   holds a line per fetched ref), and a file's bytes are streamed into a
   frame whose length fstat gave. A root ref that is a symlink to a valid ref
   name under `refs/` (`git check-ref-format`; git
   still writes `HEAD` as one under the deprecated `core.preferSymlinkRefs`)
   is bound by its link text and never followed; a symlink to anything else
   refuses, because git would follow it to a target the fingerprint does not
   read, and a FIFO, socket or device refuses rather than block. Every git
   call the fingerprint makes is bounded by `GIT_TIMEOUT_SECONDS` (120 s, about
   ten times the slowest call measured on a loaded host): a FIFO where git
   itself expects a file (`CHERRY_PICK_HEAD`, the index, config) refuses with
   "git did not answer within 120 s (git <command>)" instead of hanging the run. Every
   checkout entry and every stored git-dir value is length-framed and names
   its kind (absent, file or link), so two different file sets cannot hash
   alike; git's own NUL-terminated listings (the index, status, config
   entries) are hashed as git prints them.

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
       tracks files in it) is bound the same way.
     - `index` - the index (`ls-files -s`) and status.
     - `head_state` - HEAD's commit, the symbolic ref git reports, the HEAD file
       text and that branch's value.
     - `refs` - this checkout's root refs (`ORIG_HEAD`, `MERGE_HEAD` and the
       like) by stored value and exact name, and its per-worktree refs
       (`refs/bisect/`, `refs/worktree/`, `refs/rewritten/`).
     - `substitution` - `refs/replace/*` by value, `objects/info/alternates` and
       `http-alternates`, `info/grafts`, `shallow`. One that is a symlink is
       bound by its link text and, when the target is inside the repository, by
       the target's bytes (git reads through the link). One reached through a
       symlinked directory refuses, since its bytes cannot be bound.
     - `config` - local and worktree-scope config with includes, as git
       evaluates it for this checkout (`config --list --show-scope`), minus
       `branch.<other>.*`; `info/attributes`, `info/exclude` and
       `info/sparse-checkout` (when `info/` itself is a symlinked directory,
       these are bound by its link text only). The fingerprint needs git 2.31+
       (`rev-parse --path-format`); an older git refuses by name rather than
       guess.
     - `hooks` - the hooks directory git would run here
       (`rev-parse --git-path hooks`, so `core.hooksPath` and worktree config
       count). A hook symlink is bound by its link text, plus its target's bytes
       when the target is inside the repository, streamed at any size.
     - `gitdir` - this checkout's own git-dir state: `config.worktree` (its
       entry shape; its values are in `config`, minus `branch.<other>.*`),
       `rebase-merge/`, `rebase-apply/`, `sequencer/`, its locks and the rest of
       its admin dir except `modules/` (for the main checkout: `index`,
       `config.worktree`, `rebase-merge/`, `rebase-apply/`, `sequencer/` and
       split-index files, with their locks, and nothing else, so an unknown
       name is released in both layouts).
     - `submodules` - each submodule initialized in this checkout: its HEAD,
       status, config, hooks (from its git dir or its common dir) and object
       substitution, recursively. A gitlink is established beneath the root
       without following any component; one reached through a symlinked
       ancestor is recorded by that ancestor and never looked into.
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
       `gc.log`, `gc.pid`, shared locks, and a submodule's objects, refs, logs
       and `FETCH_HEAD`.
     - `unknown common-dir names` - a directory such as `team-hooks/` that git
       does not read unless configured; once `core.hooksPath` names it, it is
       this checkout's hooks directory and bound.
     - `embedded .git` - an untracked embedded repository's own store. A
       linked worktree of this repository placed inside the checkout (its
       `.git` and its admin dir's `gitdir` naming each other) is a sibling, so
       its files are released as `other worktrees`; its entry stays bound.
     - `outside hook targets` - a hook symlink's target outside the repository
       is bound by link text and never read; inside or outside is decided from
       the link text alone, so the target's removal, recreation or change of
       type is not detected. A symlinked object-substitution file follows the
       same rule.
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
5. **Stream & process supervision** (`stream`): strict UTF-8 decoding for
   accepted streams (with tolerant decoding preserved for egress observation),
   strict unique-key NDJSON `stream-json` verification (single `init` and
   `result`, consistent `session_id` on every event, role-specific content
   blocks, verified real `claude/<model>`, every completed tool inside the
   active allowlist, unknown and `server_tool_use` blocks fail closed with
   explicit egress disclosure), and full process-group `SIGTERM`/`SIGKILL`
   cleanup on auth prompt, timeout, or interruption.

## Credentials, auth, and quota diagnostics

The child environment is built strictly from an ALLOWLIST (`PATH`, `HOME`,
`LANG`, `TERM`, `XDG_*`). Foreign provider keys and proxies never reach Claude.
CPP never reads, copies, or moves Claude credentials.

Before materializing a snapshot or launching a turn, `check_login` runs
`claude auth status --json` and refuses missing or expired logins by name
(`claude is not signed in on this host; sign in interactively with claude auth
login, then retry`) without echoing account details or raw stderr. Quota or
rate-limit exhaustion refuses by name (`claude quota or rate limit is exhausted
on this host; wait for reset or check usage, then retry`), and generic non-zero
exits emit only closed fixed diagnostics (`raw stderr omitted`).

The quota classifier (`_classify_stream_auth_or_quota`) reads exactly these
stream keys, each still validated by the closed classifier: on a `result` event
`error`, `result` (only when `is_error` is `true`) and the `errors` list; on an
`assistant` event `error`. It never reads a `rate_limit_event`.

### Stream drift is observable, not blocking (#2220)

By owner direction (2026-12-23, accepted risk R1, #2220), drift in a frame
nothing reads warns instead of refusing. A `rate_limit_event` must still carry a
non-empty `uuid`, a dict `rate_limit_info` and the session's `session_id`, or the
run refuses. Beyond those required keys, an unrecognised top-level key, a
malformed optional `written_at`, or a `rate_limit_info` shape outside the
recorded allowlist (#2105, #2205) is ignored and named in one stderr line:
`CLAUDE_RUN_WARNING: claude rate_limit_event carries unrecognised fields
(ignored): <names>`, or `CLAUDE_RUN_WARNING: claude rate_limit_info has an
unrecognised shape (ignored): <detail>`. Key names are sanitized (at most 64
characters of `[A-Za-z0-9_.-]`, anything else shown as `<unrecognised>`); values
are never printed, and nothing reaches stdout or the packet. Unknown event
TYPES, unknown tools and unparseable streams still refuse: a new event type
could carry tool activity, so it is not drift.

## Counter-model receipt integration

`/claude:ask` runs with `--no-session-persistence`. `/claude:code_review`
passes an explicit `--session-id <uuid>`, frames the canonical `git diff`
inside `<cpp-review-patch>...</cpp-review-patch>` on stdin, validates the
answer against the shared `scripts/counter-model-receipt.py` findings parser
and canonical finding kinds (`correctness`, `security`, `edge-case`,
`test-adequacy`, `plan-bookkeeping`, `simplification`), and verifies that the
persisted `<uuid>.jsonl` transcript resolves through `ClaudeAdapter` before
emitting `provenance: "session-persisted"`. Pass `--scope diff-only
--reviewer-session-id <uuid>` to `scripts/counter-model-receipt.py write` to
render the receipt without ever enabling shell/Bash access.

## Packaging and qualification status

- **Helper installation**: `scripts/flow-helpers-install.sh` installs
  `claude-run.py` (and paired `lib/claude_run.py` + `lib/counter_model/` in
  non-checkout bundles) into `~/.claude/scripts/`.
- **Antigravity (AGY)**: `lib/antigravity_commands.py` packages `claude/ask`
  (`claude-ask`) and `claude/code_review` (`claude-code_review`).
- **Codex**: `scripts/codex-skill-sync.py` remains byte-frozen under the
  `#1889 B` / `#2023` option A ruling (`claude` is registered in
  `UNPACKAGED_FAMILIES`); Codex sessions invoke `~/.claude/scripts/claude-run.py`
  directly until the generator freeze is lifted.
- **Tests & controls**: `tests/test_claude_run.py` and `controls/claude-run`
  (`make claude-run-check`) verify all five layers, auth/quota/non-echoing
  refusals, `/codex:code_review` findings-schema parsing, and end-to-end
  `counter-model-receipt.py write --reviewer-session-id` rendering.
- **Live smoke qualification**: live headless Claude calls (capped at 5 calls)
  are queued for after the operator's weekly Claude quota reset and will be
  recorded under `docs/measurements/claude-run/`.
