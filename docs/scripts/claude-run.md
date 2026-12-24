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
   its open descriptor, so search permission on its parent is enough. The
   directory walk lists directories through descriptors and never looks up a
   symlink's target: a symlink is bound by its link text as the tracked or
   untracked entry git lists, so its target vanishing, changing type or sitting
   on a stalled mount does not move or block the fingerprint. The
   nested-repository probe opens its directory beneath the root the same way,
   and walks a `.git` file's `gitdir:` target one component at a time without
   following links (search permission suffices). A target through any symlink
   means the directory is not treated as a nested repository: its directories
   are walked and bound, and its files are bound as git lists them. The walk
   opens each directory beneath the root and closes it at once, so a wide
   checkout needs only a few descriptors. Every checkout entry is classified with lstat
   before anything opens it, and a file is read only after it is proven a
   regular file (and still the same one once open), so a FIFO, socket or
   device is recorded by type and mode and never opened. A root ref (`HEAD`,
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
   "git did not answer within 120 s (git <command>)" instead of hanging the run. Every field
   of the checkout-entry digests (tracked, untracked, directories) and of the
   root-ref digest is length-framed, and every stored value names its kind
   (absent, file or link), so two different file sets cannot hash alike there;
   the git-metadata digest still joins some fields with NUL (no practical
   collision is known, and part 2 of #2227 replaces it). The fingerprint is compared only within one run;
   none is stored. What the source fingerprint binds and what it releases
   (#2211) is the whole claim this layer makes:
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
     dir, so an ordinary `git worktree add` passes; a surviving entry without one
     is bound), its `config.worktree` with its includes followed, and its
     `rebase-merge/`, `rebase-apply/` and `sequencer/` (todo lists hold commands
     git executes on `--continue`); the same for the main checkout. This
     checkout's root refs (`ORIG_HEAD`, `MERGE_HEAD`, `MERGE_AUTOSTASH` and the
     like) are bound by stored value and exact name: raw files under the files
     backend, `for-each-ref --include-root-refs` under reftable (git 2.46+, else
     the run refuses).
     The main checkout's `config.worktree` includes are followed in every review,
     and a configured `core.hooksPath` inside the common dir is walked even under
     released metadata. While the shared config holds any `includeIf`, no
     `branch.<other>.remote` entry is released. Exemptions for temp and lock names cover
     plain files only, never a directory of that name. When the main checkout is the reviewed root, its own
     `FETCH_HEAD`, its per-worktree refs (`refs/bisect/`, `refs/worktree/`,
     `refs/rewritten/`, walked with their lock files) and its per-worktree lock
     files. In both layouts this checkout's per-worktree refs are also bound by
     value, whatever the ref backend.
   - **Released**, because sibling worktrees change them during ordinary work
     and the review never reads them after launch (`RELEASED_GIT_PATHS` in
     `lib/claude_run.py`, pinned by a test, and the executable exclusions are
     derived from it): `refs`, `packed-refs`, `logs`, `objects`, `reftable`,
     `info/refs` (and its `info/refs_*` temp file), `FETCH_HEAD` (in a linked review), `worktrees`, `gc.log`,
     `gc.pid`, `packed-refs.new`, `*.lock` at the common-dir top level (only shared-file locks in
     the main checkout's review), `branch.<other>.*` config entries (only
     `remote`, `merge`, `rebase` and `description`, and `remote` only while every value it has names a configured remote,
     so a redirect to a URL, a path or `.`, or one exposed by removing an
     override, stays bound), and `<main checkout state>` (its
     all-caps pseudo-ref files, `index` and `sharedindex.*`, `info/sparse-checkout`) when the
     reviewed root is a linked worktree. A sibling's `gc` packs even this
     worktree's own loose branch ref and expires its reflog, which is why the
     branch is bound by value and reflogs are released everywhere.
   - **What this no longer detects:** an escaped child writing an unrelated ref
     (any ref outside `refs/replace/`) or a reflog, or deleting objects. In a
     shared common dir those writes cannot be told apart from a neighbour's
     commit, fetch or `gc` prune, so binding them refused every review in a busy
     repository. It is acceptable because such refs and reflogs are not
     executable and do not change how git reads objects, and this run's snapshot
     and reviewed patch are materialized from pinned SHAs before Claude
     launches, so no ref or object removal can change what this run reviewed.
     Nor does it detect a moved shared ref pointing at content an escaped child
     wrote: sibling workers would then merge or push that content, so the
     integrity of other workers' inputs is a residual risk this layer does not
     cover. The integrity of the source repository's object store is not part of this
     claim, and binding `refs/replace/*` does not close object substitution: a
     planted pack that shadows an existing object, or a rewritten commit-graph
     that changes parent lists, is not detected, because a sibling's `gc`
     rewrites both in ordinary work.
   - **What still refuses in ordinary work (known limits):** these bind on
     purpose, because the released set is an allowlist of state proven
     sibling-only, and widening it is a follow-up decision:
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
     - a deepening or unshallowing fetch in a shallow clone.

     Each one fails closed.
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
