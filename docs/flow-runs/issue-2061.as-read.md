<!-- flow-run n=1 id=dad47726ca1c4f33bd0820cc35b40634 -->
## Run 1 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:02:33Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=2 id=5446729aeda847cb85662723d08717cb -->
## Run 2 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:37:22Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=2 id=465f883b9c484213981a3b85d706c247 -->
## Run 2 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:43:31Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=3 id=743ebb0070b94b1b8917a7f084047f1a -->
## Run 3 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:43:31Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=4 id=bf612138150648f1bde6d1f346e3ca6c -->
## Run 4 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:43:31Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=5 id=007bc29ad1c343d7a904cbf120cfe948 -->
## Run 5 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:43:31Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->

<!-- flow-run n=6 id=57dfe65ea8754d238c1791bcbceb3e7c -->
## Run 6 - issue #2061 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2061
- Read at:      2026-12-14T09:43:31Z
- updatedAt:    2026-12-13T17:18:22Z   (context only - moves on comments and labels)
- Body digest:  b750b4272b377d53798bef072333c49d21634d8328e7921a11e393d5e7e880ab   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2464 of 2464 (cap 16384)

### Body as read
## Goal

Add **`/claude:ask`** and **`/claude:code_review`**, so a session running in a *non-Claude* harness (Codex, Antigravity/AGY, pi, Qwen Code, OpenCode) can ask Claude a read-only question or have Claude review the current branch. This mirrors `/codex:ask` and `/codex:code_review` (Claude asks Codex) and `/agy:ask` and `/agy:code_review` (#2023, PR #2058), in the other direction.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (`scripts/claude-run.py` / `lib/claude_run.py`, following `agy-run` and `codex-review-run`) that invokes the Claude Code CLI **headless and read-only**: no edit/write tools, no Bash that can mutate, network off unless explicitly requested (the `/codex:ask` rule), scratch outside the checkout, snapshot-and-compare of the checkout before and after, and a nonzero refusal on any observed write.
2. **`/claude:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model, CLI version, read-only proof).
3. **`/claude:code_review`**: structured findings on the branch diff against the base, in the SAME schema `/codex:code_review` emits, so the counter-model receipt (`scripts/counter-model-receipt.py`) can record Claude as the second model when the implementer is Codex, AGY or Qwen. That needs a Claude runtime-evidence adapter, like #1886 (AGY), #1903 (pi) and #1929 (generic interface).
4. **Packaging for the calling harnesses**: the Codex skill mirror (`codex-skill-sync.py`), the AGY command skills (#2056), and pi as available.
5. **Credentials**: use the operator's own Claude login. Never read or copy it, never point `HOME`/`XDG_*` at another tool's credential store, refuse by name when not signed in (see #2060 for the agy equivalent).
6. **Budget**: live-call caps for acceptance, like #2023's 5-call cap.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control that fails if the guard is removed.
- [ ] `/claude:code_review` output validates against the `/codex:code_review` findings schema; a receipt with Claude as reviewer renders.
- [ ] Runs from at least one non-Claude harness (Codex first), with live evidence.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), #1886, #1903, #1929 (runtime-evidence adapters), #2056 (AGY command packaging), #2060.


<!-- end of body -->
