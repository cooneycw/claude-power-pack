<!-- flow-run n=1 id=080707591ea2412582b88413932b239f -->
## Run 1 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-10-17T11:03:11Z
- updatedAt:    2026-09-30T13:51:17Z   (context only - moves on comments and labels)
- Body digest:  dccfca8876c8089adb0129bfebee82bd3b6e111f0481906d931aa05552227e89   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2691 of 2691 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v8.0.0** (2026-09-15, `41a7845`). Next: pending the enumeration in step 1.


<!-- flow-run n=2 id=22f48a32d3ba4f84b9c9898c695ae2fc -->
## Run 2 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-10-21T05:00:21Z
- updatedAt:    2026-10-17T11:24:19Z   (context only - moves on comments and labels)
- Body digest:  8e41ffea4f317a4d157516e12f67e1748c45d1767e587147c510e370872e4720   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2702 of 2702 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v9.0.0** (2026-10-17, `0203495`, PR #1471). Next: pending the enumeration in step 1.

<!-- flow-run n=3 id=eb5535cf1f194314ac39eb1888b3e77c -->
## Run 3 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-10-28T22:14:09Z
- updatedAt:    2026-10-21T06:07:18Z   (context only - moves on comments and labels)
- Body digest:  7088c6ed861f04fddd979cbd5e2128df3513db1544ec4ef99515dc4262f56ea2   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2722 of 2722 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v10.0.0** (2026-10-21, `b318a14b`, PR #1541). Next: pending the enumeration in step 1, from `b318a14b`.




<!-- end of body -->

<!-- flow-run n=4 id=3df88c65dfbc4108924163495e93e4bb -->
## Run 4 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-11-14T21:41:56Z
- updatedAt:    2026-11-14T07:42:38Z   (context only - moves on comments and labels)
- Body digest:  9122099455b4a9655942c831c50f63fc798a13dd848fa42a0e426858f0afc47a   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2746 of 2746 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v11.1.0** (2026-11-14, `14276366`, PR #1817; tag object `2ac67024`). Next: pending the enumeration in step 1, from `14276366`.





<!-- end of body -->

<!-- flow-run n=5 id=c6b0e02de89042b8a96abe51ad2a1d31 -->
## Run 5 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-11-21T22:01:30Z
- updatedAt:    2026-11-14T22:30:26Z   (context only - moves on comments and labels)
- Body digest:  241dc35f0b38d738814ef1db8e0729840b1d4f3f452c96f0526eba88fdcb09df   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2747 of 2747 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v12.0.0** (2026-11-14, `3ed25469`, PR #1837; tag object `87861692`). Next: pending the enumeration in step 1, from `3ed25469`.






<!-- end of body -->

<!-- flow-run n=6 id=df4a49c389184e17a519a1d23086100d -->
## Run 6 - issue #1278 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1278
- Read at:      2026-12-19T18:54:51Z
- updatedAt:    2026-12-01T19:39:23Z   (context only - moves on comments and labels)
- Body digest:  7f2b964a8823cc4fdce7120051a5dc383715164bfa6c6250a218e8a6a8bb29af   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2853 of 2853 (cap 16384)

### Body as read
**Evergreen: stays open.** It's the standing checkpoint for cutting a CPP release, used again every time. A release PR references it with `Refs #<this>`, **never** `Closes`: GitHub honours closing keywords even when they're negated or incidental, and closing this loses the checkpoint.

## Why this exists

Individual PRs never bump the version. Releases happen in dedicated `chore(release)` PRs (v8.0.0 was #938 → PR #1003). Nothing prompted the next one, so as of 2026-09-26 (`main` at `8dad506`):

- **143 commits** since v8.0.0 (`41a7845`, 2026-09-15), **41** of them `feat(...)`.
- `CHANGELOG.md` `[Unreleased]` held **2 entries** covering all of that. The changelog had stopped being kept per PR, so the next release has to rebuild the history from `git log`.

Raised by the owner during #1264.

## When to cut one

Any time the owner asks. Otherwise, whoever notices one of these proposes a release in a comment here:

- `[Unreleased]` has entries **and** more than two weeks have passed since the last release, or
- a change alters how work is *accepted* (a gate, a default stage, a contract other repos build on). That's the kind of change that made 8.0 a major bump.

## Procedure (one PR, `Refs #<this>`)

1. **Pick the version from the evidence, not a habit.** Enumerate `git log <last-tag-commit>..origin/main` and classify it:
   - **major:** a contract or acceptance change a consumer must act on. Name each one.
   - **minor:** new commands, gates or capabilities with no required consumer action.
   - **patch:** fixes only.
   State the enumeration in the PR. "Looks minor" isn't a classification.
2. **Backfill `CHANGELOG.md`.** Move `[Unreleased]` under a `## [X.Y.Z] - YYYY-MM-DD` heading and fill the gaps from the enumeration: every `feat` and every user-visible `fix` gets an entry. Leave a fresh empty `[Unreleased]`.
3. **Version sites. All of them, in one commit:**
   - `pyproject.toml` `version =`
   - `uv.lock` (re-lock; the v8.0.0 release changed it)
   - `README.md` line 3 banner (`**vX.Y.Z**`, with a summary that names what the release is actually about)
   - `README.md` `### vX.Y.Z (date)` version-notes section
   - `CLAUDE.md` `Current version:`
   Grep for the old version string afterwards and account for every remaining hit. A missed site is how two version numbers end up shipping at once.
4. Go through `/flow:auto` like any change: ELI5 gate, counter-model review, `make verify`.
5. Comment here with the version, the PR, and the enumeration's counts, so the next release starts from a known point.

## Current state (update this line each release)

Last release: **v15.0.0** (2026-12-01, `001e43883effa52ffbe0ccf9b02688072787bafa`, PR #2018; annotated tag object `0627aabb560a55c213a24070f5fca82f89b8803a`). Next: pending the enumeration in step 1, from `001e43883effa52ffbe0ccf9b02688072787bafa`.






<!-- end of body -->
