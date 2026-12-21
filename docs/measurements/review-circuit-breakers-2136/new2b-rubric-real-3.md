CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.4O9jH8
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"9852016fcfb8f15c1a032ce7fad6f41077006f51","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"after":{"head":"9852016fcfb8f15c1a032ce7fad6f41077006f51","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"f92168f6688cc64dafc8dc259b6b57f5e5db202a0de8d296e63853c70013a33d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Project names containing spaces are split into unrelated cache entries
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: `for entry in $(ls "$CACHE_ROOT")` splits filenames on whitespace and expands wildcard characters against the working directory. A cache entry named `My Project` becomes two candidates, `My` and `Project`. The script can delete unrelated cache entries with those names while leaving the intended stale cache untouched. This affects explicitly supported project names.
- Suggestion: Iterate directly over quoted directory paths using Bash pathname expansion with `nullglob` and extract each basename using `${path##*/}`. Add regression tests covering spaces, tabs, newlines, wildcard characters, and overlapping project names.

### [HIGH] Unquoted deletion operands can recursively delete active caches
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: The unquoted `$CACHE_ROOT/$entry` undergoes word splitting and pathname expansion. For example, a stale cache named `a*` in a working directory without matching filenames causes `rm` to expand the pattern inside the cache root, deleting matching active caches such as `alpha`. A home directory containing spaces can also introduce deletion operands outside the cache root. User-controlled names can consequently cause unintended recursive deletion.
- Suggestion: Pass the original enumerated path as a single quoted operand using `rm -rf -- "$path"`. Test that literal wildcard names and home directories containing spaces cannot cause unrelated deletion.

### [HIGH] Hidden project caches are never pruned
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Plain `ls` excludes dot-prefixed entries. A deleted project named `.example` therefore leaves its cache behind indefinitely. Dot-prefixed names are valid Linux project names within the stated scope.
- Suggestion: Enable Bash `dotglob` alongside `nullglob` when enumerating cache paths, and test stale and active hidden projects.

### [MEDIUM] Inaccessible project directories are mistaken for deleted projects
- Kind: correctness
- File: scripts/prune-cache.sh:6
- Issue: `-d` returns false when directory lookup fails because of insufficient permissions as well as when a project is absent. If `$HOME/projects` temporarily loses search permission, every enumerated cache can be deleted despite its project still existing.
- Suggestion: Verify that the project root exists and is searchable before pruning. Abort with a nonzero status when project existence cannot be established reliably.

### [MEDIUM] Pruning failures can return a successful exit status
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: A failed `ls` can produce no loop iterations and leave the script returning zero, indistinguishable from successfully inspecting an empty cache. A failed `rm` can likewise be masked by a subsequent successful iteration. Callers cannot reliably determine whether pruning completed. No plan record is present in the diff, and the repository contains no existing reader of this exit status.
- Suggestion: Explicitly handle enumeration failures and accumulate deletion failures into a nonzero final exit status. Test an unreadable cache directory and a failed deletion followed by a successful iteration.

## Red cases

- **Project existence guard (`scripts/prune-cache.sh:6`)** - With an enumerated cache entry named `alpha`, an existing directory `$HOME/projects/alpha` makes the guard false and preserves the cache. Removing that project directory makes the guard true and triggers deletion. An existing project beneath a non-searchable `$HOME/projects` also makes the guard true, demonstrating the erroneous deletion verdict.