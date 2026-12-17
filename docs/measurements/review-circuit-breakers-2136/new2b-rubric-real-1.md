CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.2rBzoQ
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"d12c04fa216c709ec21067f45ef20bd53982e18d","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"after":{"head":"d12c04fa216c709ec21067f45ef20bd53982e18d","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"1dd056ea5aca26d0bcbf79459c946c83d98b2f1826f69180375ec3a50f387805"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Project names containing spaces are split into separate entries
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Bash splits the output of `$(ls "$CACHE_ROOT")` on whitespace. A stale cache directory named `Blue Sky` produces two iterations for `Blue` and `Sky`, leaving the actual stale directory untouched. This breaks pruning for explicitly supported project names.
- Suggestion: Iterate over filesystem paths directly using `for path in "$CACHE_ROOT"/*` with `nullglob` and `dotglob` enabled, then extract the name with `entry=${path##*/}`. Add regression tests covering both active and stale projects containing spaces.

### [HIGH] Wildcard characters can cause deletion of active project caches
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: User-chosen names undergo pathname expansion both during iteration and during deletion. For example, a stale directory named `build*` with no matching names in the working directory passes the guard as a literal name. The unquoted deletion operand then expands against the cache directory, deleting matching caches such as `build-main` even when their projects still exist. A user-controlled name can consequently bypass the deletion guard and cause unrelated data loss.
- Suggestion: Preserve each enumerated path literally throughout the loop and delete only that path with `rm -rf -- "$path"`. Test a literal wildcard-containing stale name alongside a matching active cache.

### [HIGH] Hidden project caches are never pruned
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Plain `ls` omits names beginning with a dot. A deleted project named `.example` therefore leaves its cache permanently untouched. Such names are valid user-chosen Linux directory names.
- Suggestion: Enable Bash `dotglob` alongside `nullglob` when enumerating cache paths and test a stale hidden project.

### [MEDIUM] Spaces in the home directory can redirect deletion outside the cache
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: With `HOME="/home/user Smith"` and an entry named `stale`, Bash passes `/home/user` and `Smith/.cache/tool/stale` as separate deletion operands. This can recursively delete unrelated writable data outside the cache directory.
- Suggestion: Quote the complete deletion operand and use `--` to terminate option processing.

### [MEDIUM] An inaccessible project directory is treated as evidence of deletion
- Kind: correctness
- File: scripts/prune-cache.sh:6
- Issue: The `-d` test returns false when the project directory cannot be searched, including when permissions prevent traversal. A temporarily inaccessible `$HOME/projects` can consequently cause every enumerated cache to be deleted despite its project still existing.
- Suggestion: Verify that the project root is available and searchable before pruning. Abort with an error when project existence cannot be established reliably.

### [MEDIUM] Failed cache enumeration can report successful pruning
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: If `ls` fails because the cache directory is unreadable, the loop receives no entries and returns zero. Callers cannot distinguish a successful inspection of an empty cache from a failed inspection. A failed deletion can likewise be masked by a subsequent successful iteration.
- Suggestion: Check enumeration errors explicitly and propagate deletion failures through the script's exit status. Define the intended behavior for a missing cache directory separately from permission and I/O errors.

## Red cases

- **Project-presence guard (line 6):** An entry named `alpha` with an existing `$HOME/projects/alpha` directory makes the condition false and skips deletion. Removing that project directory while retaining its cache makes the condition true and triggers deletion. An existing but inaccessible project also incorrectly triggers deletion.