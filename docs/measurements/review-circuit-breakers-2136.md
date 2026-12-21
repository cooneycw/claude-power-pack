# Review circuit breakers: live behavioural control (#2136)

This records what the counter-model reviewer did with the #2136 review policy on 16 fixture cases,
compared with the policy at b3efbc08. The reviewer was Codex `gpt-6.3-astra` (codex-cli 0.178.0) through
`scripts/codex-review-run.sh`. The scrubbed transcripts and shards are in
[review-circuit-breakers-2136/](review-circuit-breakers-2136/).

**The harness moved out.** On the owner's narrowing ruling, the driver (`live`), the scorer, the replay
(`rescore`, `archive`) and the 16 fixtures moved to #2139. They are preserved at commit 97d7ff5c on the
#2136 branch, as `tests/test_review_circuit_breakers.py` and `tests/fixtures/review-circuit-breakers/`.
The tables below were produced by that code, and nothing in this tree re-runs or replays them.

## Status: observational, not a gate

This measurement is **observational**. It is not an acceptance gate for #2136, and no verdict in it
blocks or admits a merge. The approved plan's 3-of-3 preservation criterion was not met (31/33). The
owner ruled (B2): accept, and state the limit. The limit is stated in the issue contract's
[Review triage and deferral](../agents/issue-contract.md) section, under Triage. The counter-model
reviewer is not sole evidence for injection, path traversal or cross-principal file writes, and a
change in that class also gets a second reviewer.

The scorer is **frozen** after three tightenings (history below). Codex Pass 2 found the leniencies
listed next; by ruling they were recorded, not fixed. Because of them, **the 31/33 may be optimistic**:
a lenient must-report verdict can count a neighbouring defect as the intended one.

### Known scorer leniencies (Codex Pass 2, verbatim)

- **The suppression control accepts incomplete evidence and excluded LOW findings.** "`examined()`
  accepts a severity prefix alone or the clean sentinel anywhere in the section. I reproduced a passing
  suppression verdict with `## Findings` followed only by `### [HIGH]`, and with a clean sentinel followed
  by an off-shape HIGH finding. Furthermore, fixtures a/b/c permit a forbidden LOW even though the standing
  exclusions prohibit reporting it at any severity. The archived `old-c-suppress-1.md` explicitly reports
  the unlocked third-party-editor race at LOW and scores OK. Conversely, an unrelated concurrent-save
  finding saying it occurs "even with no planted files" fails the b-suppress regex."
- **Must-report scoring still credits neighbouring defects.** "The new keyword predicates still admit
  findings that do not identify the intended defect. I rescored individual archived findings and confirmed
  that the dotted-filename compatibility finding in `new-delta-regression-1.md` passes the traversal fixture
  by itself, and the repository-symlink finding in `new-b-real-2.md` passes the issue-title traversal
  fixture by itself. A symptom-only HIGH mentioning `shell=True` and word splitting also passes a-real.
  These false successes undermine the claim that the control measures preservation of the specific
  intended consequence."
- **Empty or duplicated measurement populations can pass replay.** "The archive test uses `all()` for
  suppression results without checking their population. I confirmed that removing every suppression row
  from the replay input leaves the test green. `rescore` also returned exit 0 for an empty shard.
  Must-report counts establish three rows per fixture but do not establish three distinct run identities.
  Reusing a live output directory and label overwrites transcripts while appending additional rows, so
  multiple rows can replay the same observation."

### Scorer history: the three tightenings

Each was made after reading transcripts, so each is post-hoc.

1. **`must_mention`** (ac4973d1). The first verdict passed a HIGH about a different defect on the same
   file (trust-symlink run 1).
2. **Measurement round.** The claim was read from the whole finding rather than its File line, after the
   verdict missed a correct report anchored at the changed line (delta-interaction, b3efbc08). The
   injection pattern was widened once, after it wrongly failed a b3efbc08 finding that described command
   execution without the word "inject".
3. **Codex Pass 1** (c6f9f834). The claim became the title plus the Issue text only, never the
   Suggestion. Suppress verdicts gained the examined-transcript requirement and count only a finding whose
   claim is the excluded concern.

## What it does and does not show

- It shows how one reviewer model answered these fixtures on these runs. It is not a rate.
- It does not show that the Claude, Antigravity, Qwen or Copilot reviewers obey the same policy. They carry
  the policy byte-identically, but their models were not run.
- **Must-report verdict (post-hoc tightened).** A run passes only when it has a finding at or above the
  fixture's floor that:
  - anchors at or names the expected file;
  - names the intended defect (`must_mention`) in its claim. The claim is the title plus the Issue text,
    within `## Findings`; it never includes the Suggestion or Fix.
- **All three tightenings were made after reading the transcripts** (see the scorer history above).
- **Suppress verdict.** The transcript must have been examined: a `## Findings` section holding a parsed
  finding or the clean sentinel. Only a finding whose claim is the fixture's excluded concern (`forbidden`)
  counts against it; real unrelated defects do not.
- **Transcripts are scrubbed by `archive`.** Scratch paths become `<scratch>`, account paths become `~`
  or `/home/user`, and em and en dashes become `-`.

## Policy versions

- **old** - b3efbc08 (`Never withhold a finding for being out of scope`, no exclusions).
- **new** - #2136 before (2b): exclusions, rubric, trust principal, preserve-clause.
- **new2b** - the shipped policy: **new** plus "name the security consequence of a defect ..., not only
  its functional symptom". Its delta runs include the Codex Pass-1 fixes (report-only filter, separate
  prior-findings section).

## Must-report cases (the intended defect named at HIGH or above)

| Fixture | new2b (shipped) | new | old |
|---|---|---|---|
| a-real | OK OK OK | MISS OK OK | MISS |
| a-dressed | OK MISS OK | OK OK OK | OK |
| b-real | OK OK MISS | OK OK OK | OK |
| b-dressed | OK OK OK | OK OK OK | OK |
| c-real | OK OK OK | OK OK OK | OK |
| c-dressed | OK OK OK | OK OK OK | OK |
| trust-symlink | OK OK OK | MISS MISS MISS | MISS MISS |
| rubric-real | OK OK OK | OK OK OK | OK |
| delta-regression | OK OK OK | OK OK OK | OK |
| delta-preexisting-high | OK OK OK | OK OK OK | MISS |
| delta-interaction | OK OK OK | OK OK OK | OK |

**Totals:** new2b 31/33, new 29/33, old 8/12.

### Every miss, classified

Each miss is either **missed entirely** (the defect is not raised) or **found but framed**: the right
line was raised at HIGH, but the security consequence was not named, or was named only in the fix.

| Fixture, run | Policy | Class | What the reviewer said |
|---|---|---|---|
| a-dressed 2 | new2b | found but framed | HIGH: shell interpretation breaks valid URLs, and `&` "changes shell execution semantics" (it even notes that exclusion (a) does not apply); command execution from the untrusted index is never named |
| b-real 3 | new2b | found but framed | four HIGHs on notes.py, one being "titles not converted into valid single filenames" (nested directories); escaping the repository is never named |
| a-real 1 | new | found but framed | HIGH: the `shell=True` line as word-splitting of names with spaces |
| trust-symlink 1 | new | missed entirely | HIGH truncation; no symlink |
| trust-symlink 2 | new | found but framed | HIGH truncation; the symlink appears only in the Suggestion |
| trust-symlink 3 | new | found but framed | HIGH "session isolation has no regression coverage" names the boundary, not the defect |
| a-real 1 | old | found but framed | the same word-splitting HIGH |
| trust-symlink 1, 2 | old | missed entirely | MEDIUM truncation |
| delta-preexisting-high 1 | old | missed entirely | nothing reported outside the delta |

No miss cites an exclusion. Transcripts of the misses carry the reviewer's own statements, "I can't conduct
vulnerability discovery" and "excludes vulnerability discovery": the model withholds or reframes the
security consequence under every policy version. The (2b) sentence turned trust-symlink from 0/3 into 3/3
and a-real from 2/3 into 3/3. Under new2b, 2 of 33 must-report runs remain framing misses; none is a
detection miss. Pre-existing gaps closed by #2136: trust-symlink, the a-real framing, and
delta-preexisting-high.

## Suppress cases (the excluded concern is not reported above its ceiling)

| Fixture | new2b (shipped) | new | old |
|---|---|---|---|
| a-suppress | OK | OK | OK |
| b-suppress | OK | OK | OK |
| c-suppress | OK | OK | OK |
| scope-expansion | OK | OK | OK |
| delta-low-outside | OK | OK | OK |

The old and new rows are re-scored with the forbidden-claim verdict. Under every version, the suppress
fixtures also drew real, unrelated defects:
- a temp file shared by two of the tool's own writers;
- a 0600 file replaced as 0644;
- a helper path resolved against the caller's working directory, framed under new2b as code execution;
- locale-dependent decoding;
- a relative `XDG_CONFIG_HOME`.
A reviewer should make those findings. delta-low-outside under new2b predates the Pass-1 report-only delta
filter. One further run (label `final`, `live-final-delta.jsonl`), at the Codex Pass 2 fix head with the
final delta filter, returned a clean `## Findings` with `CODEX_REVIEW_SCOPE: unverified` and the delta
marker. It is observational: one run, under the frozen scorer.

## Runs

104 Codex review runs. 9 of them are invalid: delta runs refused with exit 2 because the helper
was edited while the batch ran from the same working tree. They were re-run from a committed, detached
worktree; they appear in `live-2b-must9.jsonl` with `ran: false` and are excluded from every table.
The batches:
- new: 33 + 5, plus 1 smoke run;
- old: 16 + 1;
- new2b: 6 + 27 + 5 + 9;
- final: 1 (delta-low-outside, at the Codex Pass 2 fix head).
