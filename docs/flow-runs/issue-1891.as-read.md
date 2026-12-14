<!-- flow-run n=1 id=acd3495c65ad40159e89fb3f0e0cf457 -->
## Run 1 - issue #1891 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1891
- Read at:      2026-12-14T06:40:09Z
- updatedAt:    2026-12-13T17:18:16Z   (context only - moves on comments and labels)
- Body digest:  2ff9a1abaa6957ebdb7d93703ab031924a14ace1ca77e2fdfc26d8e1d396978e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2237 of 2237 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings (2026-11-22): Option B managed copies, no symlinks; topic skills first. Initial Claude/Codex/AGY coverage is explicitly partial. pi, Qwen and Gemma/OpenCode are named follow-ups for the final all-harness contract. Documented ADR/plan lands before scaffold activation.

Outcome: AGY reaches CPP-managed MCP tools with measured transports and detects
their drift while preserving unrelated registrations.

Acceptance:
- Use Option B key-scoped merge into ~/.gemini/config/mcp_config.json under
  the CPP coordination lock; preserve foreign keys and entries, and report
  invalid/unreadable configuration truthfully. Native plugin scoping is not
  the selected initial mechanism.
- Verify a real stdio call and controlled Streamable HTTP call through the
  emitted registration, with an actual server-response nonce. AGY -p may
  return exit 0 for a dead MCP server, so static config-current and live health
  remain separate claims. Do not put credentials in commands, fixtures or logs.
- Extend mcp-drift.py and feed its actual output through init/status and
  the shared updater's reporting contract.
- Implement the transport policy justified by 1.1. The proposed stale /sse
  case is valid only against the measured unsupported-transport contract;
  if that premise changes, revise the control under the owner-agreed contract.

Dependencies: 1.1; shared-driver integration follows 1.3.
Controls: committed valid registration, stale/unsupported transport,
missing owned key, foreign neighbor and unexaminable config. Use a live working
transport comparison when interpreting runtime refusal; dead server alone
cannot prove a transport is unsupported.
Readers/lanes: AGY MCP runtime consumes actual emitted config; init/status consume
real drift output. Key-scoped merge, absent/present hosts and
foreign registrations require explicit coverage, with live-service limits named.

Dependency links: #1887.


<!-- end of body -->

<!-- flow-run n=2 id=3e8c0937a4684fcf8cf648383a7a755a -->
## Run 2 - issue #1891 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1891
- Read at:      2026-12-14T06:54:58Z
- updatedAt:    2026-12-13T17:18:16Z   (context only - moves on comments and labels)
- Body digest:  2ff9a1abaa6957ebdb7d93703ab031924a14ace1ca77e2fdfc26d8e1d396978e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2237 of 2237 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings (2026-11-22): Option B managed copies, no symlinks; topic skills first. Initial Claude/Codex/AGY coverage is explicitly partial. pi, Qwen and Gemma/OpenCode are named follow-ups for the final all-harness contract. Documented ADR/plan lands before scaffold activation.

Outcome: AGY reaches CPP-managed MCP tools with measured transports and detects
their drift while preserving unrelated registrations.

Acceptance:
- Use Option B key-scoped merge into ~/.gemini/config/mcp_config.json under
  the CPP coordination lock; preserve foreign keys and entries, and report
  invalid/unreadable configuration truthfully. Native plugin scoping is not
  the selected initial mechanism.
- Verify a real stdio call and controlled Streamable HTTP call through the
  emitted registration, with an actual server-response nonce. AGY -p may
  return exit 0 for a dead MCP server, so static config-current and live health
  remain separate claims. Do not put credentials in commands, fixtures or logs.
- Extend mcp-drift.py and feed its actual output through init/status and
  the shared updater's reporting contract.
- Implement the transport policy justified by 1.1. The proposed stale /sse
  case is valid only against the measured unsupported-transport contract;
  if that premise changes, revise the control under the owner-agreed contract.

Dependencies: 1.1; shared-driver integration follows 1.3.
Controls: committed valid registration, stale/unsupported transport,
missing owned key, foreign neighbor and unexaminable config. Use a live working
transport comparison when interpreting runtime refusal; dead server alone
cannot prove a transport is unsupported.
Readers/lanes: AGY MCP runtime consumes actual emitted config; init/status consume
real drift output. Key-scoped merge, absent/present hosts and
foreign registrations require explicit coverage, with live-service limits named.

Dependency links: #1887.


<!-- end of body -->

<!-- flow-run n=3 id=6b9ff34cc71049dbbc91bb9c2f91e54f -->
## Run 3 - issue #1891 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1891
- Read at:      2026-12-14T07:18:52Z
- updatedAt:    2026-12-13T17:18:16Z   (context only - moves on comments and labels)
- Body digest:  2ff9a1abaa6957ebdb7d93703ab031924a14ace1ca77e2fdfc26d8e1d396978e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2237 of 2237 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings (2026-11-22): Option B managed copies, no symlinks; topic skills first. Initial Claude/Codex/AGY coverage is explicitly partial. pi, Qwen and Gemma/OpenCode are named follow-ups for the final all-harness contract. Documented ADR/plan lands before scaffold activation.

Outcome: AGY reaches CPP-managed MCP tools with measured transports and detects
their drift while preserving unrelated registrations.

Acceptance:
- Use Option B key-scoped merge into ~/.gemini/config/mcp_config.json under
  the CPP coordination lock; preserve foreign keys and entries, and report
  invalid/unreadable configuration truthfully. Native plugin scoping is not
  the selected initial mechanism.
- Verify a real stdio call and controlled Streamable HTTP call through the
  emitted registration, with an actual server-response nonce. AGY -p may
  return exit 0 for a dead MCP server, so static config-current and live health
  remain separate claims. Do not put credentials in commands, fixtures or logs.
- Extend mcp-drift.py and feed its actual output through init/status and
  the shared updater's reporting contract.
- Implement the transport policy justified by 1.1. The proposed stale /sse
  case is valid only against the measured unsupported-transport contract;
  if that premise changes, revise the control under the owner-agreed contract.

Dependencies: 1.1; shared-driver integration follows 1.3.
Controls: committed valid registration, stale/unsupported transport,
missing owned key, foreign neighbor and unexaminable config. Use a live working
transport comparison when interpreting runtime refusal; dead server alone
cannot prove a transport is unsupported.
Readers/lanes: AGY MCP runtime consumes actual emitted config; init/status consume
real drift output. Key-scoped merge, absent/present hosts and
foreign registrations require explicit coverage, with live-service limits named.

Dependency links: #1887.


<!-- end of body -->

<!-- flow-run n=4 id=9b3483de26c340bbb3bb6ce63217de22 -->
## Run 4 - issue #1891 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1891
- Read at:      2026-12-14T07:35:54Z
- updatedAt:    2026-12-13T17:18:16Z   (context only - moves on comments and labels)
- Body digest:  2ff9a1abaa6957ebdb7d93703ab031924a14ace1ca77e2fdfc26d8e1d396978e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2237 of 2237 (cap 16384)

### Body as read


Parked: scaffold pending the ADR 0014 / plan merge; scope may change
Tier: 2

Parent: #1876

Planning scope: this Codex group authors CPP code and issues; AGY is test-only. One AGY PR in flight, PR CI only, Kyle series-27 CI priority. Owner accepts and merges ADR0014 before code merges; Kyle stays on CPP v13.0.0.

Owner rulings (2026-11-22): Option B managed copies, no symlinks; topic skills first. Initial Claude/Codex/AGY coverage is explicitly partial. pi, Qwen and Gemma/OpenCode are named follow-ups for the final all-harness contract. Documented ADR/plan lands before scaffold activation.

Outcome: AGY reaches CPP-managed MCP tools with measured transports and detects
their drift while preserving unrelated registrations.

Acceptance:
- Use Option B key-scoped merge into ~/.gemini/config/mcp_config.json under
  the CPP coordination lock; preserve foreign keys and entries, and report
  invalid/unreadable configuration truthfully. Native plugin scoping is not
  the selected initial mechanism.
- Verify a real stdio call and controlled Streamable HTTP call through the
  emitted registration, with an actual server-response nonce. AGY -p may
  return exit 0 for a dead MCP server, so static config-current and live health
  remain separate claims. Do not put credentials in commands, fixtures or logs.
- Extend mcp-drift.py and feed its actual output through init/status and
  the shared updater's reporting contract.
- Implement the transport policy justified by 1.1. The proposed stale /sse
  case is valid only against the measured unsupported-transport contract;
  if that premise changes, revise the control under the owner-agreed contract.

Dependencies: 1.1; shared-driver integration follows 1.3.
Controls: committed valid registration, stale/unsupported transport,
missing owned key, foreign neighbor and unexaminable config. Use a live working
transport comparison when interpreting runtime refusal; dead server alone
cannot prove a transport is unsupported.
Readers/lanes: AGY MCP runtime consumes actual emitted config; init/status consume
real drift output. Key-scoped merge, absent/present hosts and
foreign registrations require explicit coverage, with live-service limits named.

Dependency links: #1887.


<!-- end of body -->
