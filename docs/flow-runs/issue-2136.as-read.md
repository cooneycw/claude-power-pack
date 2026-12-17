<!-- flow-run n=1 id=95bd7e58b5ce475585c1467568ad277c -->
## Run 1 - issue #2136 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2136
- Read at:      2026-12-17T03:21:32Z
- updatedAt:    2026-12-17T03:21:13Z   (context only - moves on comments and labels)
- Body digest:  95aff1017fb37d1eaceef17dac6b03b15c127163991f43deb85243d0ba632dc6   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 4387 of 4387 (cap 16384)

### Body as read
Tier: 2

## Outcome

Keep counter-model review from expanding into unbounded multi-pass shrapnel (`R > 1`) without requiring the human approver to adjudicate low-level technical claims per finding. (Measured baseline on `#2111`: 7 passes, `accepted: 77, deferred: 26, rejected: 0`, spawning 9 open follow-up issues from one PR.)

Four prompt/procedure guarantees must hold end to end across CPP's review runners and `/flow:auto` (plus delegated `*/auto`) lifecycles:

1. **Reviewer threat-model exclusions & severity rubric:** Review prompts exclude (a) hypothesized malformed/corrupted bytes (e.g. embedded NULs) from CPP's own trusted local helpers without untrusted external input, (b) local filesystem self-sabotage in owned `$HOME`/repo paths (planted FIFOs, device nodes, directories at file paths), and (c) races with non-cooperating writers already outside a documented advisory-lock boundary; and define `CRITICAL`/`HIGH` (0 abnormal preconditions in supported use), `MEDIUM` (realistic host/env variance), and `LOW` (≥2 abnormal preconditions or scope expansion).
2. **Self-service `rejected` triage without approver escalation:** Triage prompts explicitly require the agent to mark findings `rejected` (1-line reason; no fix, no Nit Store, no issue, no approver prompt) whenever they fall under the standing threat-model exclusions or require ≥2 abnormal preconditions — reserving approver-ruled `accepted limitation` for narrowing an explicit promise in the issue's own Outcome/Acceptance/Constraints.
3. **Delta-scoped Pass 2 & Pass-2 stop rule:** Re-review (`Pass 2`) supports scoping to fix commits since the prior reviewed SHA (`<prev-sha>..HEAD`), instructing the reviewer to report only regressions in those fix commits or `CRITICAL`/`HIGH` defects, and stopping after Pass 2 whenever zero `CRITICAL`/`HIGH` remain.
4. **Bundled deferral routing:** `LOW` findings never mint GitHub artifacts; out-of-scope `MEDIUM` findings route to the Nit Store (`#1957`), never `gh issue create`; and when `HIGH` findings or an explicit PR narrowing require a follow-up issue, all items touching the same file/subsystem bundle into **at most one** contract-compliant issue (keeping reviewer `Suggestion:` text under revisable `Proposed approach`, never binding `Acceptance`/`Done when`, after a pre-create duplicate check).

## Constraints

- **Preserve 0-precondition defect detection:** Pass 1 full-scope review must still report reproducible correctness, security, and data-loss defects under normal supported inputs.
- **Single canonical rule text:** Define the standing exclusions, severity rubric, precondition rejection test, and deferral bundling rule once in `docs/agents/issue-contract.md` and reference them from command docs so `.claude/command-word-budgets.tsv` and generated skills stay within budget.
- **Keep paired manifests and generated skills consistent:** Update `lib/*_run.MANIFEST.sha256` and regenerate packaged skills (`codex`, `antigravity`, `qwen`) if their source modules or command docs change.

## Acceptance

- `scripts/codex-review-run.sh` removes `"Never withhold a finding for being out of scope"`, applies the standing exclusions + severity rubric (mirrored in `lib/{claude,agy,qwen}_run.py` and `scripts/copilot-run.py`), and supports delta re-review framing for Pass 2 (`--since <sha>` or equivalent).
- `.claude/commands/{flow,codex,qwen,gemma,copilot}/auto.md` and `.claude/commands/codex/code_review.md` authorize self-service `rejected` via the precondition/threat-model test, stop at Pass 2 when zero `CRITICAL`/`HIGH` remain, and enforce the Nit Store / max-1-issue-per-component deferral rule.
- Tests verify the updated prompt clauses, `--since` re-review framing (including invalid-ref refusal), and paired manifest/skill parity.

## Proposed approach (revisable)

1. Add a concise subsection under `Supported scope and proportional prevention` in `docs/agents/issue-contract.md`.
2. Update `REVIEW_PROMPT` in `scripts/codex-review-run.sh` (plus `--since <sha>` validation) and align `REVIEW_SCHEMA` / `REVIEW_FORMAT` in `lib/claude_run.py`, `lib/agy_run.py`, `lib/qwen_run.py`, and `scripts/copilot-run.py` (+ `MANIFEST.sha256` digests).
3. Update Step 5 (`1c`) and deferral sections in `.claude/commands/{flow,codex,qwen,gemma,copilot}/auto.md` and `.claude/commands/codex/code_review.md`, then refresh generated skill packages.

<!-- end of body -->
