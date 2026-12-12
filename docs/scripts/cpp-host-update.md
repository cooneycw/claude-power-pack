# cpp-host-update: shared managed copies and Claude links (PARTIAL)

Issue #1889 (A core, B1 copies, B2a existing links, B2b-1 maintained reader); implementation source of truth is the
[host update contract](../../.specify/specs/antigravity-host-update/spec.md).

Delivery A implements these types/callbacks through a fixture-only CLI and
neutral filesystem core. B1 adds the production copy adapters described below.
Importing modules performs no configuration reads
or filesystem writes. Publication and verification require an explicit adapter
policy and a bound source revision. The callback API and explicit fixture mode
remain compatible. B2a adds a separate production-only Claude link backend;
the neutral copier still refuses symlinks. Maintained command wiring is B2b-1 below. B2b-2a adds the default-refusing native probe gate, [`agy-native-probe`](agy-native-probe.md), with no native callback registered; a real native run (B2b-2b) needs its own owner ruling.

Import value types from `lib.host_update.models` and callbacks/functions from
`lib.host_update.driver`. `Adapter` has a `harness` identifier and:

```python
preflight(request: Request) -> Policy
discover(policy: Policy, request: Request) -> Discovery
build(revision: Revision, policy: Policy) -> ExpectedBuild
```

The core entry signatures are:

```python
inspect(adapter: Adapter, request: Request) -> AdapterResult
refresh(adapter: Adapter, request: Request) -> AdapterResult
run(adapters: Sequence[Adapter], request: Request, *, verify_only: bool = False) -> RunReport
```

`Request` binds one `Revision` (full commit and approved immutable snapshot
root), optional explicit selection, bounded lock timeout and explicitly named
adoption paths. `ExpectedBuild` carries the matching revision, expected packages
with in-memory bytes/modes, and the expected manifest digest. The implementation
re-derives and checks that digest; a caller-provided value is not evidence.
Builders can call the pure `build_manifest_sha256(revision, packages)` helper
instead of guessing its canonical sorted JSON encoding.

`Policy` names the selected skills root, exact ledger file, exact lock and a
management work root. Ledger/work locations belong inside the selected skills
root but outside discoverable packages. Only the exact lock may be outside
that skills root; its parent is not another authorized inventory/write scope.
The pure `member_allowed(path, mode)` predicate permits pi to require Markdown
and 0644 without forcing that policy on AGY. No JSON member is required inside
packages. A final pi hidden-directory choice is not implied by these types.

The trailing `partial_refresh` policy option defaults to false, after
`member_allowed`, preserving existing positional callers and whole-population
refusal. Production copy adapters opt in: a conflicting package and its prior
record are preserved while safe packages refresh under the same locks. The
result retains full-population counts and named conflicts, with exit 1 and
action `refreshed` when safe packages progressed. This does not make policy,
source, ledger, build-integrity or cross-identity ownership failures skippable.

Preflight runs before installed-root IO, including realpath traversal and lock
creation. Discovery uses only that policy's authorized paths; it cannot turn
CLI presence into ownership. Source selection/exclusion is adapter policy, so
pi's all-history-candidate exclusion is not replaced by a basename scan.

`Inspection` retains per-member conflicts and examined/expected counts. Result
rows separate before/after state, action, adapter exit/reason/remedy and record
reconciliation. AdapterError preserves native refusal/unknown/not-applicable
outcomes. Physical fidelity never establishes contextual runtime selection;
`Effectiveness` is independently unknown until supported context/evidence exists.

The ownership schema records source, revision and relative member SHA256/mode
with a CPP producer/schema marker. A single external ledger may hold these
records. No ownership marker authorizes deletion of unexpected foreign content.
Installed bytes and modes are re-inspected before a record is published. A
shared ledger uses adapter-identity namespaces. The core serializes its
read-modify-write with a sibling lock derived from the ledger path, even when
adapters supply different primary locks. A shared work root likewise has a
derived sibling lock protecting transaction state. For ledger `ledger.json`
and work directory `work`, these are `.ledger.json.cpp-lock` and
`.work.cpp-lock` in their respective parents, inside the approved install root.
Locks are acquired in file-identity order and duplicate identities are acquired
once. Verify opens existing locks shared and never creates them; refresh uses
exclusive locks. Lock files persist outside transient cleanup trees.

System symlink ancestors above the adapter-approved install root are accepted.
The root itself and every descendant are opened without following symlinks.
Adapter preflight must validate user-controlled prefixes before granting that
root; fixture preflight enforces this below its marked fixture anchor.

Changing these public signatures requires notifying the pi worker before its
consumer changes. Internal implementation may evolve without duplicating the
framework in an adapter. Tests and committed controls exercise the real core
before review or PR.

## Fixture CLI

`make test-host-update-core` exercises the core and actual CLI; the transaction
stress target `make test-host-update-lock-repeat` repeats its synchronized
subprocess tests 20 times. `make host-update-controls` runs the registered
good/bad/unknown cases and their constructed blind anchor. The full repository
suite and `negative-controls` target remain the finish gate's authority.

For an explicitly prepared disposable tree:

```sh
make host-update-verify FIXTURE_ROOT=/tmp/owned-fixture
make host-update-refresh FIXTURE_ROOT=/tmp/owned-fixture
```

The root must contain `.cpp-host-update-fixture` with exactly
`cpp-host-update-fixture-v1` and a trailing newline. `fixture.json` has schema 1,
a full `revision`, a relative `source` Git checkout and an `adapters` list. Each
adapter names `harness`, optional `selected`, relative `source`, `install`,
`ledger`, `lock`, `work` paths, and packages. A package supplies `name`,
`canonical_source` and a member map; each member names its source-relative file
and optional mode (0644 by default). Every path is bounded by that fixture tree.
`controls/host-update-core/run-case.py` independently constructs complete examples.

The source checkout must be clean and at the requested full commit before and
after build. Foreign inherited `GIT_*` settings cannot redirect it; global Git
config, hooks/fsmonitor and optional Git writes are disabled for these checks.
The fixture adapter reads tracked regular-file blobs from the pinned commit,
not ignored/untracked working-tree bytes or a hand-built report. Replace refs
cannot redirect those blob reads. Other trusted adapters own their build
transforms and must preserve that source-revision contract.

CLI operations are `verify` and `refresh`, with `--fixture-root`, optional
`--lock-timeout` (0-3600 finite seconds), `--selected auto|yes|no`, explicitly
named `--adopt` paths and `--json`. The JSON report carries schema, revision,
coverage `fixture-only`, per-adapter rows and an aggregate exit. Rows retain
before/after inspections, examined/expected counts, conflicts, action, native
exit/reason/remedy and separate effectiveness evidence. Human verdicts are
`HOST_UPDATE: current` (0), `failure` (1), `unknown` (4), `not-applicable` (5),
or invalid fixture/invocation (2). Known failure takes precedence over unknown;
otherwise all selected adapters must be current for exit 0. An empty selection
is 5, never a zero-validated success.

## Preservation and interruption

The current ledger format is schema 1, producer `claude-power-pack`, with an
`adapters` object keyed by stable adapter identity. Each identity owns its
explicit package-record map. Adapters sharing a ledger must use the same exact
lock; the core preserves other identities' records under that lock. Renaming
an identity does not silently adopt its old packages.
An existing claim by another CPP identity is an ownership collision even with
`--adopt`; it needs an explicit migration rather than two simultaneous owners.

Verify opens an existing lock read-only and takes LOCK_SH. An absent lock does
not create any file, directory or record; a lock appearing during inspection
causes a locked retry. Unreadable evidence, contention timeout or unsupported
locking is unknown. Refresh uses LOCK_EX, re-inspects under it and checks every
conflict before starting a transaction. Cooperating writers are serialized;
native/non-cooperating writers remain outside that guarantee.

Present members differing from their old record are hand-edited, even when a
new build also differs. Missing+edited mixtures retain both member conflicts.
Unexpected files/directories and unmanaged same-name targets are preserved and
refused. An unchanged valid owned orphan can be pruned; edited or unexpected
orphan content is preserved for review. If the complete installed output already
equals the new build and prior ownership is valid, refresh may update only the
record, including removal of retired absent record members; verify never
reconciles it.

Explicit reviewed adoption names the conflicted package/member paths. Old
package bytes are moved to recoverable backups inside the allowed work scope;
the result's remedy identifies the relative backup location. There is no force
flag or implicit adoption. The copier does not open unexpected foreign files
for hashing merely to decide that they are not owned.

Publication stages under the approved work root and writes pending transaction
evidence before replacing installed packages. It verifies actual installed bytes,
membership and modes before publishing their ledger, then verifies the ledger
as well. Interrupted work retains pending evidence/backups and subsequent
inspection reports unknown. Recovery is deliberately a reviewed operation;
this delivery does not guess a rollback or claim whole-host atomicity.

## Evidence scope

The committed controls distinguish current installations from stale/missing/
hand-edited/unmanaged input and held-lock unknowns. No-lock controls compare
complete pre/post trees; preservation-oracle failures are not counted as detector
findings. The independent constructed anchor copies/prunes simple owned output
but always reports current and ignores locks: it agrees on good cases and misses
the bad cases. Its clean result on the unknown lock case is explicitly declared.

Pipe-synchronized subprocess tests establish actual flock EAGAIN before releasing
another writer. Both same-package revision orders and different packages sharing
one ledger are covered; the unlocked-copier mutation fails the synchronization
oracle. Another mutation creating a lock during verify fails the no-write oracle.
These A results are disposable fixture evidence, not AGY/pi execution, runtime
selection or production discovery. B1 adds actual copy-adapter tests below;
all-harness and maintained-command acceptance remain separate.


## Production adapters (B1 copies, B2a links)

Use `uv run python scripts/cpp-host-update.py refresh --source-root /path/to/cpp`
or the read-only installed-output operation `verify`. `--home /explicit/home`
changes the approved anchor for the four production components. Make equivalents are
`make host-update-refresh` and `make host-update-verify`, with
`HOST_UPDATE_SOURCE`, `HOST_UPDATE_HOME` and optional `HOST_UPDATE_FLAGS`.
Supplying `FIXTURE_ROOT` retains the original disposable fixture operation.

The initial registry is explicitly **PARTIAL**:

| Row | Installed copy scope | Lock |
|---|---|---|
| claude-topics | ~/.claude/skills | ~/.claude/.cpp-skill-install.lock |
| codex | ~/.codex/skills | ~/.codex/.cpp-skill-install.lock |
| antigravity | ~/.gemini/config/skills | ~/.gemini/config/.cpp-skill-install.lock |
| claude-links (links) | ~/.claude/commands and ~/.claude/scripts | ~/.claude/.cpp-skill-install.lock |

Claude command/helper `links` are the separate B2a component below. Maintained
`/cpp:update` uses the B2b-1 shared refresh and guarded report below.
pi has a standalone core-backed adapter, but shared-registry enrollment remains
a follow-up, as do Qwen and Gemma/OpenCode. Command-derived AGY invocation and
runtime identity remain separate work. This CLI does not call native models,
read authentication stores, list agent/config roots or infer ownership from
an installed CLI. File fidelity does not establish runtime selection.

Default selection is existing validated CPP ownership or a recognized canonical
source/GENERATED marker. `--select HARNESS` additionally selects an absent copy
installation for repair; link kinds still require established matching entries.
Selection does not filter out other managed harnesses.
With no managed/explicit selection, return not-applicable (5) without creating
host roots. Initial planner/capability/status enrollment remains #1893.
Read-only verification cannot label a missing, edited or unreadable ownership
record current; the narrow refresh-only bootstrap is described below.

Each copy root has `.cpp-managed/ownership.json` and bounded work/coordination files.
Read-only verify creates no installation root, lock or record and never repairs
metadata. The source phase uses an owned standalone private clone with a
detached checkout and removes it afterward. It reads shared source objects but
does not register a worktree or write metadata in the caller's repository. A clean source
and the requested commit must be available. The pinned driver and builders run
from that snapshot. Source file modes are normalized from Git before the
Codex generator runs, including checkout creation under umask 000.
No adapter pulls or resolves a different revision. Every attempted row reports
the same full commit; a source failure reports not-attempted with no guessed SHA.

User-controlled prefixes, including .gemini and config ABOVE skills, are opened
no-follow before inventory/build/lock operations. System aliases above the
approved home anchor are not authority for user config aliases. Symlinks and
foreign entries remain refused/preserved. `--defer-surface PATH` (or the existing
`CPP_DEFER_SURFACES` data) refuses overlapping roots and exact external locks;
there is no manager detection or silent successful skip.

A legacy marker is discovery evidence, not prior byte provenance. Refresh can
initialize records only for complete legacy packages already equal to a fresh
build in membership, directories, bytes and modes, rechecked under the existing
exclusive lock. It changes no package bytes and reports metadata refreshed.
Stale legacy output without verifiable prior records stays unknown (4), with a
reviewed migration remedy. `--adopt HARNESS:PACKAGE[/PATH]` is refresh-only,
explicitly scoped and uses the core's retained backup; it is never a global
force switch. Invalid/traversing adoption paths are invocation errors (2).
Foreign neighbors, internal additions and edited orphans are preserved.
Within a selected copy adapter, a same-name foreign package or hand edit blocks
only that package. Safe packages still refresh; the row remains non-current
with exit 1, a named conflict and a preservation remedy. An edited orphan keeps
its bytes and old ownership record. No default remedy replaces a foreign skill.
The standalone pi adapter independently opted into package-partial refresh in
[PR1914](https://github.com/cooneycw/claude-power-pack/pull/1914). The neutral
policy default remains false; pi enrollment in this shared host registry is deferred.

Human and schema-2 production JSON reports carry per-adapter evidence, before/action/after,
nonzero expected/examined populations, reason/remedy and unknown effectiveness.
Production JSON names included and deferred components, coverage `partial` and
backend `mixed` with explicit per-component labels. The existing fixture schema
remains unchanged. Exit 1 wins
over unknown 4; all selected current is 0; no selection is 5. Failures remain
isolated by harness and do not imply a host-wide transaction or rollback.

The Codex lock coordinates with its old installer, but old/native writers need
not honor the new ledger protocol. Direct native AGY operations do not take the
CPP lock. The historical native probe and one-run ruling are not reusable
permission. Any future probe must refuse launch without a recorded governing
ruling reference in both authentication lanes, including dedicated file-token
setup. No new native run is acceptance evidence for B1.

That refusal now exists as [`agy-native-probe`](agy-native-probe.md) (B2b-2a):
every native step, in both lanes and including dedicated setup, validates a
schema-1 ruling record bound to the reviewed head, issue, run, lane, operation
and a window of at most 7 days before any callback is looked up. It registers
no native callback, so it launches nothing.


## Existing Claude links (B2a)

Production JSON is schema 2, `backend: mixed`, with exactly four rows in registry
order: `claude-topics/copies`, `codex/copies`, `antigravity/copies`, and
`claude-links/links`. The production serializer adds per-row backend labels;
fixture and Pi API/serialization remain unchanged. Each row carries the same
full revision, including unselected `not-applicable` rows. Current requires a
nonzero expected population and complete examined counts. A missing/mislabelled
component, old schema or unsupported pinned entry is refused before trusting a
success. Old callers cannot execute the new protocol entry and new callers
cannot execute the old one; this is an explicit compatibility boundary.

The links backend independently discovers existing command-family directory
links under `~/.claude/commands` and helper links under `~/.claude/scripts`.
Helpers are tracked executable regular files immediately under `scripts/`
whose names are non-hidden, matching the existing installer glob,
regardless of extension. The installed leaf and literal absolute target must
match the exact approved persistent CPP root and tracked source mapping.
Foreign-only directories, CLI presence, `--select claude-links`, and the other
kind's installation do not enroll a tier. Missing entries in an established
kind may be repaired, without creating an absent helper root.

The source root supplied by the caller persists beyond the invocation. It must
be clean and at the same full commit as the private execution snapshot. Links
never point into that disposable snapshot. Source reads use a no-follow source
authority after target mapping is proved, independently compare tracked Git
object bytes, family membership and Git executable bits, and recheck the target
after refresh. Checkout group/world permission bits are preserved, including
umask-000 checkouts. The target is never pulled, moved, cleaned or chmodded.
A different requested revision may still update copies, but makes the links
unknown until the persistent target is independently at that revision.

Verify checks installed entry types and target text without following installed
links, holds an existing shared Claude lock and creates no lock/directory/link
or record. Refresh holds the same exact `~/.claude/.cpp-skill-install.lock`
exclusively with a bounded wait and re-inspects descriptor-bound roots and
entries before mutation. Appearance/replacement of the lock during inspection
is unknown. Cooperating shared updater calls serialize; legacy/native writers
that ignore this lock remain outside that guarantee.

Safe missing links progress even when an expected entry has been replaced by
foreign content. Such files, directories, relative/wrong links and mixed farms
are preserved, with full conflicts and exit 1. Only proven retired links whose targets are gone can be
unlinked: exact name/target, prior tracked kind membership in up to 64 available
path-history commits, a dangling target under the existing lock, and unchanged
link identity immediately before removal. Retired links with live targets stay
unmanaged/exit1 with a precise preserved-for-review conflict.
A source-shaped orphan with insufficient history is preserved as unproven;
shallow history supplies no guessed deletion authority. No recursive deletion,
foreign conversion, adoption flag or broad root enumeration is added.

For this row, `expected_packages` counts selected expected link entries;
`expected_members` counts their tracked source files, and `examined_members`
counts the source files whose installed links also match. Source/path/integrity
uncertainty stops the link backend while copy rows can progress independently.
The row never reports `copies`; runtime effectiveness remains unknown.

`make test-host-update-links` exercises actual source/install histories.
`make host-update-link-controls` runs a confined positive, preserved outside,
dangling and regular-replacement negatives, and held-lock unknown against the
real CLI and a constructed always-current anchor. This proves installed/source
fidelity, not live model instruction following. `/cpp:update` readers, epic
acceptance and the default-refusing native probe are B2b; no native run or auth
setup is authorized by B2a.


## B2b-1 maintained command reader (subset acceptance)

The maintained `.claude/commands/cpp/update.md` performs one shared refresh for
existing Claude topics/links, Codex and AGY, even when no new source was pulled.
It captures a full revision, forwards deferrals, and reads the actual exit plus
the closed production report before naming each row and its expected/examined
population. No installed personal helper runs as trusted code. There is no
legacy fallback, separate command-link repair or second Codex installer.
The final summary invalidates managed currency if the checkout revision moved.
A no-selection exit5, pre-execution unknown4 or refusal1 can retain its existing
empty producer revision; the reader accepts that only when every action is
not-attempted/refused, and still guards the checkout revision. None can claim
current. A deferred Claude link scope keeps its named refusal and exit1.

Every Bash fence runs in its own process. Required inputs are literal bindings
in that call, validated before use; no earlier variable, array or function is
assumed to survive. Migration binds the printed full revision, reviewed package
list, initial exit and this run's explicit yes/no decision. Missing/malformed
bindings refuse. The finish fence binds the original revision and reports only
stable versus moved/unavailable. Stable never turns an earlier unknown/failure
into current: the summary retains the latest actual Step5a report and exit,
including frozen/declined migration. A changed revision overrides it with4.

The producer marker advances from2 to3 because removing maintained wiring
from the closed deferred set would make a B2a caller reject its report AFTER
writes. Frozen predecessor tests prove the old caller now refuses BEFORE
execution. A stale marker2 producer is also refused before execution. JSON
schema2, component rows, neutral core and Pi APIs remain unchanged.

Claude links and Codex run with ordinary stdlib Python. YAML is loaded only
for selected Claude topics/AGY operations; missing PyYAML is a named per-adapter
UNAVAILABLE/unknown4, while independent stdlib components can progress.
Partially updated/conflicting installations retain exit1. Source/entry absence
is unavailable4; malformed output after execution is failure1 and requires
inspection. A CLI executable does not enroll an absent install.

`make host-update-command-check` runs owned real command fixtures registered
under controls/cpp-update-host-refresh, using a fresh Bash process per fence.
The stale GOOD case proves actual
writes with no pull. BAD cases prove the unwritable executing identity and
closed-reader rejection of malformed output. The constructed anchor performs
the real refresh but forges current/0; it must miss both BAD inputs while
repairing the GOOD input. `tests/test_host_update_command.py` additionally
covers revision movement, preservation, no selection, deferrals and plain
runtime dependencies. Historical confirmed-prune tests retain their frozen
legacy fences and are not presented as the current command reader. The all49
fence input audit has committed lost-variable, lost-function and conditional-
assignment controls. It requires ShellCheck; absence is an explicit unexamined
skip, not evidence of zero dependencies. The separate-process current/migration
regressions both failed against cdf04386 before this correction.

This is B2b-1 subset evidence. Command-derived AGY invocation, a guarded native
probe, fresh authorization for both authentication lanes and native effectiveness
remain B2b-2 or later. No generated Codex cpp-update reader exists; the generator
excludes that command. Historical native attempt4 probe bytes remain immutable.
#1889 and #1876 remain open/PARTIAL.

### Owner 1889 A: reviewed legacy Codex migration

Stale legacy output has no trusted prior ledger, so it still returns unknown4.
Bootstrap now names every differing expected package in existing UNKNOWN
conflicts and separately names retired/unexpected packages as UNMANAGED.
No ownership is inferred from a generated marker and no package is adopted
automatically. Byte-identical legacy output initializes its record without a
migration question. Actual v13.0.0 output was identical before the owner-approved
generator-input change below; it now names the two affected packages for
migration. The current-source identical legacy control still asks no question.

For stale expected Codex packages with no unexpected legacy entries, update
shows the named list and one executable command with repeated, scoped
`--adopt codex:PACKAGE` flags. The command uses the persistent checkout path and
captured full revision. Ask once for that list; silence and inherited environment
values do not approve it. The core moves each original package into its retained
transaction backup before replacing that package, then verifies the published
bytes and record. The report names the recovery location. On decline, bytes and
the absent ledger remain unchanged and the final summary says Codex refresh is
frozen, with the command. Revision movement before migration refuses the retry.

Retired/unexpected legacy entries are preserved, never adopted and require
separate review before this migration is offered. This keeps the existing
Decision2 refusal rather than inventing deletion or ownership authority.
There is no fallback to the legacy installer. An approved migration retries
through the same shared writer; subsequent ordinary updates need no adoption.


### Owner-approved generator data retirement

[Owner ruling B](https://github.com/cooneycw/claude-power-pack/issues/1889#issuecomment-7204721638)
allows exactly six retired cpp/update records to be deleted from the current
Codex generator's checkout-reference exception table. Re-adding those rows must
rebuild the exact frozen v13 generator; any other byte change fails the guard.
The parser and frozen generator/parser references and pins remain unchanged.

The generator is also bundled source for flow-auto and flow-finish. Its two
copies and their SHA256SUMS therefore change as input data. The
[attribution ruling](https://github.com/cooneycw/claude-power-pack/issues/1889#issuecomment-7205593196)
allows exactly those four measured input deltas with a committed source SHA,
old/new hashes and reasons. Historical members are not replaced. Frozen and
current transforms still produce identical bytes and modes on identical new
inputs at022/002; a separate test must reject holding the old bundled input.
