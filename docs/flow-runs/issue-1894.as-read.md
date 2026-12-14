<!-- flow-run n=1 id=5bb1af5bffc64c1f9fc514689b355646 -->
## Run 1 - issue #1894 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1894
- Read at:      2026-12-14T17:34:34Z
- updatedAt:    2026-12-13T17:18:19Z   (context only - moves on comments and labels)
- Body digest:  49c3ab753c0387eed43e5f3225f00e21996c4e6a7635f081957872dc69c3ef2c   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2117 of 2117 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings remain open: measured packaging Option A/B, initial skill scope, and Qwen/OpenCode/other managed-harness coverage. Do not treat proposals as rulings.

Outcome: a user can install, use, update, diagnose and recover AGY CPP support
from instructions matching demonstrated behavior and honest parity limits.

Acceptance:
- Update HOST_MANAGED_ARTIFACTS.md, counter-model-evidence.md, README.md and
  an AGY setup reference with measured paths, packaging, ownership, opt-in,
  local additions, update/status, failure recovery and uninstall behavior.
- A bounded live walkthrough loads a published topic skill from an unrelated
  repository, refreshes a stale managed install without changing a foreign
  skill, checks rules/MCP, and demonstrates advertised receipt-backed flow.
  Any deferred command/flow capability remains visibly incomplete with a
  named delivery item; do not close the epic while material promises are unmet.
- Run required focused docs checks and required full verification in PR CI,
  never a prohibited heavy local suite; exact-head CI must be green.
- Preserve decisions and measured contracts in maintained docs before retiring
  temporary specification/evidence coordination files.

Dependencies: 2.3 and 3.2, plus any explicitly required command-skill follow-up.
Controls: reuse actual positive/negative installation, rule, MCP and receipt
artifacts from earlier issues; do not create a separate always-green readiness
gate. Verification instructions must name their demonstrated failure input.
Readers/lanes: user walkthrough executes the documented commands against real
outputs. Closing report names every material promise and demonstrated lane;
unsupported/unexercised host, CI, driver or toolchain lanes remain explicit.

Dependency links: #1886, #1893.


<!-- end of body -->
