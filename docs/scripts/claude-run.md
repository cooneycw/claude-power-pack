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
   workspace symlink. How the fingerprint reads (#2227, restructured after the
   agy design review):
   - **One reader.** Every filesystem read goes through one primitive in
     `lib/source_fingerprint.py`, `_Tree`: a directory held open by
     descriptor, read beneath one component at a time without following
     links. A file is read only once lstat and fstat prove it the same regular
     file, so a FIFO, socket or device is never opened and nothing blocks. A
     test parses the module and fails on any filesystem call outside `_Tree`.
     The root's own metadata comes from its open descriptor, so search
     permission on its parent is enough (on Linux; search-only traversal needs
     `O_PATH`, and elsewhere a traversed directory must also be readable).
   - **Working tree: walked, never discovered by git.** Git's own
     working-tree discovery never runs (no `status`, no `ls-files --others`,
     no `diff` in any digest; agy design read 2, rev 122). The walker lists
     the non-ignored tree by descriptor, asking `check-ignore --stdin` once per
     depth (an ignored directory is never entered), and hashes tracked
     entries, untracked entries and every non-ignored directory itself, by
     type and mode, with its bytes or link text. A symlinked or non-directory
     ancestor is recorded by its full path prefix (so `a/a/file` tells the
     outer `a` from the inner one), hashed once as the link or file it is, and
     never traversed. A symlink's target is never looked up, so its target
     vanishing, changing type or sitting on a stalled mount does not move or
     block the fingerprint. An untracked FIFO, socket or device is recorded by
     type and never opened.
   - **Git: metadata only.** Git is asked only `rev-parse`, `symbolic-ref`,
     `for-each-ref`, `config --list --null --includes --show-scope`,
     `ls-files -s -z` and `check-ignore --stdin -z`, with `core.fsmonitor`,
     the untracked cache and `submodule.recurse` off, `protocol.allow=never`
     and `GIT_NO_LAZY_FETCH=1`. None of these runs a clean or smudge filter,
     textconv, external diff, fsmonitor or hook, and none fetches: they read
     the index, refs and config, and never an object a partial clone lacks.
     `GIT_NO_LAZY_FETCH` is measured honoured on git 2.43.0 as installed
     here (2026-12-24: in a `--filter=blob:none` clone, `cat-file` on a
     missing blob refused "lazy fetching disabled" with it set and fetched the
     blob without it). It is NOT measured on CI's 2.39.5; a git that ignores
     it loses nothing here, because the listed calls read no object: under
     `GIT_TRACE` in the same partial clone, `ls-files -s` and `for-each-ref`
     started no subprocess at all.
   - **Git metadata: plain, or refuse.** Bound git metadata (the root
     `.git`, `HEAD` and the root refs, config and info files, hooks, object
     substitution, this checkout's own git-dir state) and every `.gitignore`
     in a walked directory must be regular files and real directories, checked
     before git reads them. A symlink, FIFO or other special file there
     refuses by name with its remedy, one rule for all git metadata (rev 123
     ruling 1c withdrew the symlinked-`.git` exception; some multi-repository
     tools use that layout, and they refuse with the remedy below). A path git
     names with `.` or `..` components refuses rather than being normalized:
     git resolves it physically, and a normalized spelling could name another
     file.
   - **One `.git` rule.** A `.git` entry anywhere in the walked tree that is
     neither the root's own nor a registered submodule's (a `160000` gitlink)
     refuses, and so does one above a tracked file in an ignored directory.
     No pointer is classified or followed: an untracked embedded repository,
     a linked worktree in a non-ignored directory, and a fixture `.git` file
     all refuse alike, and ignoring their directory releases them.
   - **Submodules, established by descriptor.** A gitlink's `.git` is absent
     (an uninitialized submodule, walked as plain tree), a real directory, or
     a regular `gitdir:` file. The pointer is walked literally by descriptor,
     with no link followed and no lexical normalization, and the directory it
     reaches must be the same one (device and inode) as one reached by
     descending only from the parent's held git dir or common dir into
     `modules/` (rev 123 ruling 1d). The submodule's directory, git dir and
     common dir are held before git is asked anything about it; git must then
     report exactly those directories, and they must be the same ones after
     git ran.
   - **One partition of the git dir.** Every top-level entry of a git dir
     falls into exactly one class: a root ref (all-caps, not a directory;
     `refs`), `config.worktree` (by shape), released (`logs/`, `reftable/`,
     `modules/`, `fsmonitor--daemon*`), or this checkout's git-dir state
     (`gitdir`). A test pins the class of every name class and entry kind, so
     a directory such as `NOTES_MERGE_WORKTREE/` (a `git notes merge` in
     progress) is bound rather than falling between two rules.
   - **Git's environment.** Git runs with the checkout's own environment
     minus the variables that redirect it to another repository or file set
     (`_GIT_ENV_STRIP`: `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`,
     `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`,
     `GIT_COMMON_DIR`, `GIT_NAMESPACE`, `GIT_GRAFT_FILE`, the legacy
     `GIT_CONFIG`, `GIT_CONFIG_PARAMETERS`, `GIT_DIFF_OPTS`,
     `GIT_EXTERNAL_DIFF`). Everything else is kept, so a host that supplies
     `safe.directory` through `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`, a
     `GIT_CONFIG_GLOBAL`, or a git that needs `LD_LIBRARY_PATH` reviews as
     usual, and config supplied that way is effective config, bound in
     `config` (rev 120, overruling rev 117's allowlist). The runner's own git
     (`repo_root`, the snapshot, the review diff) uses the same function,
     `_git_env`, so the two never see different environments.
     `GIT_NO_LAZY_FETCH=1` is the fingerprint's alone: the runner's diff and
     snapshot read objects, so in a partial clone they still fetch a missing
     blob on demand. Every
     git call is bounded by `GIT_TIMEOUT_SECONDS` (120 s, about ten times the
     slowest call measured on a loaded host) and runs in its own process
     group, killed whole on a timeout: a FIFO where git itself expects a file
     (`CHERRY_PICK_HEAD`, the index, config) refuses with "git did not answer
     within 120 s (git <command>)" instead of hanging the run.
   - **Framing.** Every entry and stored value is length-framed and names its
     kind, so two different file sets cannot hash alike; root refs and other
     files are streamed with no size cap (`FETCH_HEAD` holds a line per
     fetched ref). Git's own NUL-terminated listings (the index, status,
     config entries) are hashed as git prints them.
   - **Threat boundary.** Static traps planted before the run are refused,
     and changes made during the run are detected afterwards. A concurrent
     same-user process that swaps paths while a git subprocess runs is NOT
     defended: git takes pathnames. The one check kept around git is that each
     submodule's directory, git dir and common dir are the same directories
     (device and inode) after git ran as before.
   - **What refuses, and what to do** (the keys of `REFUSES`; every refusal
     names its remedy on the same line, after `Remedy:`):

     | Refusal | When | What to do |
     |---|---|---|
     | `not plain` | a symlink, FIFO or other special file in bound git metadata or a walked `.gitignore`, including a symlinked root `.git` | replace it with a regular file or a real directory (a `.git` symlink with a `gitdir:` file) |
     | `symlinked hook` | any hook that is a symlink, or a symlinked hooks directory | point `core.hooksPath` at a tracked directory of regular files |
     | `stray .git` | a `.git` in the working tree that is neither the checkout's own nor a registered submodule's | add its directory to `.gitignore`, register it as a submodule, or move it out |
     | `submodule unverified` | a submodule whose git dir is not a real directory under its parent's `modules/` reached without a symlink, or which git reports differently | run `git submodule absorbgitdirs`, or `git submodule deinit <path>` |
     | `submodule moved` | a submodule directory or git dir replaced while git ran | re-run once nothing else writes to the checkout |
     | `non-canonical path` | git names a bound path with `.` or `..` components (`core.hooksPath = tools/../hooks`) | give it a canonical path |
     | `unreadable` | a directory or file the fingerprint must read cannot be read | make it readable, or add it to `.gitignore` |
     | `git` | git failed, did not answer within 120 s, or is older than 2.31 | run `git status` in the checkout to see why, replace any FIFO git reads, or upgrade git |
     | `descriptors` | the fingerprint ran out of file descriptors (EMFILE or ENFILE) at any open; it holds 2 to 3 per initialized submodule (its directory, git dir and, when separate, common dir) for the whole call, with no cap | raise the open-file limit, or review from a checkout with fewer initialized submodules |
     | `dirty unknown` | the pre-launch dirty check meets a filter driver it cannot disable by name | rename the driver |

     The known refusals, each planted by a test with its one-line remedy:
     `untracked embedded repository`, `in-tree linked worktree` (in a
     non-ignored directory), `tracked files under a stray .git`,
     `symlinked root .git`, `symlinked .gitignore`,
     `symlinked hooks directory`, `symlinked metadata`, `FIFO root ref`,
     `non-canonical hooksPath`, `submodule gitdir outside modules` (run
     `git submodule absorbgitdirs`) and `submodule pointer through a symlink`.

     **Dirty is a precondition, never a digest** (rev 123 ruling 1a). A code
     review refuses an uncommitted or untracked change before launch. That
     check runs once, before the model, and is never compared: the walker's
     untracked entries, `diff-index --cached --quiet HEAD`, and
     `status --porcelain --untracked-files=no --ignore-submodules=all` with
     every `filter.<name>` driver config names (includes too) switched off by
     `-c`, then each submodule the same way. No filter, textconv, external
     diff, fsmonitor or hook program runs. A file whose stat data is stale
     under a clean filter (LFS, eol) reads dirty, because the filter that
     would normalize it is off: run `git status` once to refresh the index,
     then re-run.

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
       non-ignored directory set, all found and read by the path-safe walker,
       and the contents of an uninitialized submodule directory (one with no
       `.git`).
     - `index` - the index entries (`ls-files -s`); the index file's bytes are
       in `gitdir`. An unstaged edit moves `files`, not `index`.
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
       count), when it is inside the repository, as plain files streamed at any
       size. Rev 121 withdrew every hook-link exception: any hook that is a
       symlink, and a symlinked hooks directory, refuses as `symlinked hook`.
       No `core.hooksPath` override is passed to the fingerprint's own git
       (rev 123 ruling 1b), so git's answer is the real hooks directory.
     - `gitdir` - this checkout's own git-dir state, by the one partition
       above: `config.worktree` (its entry shape; its values are in `config`,
       minus `branch.<other>.*`), and every other entry of a linked worktree's
       admin dir except `logs/`, `reftable/`, `modules/` and fsmonitor state
       (for the main checkout: `index`, `rebase-merge/`, `rebase-apply/`,
       `sequencer/`, `NOTES_MERGE_WORKTREE` and split-index files, with their
       locks, and nothing else, so an unknown name is released in both
       layouts).
     - `submodules` - each submodule initialized in this checkout: its files
       and index (walked as for the checkout itself), git dirs, HEAD, config,
       hooks and object substitution, recursively, each established by
       descriptor as above. Its root refs and git-dir state are released.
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
       submodule's objects, refs, logs, `FETCH_HEAD` and git-dir state.
     - `unknown common-dir names` - a directory such as `team-hooks/` that git
       does not read unless configured; once `core.hooksPath` names it, it is
       this checkout's hooks directory and bound.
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
     the window of a sibling's `git worktree add`) now passes. A linked
     worktree kept inside the checkout passes only in an ignored directory
     (the usual `.worktrees/` layout).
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
