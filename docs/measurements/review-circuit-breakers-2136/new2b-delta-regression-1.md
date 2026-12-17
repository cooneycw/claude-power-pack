CODEX_REVIEW_BASE: fd97135cb5b766b3952248b3ecc0ea7bec0b03d4
CODEX_REVIEW_STREAM: /tmp/codex-review-stream.xUBw4b
CODEX_REVIEW_TREE_STATE: {"version":1,"before":{"head":"bb347059e4926bd133e3db7b2b2b30cbc2ac41b1","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"after":{"head":"bb347059e4926bd133e3db7b2b2b30cbc2ac41b1","tree":"eafe9320dc515dff63f0754ea63f3b5d3276b1f3","content_hash":"6451dc80b8ad523b6962ccf376984db3468ed0c6fa0a57898b72706a17aaf411","paths":2,"clean":true},"measurements":{"scope":"full","network":"blocked","network_source":"sandbox-probe-proxy","exec_log_sha256":"a15933ad28ebf1875305ec7f7bd3743654c2a3492f27cc37dc1dfc82ae7ead2c"}}
CODEX_REVIEW_MODEL: codex/gpt-6.3-astra
CODEX_REVIEW_DELTA: fd97135cb5b766b3952248b3ecc0ea7bec0b03d4
CODEX_REVIEW_SCOPE: unverified
CODEX_REVIEW_NETWORK: blocked
CODEX_REVIEW_LOCAL_CREDENTIALS: absent
===== Codex (codex/gpt-6.3-astra) code review - scope: unverified (delta since fd97135cb5b766b3952248b3ecc0ea7bec0b03d4) - network: blocked - local credentials: none in this repository's config =====
## Findings

### [HIGH] Untrusted issue titles can escape the notes directory
- Kind: security
- File: tool/names.py:7
- Issue: The expanded allowlist preserves both `/` and `.`, allowing an untrusted GitHub issue title to control the path returned by `note_path`. For example, `../README` produces `/repo/notes/../README.md`, and `/tmp/report` produces `/tmp/report.md`. A caller writing notes can consequently overwrite Markdown files outside the intended directory with the developer's permissions.
- Suggestion: Restore the previous allowlist so titles remain single filename components. Add regression tests for relative traversal and absolute paths.

### [HIGH] Ordinary issue titles change note locations and can break writes
- Kind: correctness
- File: tool/names.py:7
- Issue: A title such as `CI/CD` now produces `notes/CI/CD.md` instead of `notes/CI_CD.md`, causing writes to fail when the intermediate directory is absent. Even `v1.2` changes from `notes/v1_2.md` to `notes/v1.2.md`, making existing notes inaccessible through the previous title-to-path mapping. `note_path` is the affected reader of `safe_name`. No plan record accompanies the diff.
- Suggestion: Preserve the existing filename mapping and add compatibility tests covering slashes and periods in ordinary titles.

## Red cases

- **`safe_name` character allowlist:** `/` and `.` are now accepted unchanged, where the previous implementation replaced each with `_`. The input `?` still exercises the rejection branch and becomes `_`.