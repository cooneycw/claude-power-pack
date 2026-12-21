<!-- flow-run n=1 id=42cd20396f0f423eb0040f0279cdfb7f -->
## Run 1 - issue #1890 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1890
- Read at:      2026-12-14T03:21:52Z
- updatedAt:    2026-12-13T17:18:15Z   (context only - moves on comments and labels)
- Body digest:  3c6a399621b59a415de49516c20968111bc18f32008b90c4944d06a47867130e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2423 of 2423 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings (2026-11-22): Option B managed copies, no symlinks; topic skills first. Initial Claude/Codex/AGY coverage is explicitly partial. pi, Qwen and Gemma/OpenCode are named follow-ups for the final all-harness contract. Documented ADR/plan lands before scaffold activation.

Outcome: explicitly selected AGY global rules track the shared source plus
allowed local additions at the measured path without overwriting user edits.

Acceptance:
- Mirror ~/.claude/CLAUDE.md and optional host-local additions through the
  measured standalone global-file contract for Option B, with explicit
  check/write/adopt behavior and HOST-SURFACE declarations. Do not overwrite
  user GEMINI.md/AGENTS.md without explicit adoption; plugin rules are not the
  selected initial packaging.
- Preserve hand-edited/unmanaged files until explicit adoption. Enforce rule
  file size below the documented 24,000-byte ceiling at both build and install;
  warning-only is insufficient because 26,000-byte rules silently truncated.
  Commit an oversize negative case and a fully loaded within-limit case.
  The aggregate 20,000-token budget remains unmeasured: preserve source
  semantics and report unsupported size explicitly, never silently truncate.
- Match codex-global-agents.py verdict vocabulary, including not-applicable
  exit 5 and unknown exit 4; integrate the real helper outcome in the updater.
- Demonstrate actual rule behavior in fresh AGY sessions across unrelated
  repositories, with the removed-rule comparison from the probe plan.

Dependencies: 1.1; integration with 1.3 when its interface is available.
Controls: controls/antigravity-global-rules covers current, stale, hand-edited,
unmanaged, absent, not-applicable, unreadable and cap-boundary inputs. Known-bad
stale rules must fail the check; an unreadable file cannot be reported current.
Readers/lanes: updater/status consume real helper output; AGY reads emitted
rules. Existing Claude/Codex rules are preserved; host presence/absence,
selected/unselected capability and local additions each need planned coverage.

Dependency links: #1887.


<!-- end of body -->
