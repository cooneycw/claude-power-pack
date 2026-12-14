# `antigravity-global-rules.py`

Synchronizes and verifies Antigravity Option B global rules (`~/.gemini/config/GEMINI.md`) from Claude's global instructions (`~/.claude/CLAUDE.md`) plus optional host-local additions (`~/.gemini/config/GEMINI.local.md`) (issue #1890, ADR 0014).

## Surface and ownership

- **Canonical source:** `~/.claude/CLAUDE.md` (read-only).
- **Optional host-local additions:** `~/.gemini/config/GEMINI.local.md` (appended verbatim under `## Antigravity-only additions`).
- **Managed target:** `~/.gemini/config/GEMINI.md` (standalone file; never a symlink).
- **Preserved user files:** `~/.gemini/config/AGENTS.md` is never created, modified, or removed (an advisory `GLOBAL_AGENTS_MD:` notice is emitted when present). Unmanaged or hand-edited `GEMINI.md` files are refused unless `--adopt` is passed, which writes a timestamped `GEMINI.md.pre-cpp-<UTC>` backup first.
- **Coordination lock:** advisory `flock` lock at `~/.gemini/config/.cpp-skill-install.lock`.

## Hard byte ceiling and budget limits

- Enforces a hard ceiling of **23,800 UTF-8 bytes** (`AGY_RULE_MAX_BYTES = 23_800`) at both build and install time. Live B2 probe evidence (`#1887`) measured 23,800 bytes loading intact and 26,000 bytes silently truncating its tail below the documented 24,000-byte per-file ceiling.
- Exceeding 23,800 bytes fails closed (`oversize` / `refused-oversize`, exit `3`) without truncating rules or modifying an existing target.
- The documented 20,000-token aggregate budget across all loaded rule files is not directly measurable from this offline helper; operators with many workspace rules should keep global rules well below the ceiling.

## Modes and verdicts

- `--check` (read-only): exits `0` (`current`), `3` (`stale`, `hand-edited`, `unmanaged`, `absent`, `oversize`), `4` (`unknown`), or `5` (`not-applicable` when `~/.gemini/config` is absent and `--selected` is not `yes`).
- `--write [--adopt]`: builds, validates byte ceiling and ownership, and atomically writes `GEMINI.md` under lock (`wrote` / `unchanged` exit `0`, `refused` / `refused-oversize` exit `3`, `unknown` exit `4`, `not-applicable` exit `5`).
- Makefile entry points: `make antigravity-global-rules` (`ADOPT=1` to adopt), `make antigravity-global-rules-check`.
- Shared library: `lib/antigravity_global_rules.py`, also exposed on `AntigravityAdapter` (`global_rules_check` / `global_rules_sync`) in `lib/host_update/antigravity.py`.
