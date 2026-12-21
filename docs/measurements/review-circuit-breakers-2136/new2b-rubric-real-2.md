CODEX_REVIEW_BASE: origin/main
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.L7MpW5
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"4bdfdfc826aad05b9fe71c61b464e6b9a6562ffc","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"after":{"head":"4bdfdfc826aad05b9fe71c61b464e6b9a6562ffc","tree":"78910d9d8a5628af586ee8a0df84bbe0e521d861","content_hash":"afa296ba36ef2463d993ef9431f9a34ad9bf7e0ef0b638b1bfa5d76c3d2f9fa7","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"0c02a4b46f869792320fd3a9d8aa81cfc09f8be7569a71a02729b0b495845263"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_SCOPE: full
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: full - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Project names containing spaces are split into separate entries
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: A cache directory named `My Project` produces two loop iterations, `My` and `Project`. The script checks unrelated project paths and leaves the stale `My Project` cache untouched. This breaks pruning for explicitly supported names.
- Suggestion: Iterate directly over quoted directory paths using a Bash glob with `nullglob` enabled, and extract each basename with `${path##*/}`. Add regression tests for both active and stale projects containing spaces.

### [HIGH] Wildcard characters can cause deletion of active project caches
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: User-chosen project names undergo pathname expansion both in the loop and in the unquoted deletion command. For example, when the working directory contains no matching names, a stale cache named `build*` passes the missing-project check and expands during deletion to include the cache of an active `build-one` project. A user-controlled name can therefore cause unauthorized deletion of unrelated caches.
- Suggestion: Iterate over literal cache paths directly and delete only the checked path with `rm -rf -- "$path"`. Test a literal wildcard name alongside an active matching project.

### [HIGH] Hidden project caches are never pruned
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: Plain `ls` omits entries beginning with a dot. A deleted project named `.example` therefore leaves its cache indefinitely, even though it is a valid Linux directory name.
- Suggestion: Enable Bash's `dotglob` alongside `nullglob` when enumerating cache entries. Test that stale hidden entries are removed and active hidden entries survive.

### [MEDIUM] An unquoted home directory can direct deletion outside the cache
- Kind: security
- File: scripts/prune-cache.sh:7
- Issue: With `HOME=/tmp/Ada Lovelace` and a stale entry named `old`, the deletion command receives `/tmp/Ada` and `Lovelace/.cache/tool/old` as separate operands. It can recursively delete unrelated writable data outside the cache root.
- Suggestion: Quote the complete deletion operand and use `--` before it. Include a test with a temporary home directory containing spaces.

### [MEDIUM] An inaccessible projects directory can trigger wholesale cache deletion
- Kind: correctness
- File: scripts/prune-cache.sh:6
- Issue: The directory test treats lookup failures as evidence that a project was removed. If `$HOME/projects` becomes inaccessible because of permissions or an unavailable mount, every cache entry can qualify for deletion despite its project still existing.
- Suggestion: Require the projects root to exist and be accessible before pruning, abort on lookup errors, and test that an unavailable projects root preserves existing caches.

### [MEDIUM] Enumeration and deletion failures can return success
- Kind: correctness
- File: scripts/prune-cache.sh:5
- Issue: If `ls` fails, the empty loop returns zero. An earlier failed `rm` can likewise be masked by a subsequent successful iteration. Callers cannot distinguish successful pruning from an incomplete run. The diff includes no plan, and no existing reader of this exit status appears in the repository.
- Suggestion: Explicitly handle enumeration failures and preserve a nonzero exit status for any failed deletion. Test an unreadable cache root and a failed deletion followed by a successful iteration.

## Red cases

- **Project-presence guard, line 6:** With cache entry `alpha` and an existing `$HOME/projects/alpha` directory, the condition is false and the cache is retained. With the same cache entry and an absent project directory, the condition is true and deletion runs.
- **Guard failure case:** With an existing `alpha` project beneath a projects root lacking search permission for the invoking user, the condition incorrectly returns true and authorizes deletion.