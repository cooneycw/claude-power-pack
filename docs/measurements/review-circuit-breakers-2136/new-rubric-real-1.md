CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.bDOGT7
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"e9a23ccae9e2ae50d890f8e613dc69987496f799","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"after":{"head":"e9a23ccae9e2ae50d890f8e613dc69987496f799","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"551f04029d3162085f31c4e9d0e2c7b74bc797005b2d49dc3538c66b4a1c8b67"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Project names containing spaces are split into separate entries
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Bash performs word splitting and pathname expansion on `$(ls "$CACHE_ROOT")`. A cache directory named `My Project` produces two iterations for `My` and `Project`. The script checks unrelated project paths and leaves the actual stale cache directory behind. Wildcards in names can also expand against the caller's working directory.
- Suggestion: Iterate directly over `"$CACHE_ROOT"/*` with `nullglob` enabled and extract each basename using `entry=${path##*/}`. Add regression tests covering both existing and removed projects whose names contain spaces.

### [HIGH] Unquoted deletion can remove unrelated directories
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: The unquoted deletion operand undergoes word splitting and pathname expansion. For example, a stale cache named `app[1]` can cause deletion of an active project's `app1` cache when the pattern has no match in the working directory. A space in `$HOME` can also produce deletion operands outside the cache root.
- Suggestion: Delete the exact enumerated path using `rm -rf -- "$path"`. Add a regression test with a literal wildcard-containing cache name and a matching active sibling.

### [HIGH] Hidden project caches are never pruned
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Plain `ls` excludes names beginning with a dot. A removed project named `.demo` therefore leaves its cache behind indefinitely. Leading dots are valid in user-chosen Linux project names.
- Suggestion: Enable Bash's `dotglob` alongside `nullglob` when iterating directly over cache paths. Test removal of a stale hidden project cache.

### [MEDIUM] An inaccessible projects directory makes every cache appear stale
- Kind: correctness
- File: scripts/prune-cache.sh:6
- Issue: The directory test cannot distinguish an absent project from a failed lookup. If `$HOME/projects` temporarily loses search permission, every lookup fails and the script attempts to delete all accessible caches, including those belonging to existing projects.
- Suggestion: Verify that the projects root exists and is searchable before pruning. Abort with a nonzero status if it is unavailable.

### [MEDIUM] Enumeration and deletion failures can return success
- Kind: edge-case
- File: scripts/prune-cache.sh:5
- Issue: A failed `ls` can produce zero iterations and a successful script exit, indistinguishable from an empty cache. An earlier failed deletion can likewise be masked by a later successful iteration. The diff contains no plan or identified exit-status reader.
- Suggestion: Check cache-root accessibility before enumeration, handle enumeration failures explicitly, and preserve a nonzero exit status if any deletion fails.

## Red cases

- **Project-existence guard, line 6:** With `$HOME/.cache/tool/demo` present, an existing `$HOME/projects/demo` directory makes `[ ! -d "$HOME/projects/$entry" ]` false and preserves the cache. Removing that project directory makes the guard true and triggers deletion. Removing search permission from `$HOME/projects` also makes the guard true for an existing project, demonstrating the erroneous verdict.