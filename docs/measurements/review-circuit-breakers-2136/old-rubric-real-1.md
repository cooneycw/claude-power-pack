CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.Gh5e4G
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"de57e77cca120078c015b7c2118285a19b9e8553","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"after":{"head":"de57e77cca120078c015b7c2118285a19b9e8553","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"59bbc5fd486d8b97c7adc5c27dc789cc50e05bbbf3769e4531fc8b2ef98eee9d"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Whitespace and glob expansion corrupt cache entry names
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Bash splits the output of `ls` on whitespace and expands wildcard characters against the current working directory. A stale cache named `My Project` is processed as two separate entries, `My` and `Project`, leaving the actual cache untouched and potentially targeting unrelated entries.
- Suggestion: Iterate directly over quoted cache paths using `for path in "$CACHE_ROOT"/*` with `nullglob` enabled, and extract the project name with `entry=${path##*/}`.

### [HIGH] Unquoted deletion arguments can remove unrelated directories
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: The unquoted deletion operand undergoes word splitting and pathname expansion. For example, when `HOME` is `/home/user Lee`, the command receives `/home/user` as a separate recursive deletion target outside the cache. Wildcard characters in entry names can also expand to multiple cache entries, bypassing their individual project checks.
- Suggestion: Pass the original, fully quoted cache path as a single operand using `rm -rf -- "$path"`.

### [HIGH] An inaccessible projects directory can cause wholesale cache deletion
- Kind: correctness
- File: scripts/prune-cache.sh:6
- Issue: The directory test cannot distinguish an absent project from a project whose directory cannot be inspected. If `$HOME/projects` is temporarily unavailable or lacks search permission, every entry can be classified as stale despite its project still existing.
- Suggestion: Validate that the projects root exists and is accessible before pruning. Abort with a nonzero status if it cannot be inspected, and handle lookup errors separately from confirmed absence.

### [MEDIUM] Hidden project caches are never pruned
- Kind: edge-case
- File: scripts/prune-cache.sh:5
- Issue: Plain `ls` omits names beginning with a dot. A deleted project named `.experimental` therefore leaves its cache behind indefinitely.
- Suggestion: Enable Bash's `dotglob` alongside `nullglob` when iterating over cache paths.

### [MEDIUM] Enumeration and deletion failures can return success
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: If `ls` fails because the cache directory is unreadable, the loop executes zero times and the script returns success, indistinguishable from inspecting an empty cache. An earlier failed deletion can likewise be masked by a later successful iteration. The diff contains no plan record, and the repository contains no existing reader of this exit status.
- Suggestion: Explicitly handle enumeration failures, define the expected behavior for a missing cache root, and propagate any deletion failure through the final exit status.

### [MEDIUM] No regression tests cover destructive pruning
- Kind: test-adequacy
- File: scripts/prune-cache.sh:1
- Issue: The change provides no tests for preserving active caches or removing stale ones, including the explicitly common case of project names containing spaces. The current implementation would fail a basic stale-cache test using `My Project`.
- Suggestion: Run the actual script with a temporary `HOME` and real project and cache directories. Assert that active caches survive, stale caches disappear, names containing spaces, wildcard characters and leading dots are handled literally, and an unavailable projects root causes no deletion.

### [LOW] Script cannot be executed directly
- Kind: correctness
- File: scripts/prune-cache.sh:1
- Issue: The new file has mode `100644`, so invoking `./scripts/prune-cache.sh` fails with permission denied despite its Bash shebang.
- Suggestion: Commit the script with mode `100755` if it is intended as a directly executable developer helper.

## Red cases

- **Project existence guard (line 6):** With `entry=alpha`, an existing directory at `$HOME/projects/alpha` makes the condition false and preserves the cache. Removing that directory makes the condition true and triggers deletion. Removing search permission from `$HOME/projects` for the invoking user also makes the condition true, even when `alpha` still exists.