# Review guards (#2013)

The observed T6 source is the committed advisory comment fixture in
`tests/fixtures/counter_model/review_guards/t6-advisory-observed.txt`. It said
REQUIRED:NO and wrote no JSON. The REQUIRED fixture is a separately constructed
policy carrier preserving scope=diff-only and network=unverified. It does not
claim the observed advisory run was a failed REQUIRED review.

Three regressions were executed against untouched production main
`2e61774d29c618e77b2e22d220f2336f0c2436d9` before implementation: the shipping
writer accepted changed bytes under unchanged HEAD; the enrolled consumer
accepted the derived REQUIRED partial posture; the actual flow:auto PR template
omitted scope/network. All three failed their intended assertions (3 FAIL,
0 ERROR, 0 SKIP). The initial regression/fixture commit is `c6665408`.

The expanded focused battery after implementation passed 572 tests, including
the historical receipt corpus, both enrolment modes, writer artifact binding,
actual shell review entry, scope/network probes and fixture cleanup. That is
focused evidence, not the full finish gate.

Registered controls carry committed positive, negative and unexaminable cases:

- `counter-model-tree-unchanged`: changed HEAD, working bytes, hidden bytes,
  executable mode, index metadata and stored tree identity. A comparison-blind
  anchor misses each plant while preserving the missing-observation refusal.
- `counter-model-required-review`: actual CLI REQUIRED validation and both
  enrolled finish/CI modes agree. Partial scope/network refuses without an
  explicit reason, and the honest-skip positive retains partial labels.
- `counter-model-honest-labels`: real producer receipts render full and partial
  advisory labels; an unsupported stronger claim and unreadable input refuse.
  The naive label copier renders the forged claim, demonstrating blindness on
  the reporter refusal axis.
- `counter-model-tree-entry`: a fake model changes a tracked file during the
  real shell entry. Current code blocks; removing the plant reports ran. The
  retained, byte-compared actual-main shell helper misses the plant.

The artifact guard compares endpoints, not continuous activity. A transient edit
restored between captures is outside its claim and has an explicit residual
test. Ignored dependencies are outside the working-content population. Network
posture remains a sandbox-probe proxy rather than direct evidence of every
review-time connection. Native adapters lacking a probe retain unverified.
