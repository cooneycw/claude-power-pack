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


## Stacked #2015 limitation distinction

Commit A `692d65035f1b6f3724d3eefa5dd8b116f450fa88` fixes only the two
command-document CI gates: the exact bash-0078 status/exec/scope line is retained,
`--required` occupies its own continuation, and both word budgets pass without
raising them. Its expanded focused rerun passed 572 tests.

Before #2015 production changes, all five verdict cases ran at commit A:

| Case | Pre-fix assertion result | Meaning |
|---|---|---|
| Full, no probe, limitation | FAIL | Old policy refuses the valid completed review |
| Diff-only, explicit skip reason | PASS | Existing honestly-skipped behavior retained |
| Diff-only, limitation only | PASS | Existing partial-scope refusal retained |
| Full, unverified, neither field | PASS | Existing refusal retained; not a regression red |
| Forged limitation on sandbox-probe receipt | FAIL | Old policy ignores the forged field when an explicit skip reason is also present |

Actual pre-fix result: 2 FAIL, 3 PASS, 0 ERROR, 0 SKIP. Only the two changed
distinctions are regression reds. The other three are compatibility controls.
The five committed carriers run the actual REQUIRED validator, both enrolled
modes and renderer; their blind anchor reads JSON and copies claims without
checking posture. A successful no-probe limitation never changes network from
unverified or upgrades scope.


## Carrier correction after full CI

CI 4152 found six failures. The exact published phrases are restored, and
existing branch-owned receipts now require modern observation/measurement
fields at enrolment. Plain historical validation remains compatible. No date
cutoff or ancestry exemption is used. Detached readers must declare the branch;
they no longer judge all reachable receipts when the branch is unknown.

The existing ancestor control passes on main `2e61774d` but fails on original
implementation `63ad1461`, doc fix `692d6503` and limitation fix `27b490c7`.
The first implementation introduced the refusal, not the later two commits.

Carrier modernization preserves existing verdicts and Git topology. The frozen
[before/after graphs](issue-2013-fixture-graphs.json) record every commit and ref
for 14 GOOD control cases plus three representative unit graph builders. IDs
may change when committed carrier bytes change; parent edges, messages, ref
roles and detached/named HEAD positions remain the same. The data-only carrier
helper adds no Git operations. A committed unknown-parent input proves the
graph reader rejects an unresolvable graph instead of calling it unchanged.

The new missing-capture/reused-branch/detached entry cases ran against the
unmodified `78390f7b` helper: 8 FAIL, 0 ERROR, 0 SKIP (both finish and CI modes).
A further legacy `direction=delegated`/missing-scope case passed incorrectly in
CI mode before its exception was removed: 1 FAIL / 1 PASS across the two modes.
The old verdict expectations are unchanged; GOOD policy carriers now carry
constructed stable observations and explicit no-probe limitations or partial
skip reasons. The delegated GOOD carrier uses the real owned schema-5 producer,
with Codex implementing and Claude reviewing.

Generated-output attribution follows merged precedents `793682c5` (#1986) and
`dbcc728a` (#1980). Only explicit input-delta entries may change; the historical
404-member measurement and pinned transform/parser remain immutable. The
unattributed-helper marker is a committed negative input for this detector.


Input attribution was derived from the actual Make build at correction commit
`f15d5ef38a5c4ded2264286639c8125fd69a48d7`:

```bash
python3 controls/antigravity-skill-build/tools/attribute-input-delta.py --source-commit f15d5ef38a5c4ded2264286639c8125fd69a48d7 --output docs/measurements/issue-2013-attribution.json --write
```

[Raw derived rows](issue-2013-attribution.json) record actual output SHA256 and
mode for 14 changed paths. The derivation asserts that the 404 historical
members, baseline commit and generator/parser pins stay unchanged. It refuses
a mismatched source revision before generating or writing data.

The unattributed-marker proof reported clean GREEN, planted helper RED, restored
GREEN. Both independent generators agreed on all three inputs; the attribution
assertion alone refused the unapproved byte change. The committed negative test
first proves a clean baseline before planting the marker. The full parity module
then passed; [negative proof metadata](issue-2013-attribution-negative.json)
records the raw assertion fingerprint and repeatable test command.

The scalar-schema/ruling fixture is also modernized only after its historical
shape assertions. Its single empty `initial` commit and `fixture` ref/HEAD are
byte-identical before/after the uncommitted receipt payload changes. The two
ruling verdicts remain unchanged. Full R2 exposed four unrelated nested-pytest
failures from inherited outer `PYTEST_ADDOPTS --basetemp`; the verification
driver now uses a short TMPDIR and no inherited basetemp/XML flags. No unrelated
pytest-witness or project-generator source changes are included.
