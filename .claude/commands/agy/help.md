---
description: Antigravity (agy) command family overview
---

# Antigravity Commands

Drive an Antigravity CLI (`agy`) version in the measured version set in
`lib/agy_run.py` (see `agy-run.py status`) across the full symmetric
model-class command set (`#2063`, `#2064`): read-only second opinions, one-shot
execution, full issue lifecycle, and readiness checks.

## Available Commands

| Command | Description |
|---------|-------------|
| `/agy:ask <QUESTION>` | Read-only second opinion via `agy-run.py ask` (5-layer isolation, unattested provenance) |
| `/agy:code_review [BASE]` | Read-only branch diff review via `agy-run.py code-review` (`## Findings`, advisory only) |
| `/agy:exec <PROMPT>` | One-shot execution in the current directory via `agy-run.py exec` (greenfield non-git supported, redacted JSONL stream) |
| `/agy:auto <ISSUE>` | Full issue lifecycle driven by AGY (worktree, plan record, non-skippable Step 3 approval stop, `#1886` receipt, quality gates, PR) |
| `/agy:status` | Check `agy` install, measured version set in `lib/agy_run.py` (see `agy-run.py status`), login state (refused by name), and `#1886` `AgyAdapter` readiness |
| `/agy:help` | This help overview |

## Choosing a Command

- **Read-only question or advisory review:** `/agy:ask` or `/agy:code_review`
  (private `0444`/`0500` snapshot of committed files, deny rules, `--sandbox`,
  before/after observation, and stream tool allowlist).
- **One-shot task or greenfield directory:** `/agy:exec <PROMPT>` (no repo or
  issue required; runs directly in `cwd` with `--mode auto` and no automatic
  commit).
- **Filed issue in an existing repository:** `/agy:auto <ISSUE>` (full
  `/flow:auto` lifecycle with non-skippable Step 3 approval gate).

## Capability Contract

Run `~/.claude/scripts/flow-driver-capability.sh show agy` to inspect the
measured `agy 1.5.30` capability declaration (`#2057`): `scope=general`,
`web=yes`, `container=yes`, `meta=yes`, `cannot=-`.

## Provenance and Receipts

- **Headless `agy -p` streams** (`ask`, `code_review`, `exec`) carry no
  served-model identity (`provenance: unattested`, `model: null`); `agy-run.py`
  refuses `--receipt` by name.
- **Native AGY sessions** record served models in `<brain>/<conversation-id>/.system_generated/logs/transcript_full.jsonl`
  and are supported by `#1886`'s `AgyAdapter` in `counter-model-receipt.py`
  (`--implementer-agy-conversation-id` / `--reviewer-agy-conversation-id`).

## Prerequisites and Setup

1. Install an Antigravity CLI (`agy`) version in the measured version set in `lib/agy_run.py` (see `agy-run.py status`) on `PATH`.
2. Sign in interactively with `agy` (CPP never reads or copies credentials).
3. Install helper scripts via `/flow:repair` (`~/.claude/scripts/agy-run.py`).
4. Verify readiness with `/agy:status`.

See `docs/scripts/agy-run.md` for runner guarantees, environment allowlist, and
live measurement references.
