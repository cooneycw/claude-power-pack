# Flow run record - issue #2231

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=e9ce84a6f6db43c989d37c238d96ce02 -->
## Run 1

- Run-id:            e9ce84a6f6db43c989d37c238d96ce02
- Run-start:         00b819a256f1b000be94e06734154b42d1fc0dd7
- Issue:             #2231
- Base SHA:          00b819a256f1b000be94e06734154b42d1fc0dd7
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (interactive session answer "Cut v17.0.0 for me", 2026-12-25)
- Recorded at:       2026-12-25T09:40:00Z

### Section B evidence
Commits in v16.1.0..00b819a2: 47 merged PRs (#2164 through #2249), audited one-to-one against the git history in the release notes on #2231 (comment 8047075354). Release set of twelve issues all closed by merged PRs: #2163, #2220, #2209, #2213, #2196, #2233, #2228, #2230, #2235, #2208, #2245, #2223; final merge 00b819a2, main push pipeline 4547 green. No `v17*` tag exists on origin. Duplicate/superseding issues: none. Open and disclosed at the tag: #2227, #2239, #2246, #2247.

### Section C - the approved plan
1. `CHANGELOG.md` - Replace the `## [Unreleased]` entries with `## [17.0.0] - 2026-12-25` covering all 47 merged PRs since `v16.1.0`, with upgrade notes, known limits and the issues still open at the tag; leave `## [Unreleased]` empty.
2. `pyproject.toml` - Update `[project].version` from `"16.1.0"` to `"17.0.0"`.
3. `uv.lock` - Update CPP's own local `[[package]]` entry to `"17.0.0"` with no other change.
4. `README.md` - Update the line-3 banner to `**v17.0.0**` and add a `### v17.0.0 (2026-12-25)` section above `### v16.1.0`.
5. `CLAUDE.md` - Update `Current version:` from `16.1.0` to `17.0.0`.

Scope: 5 files, about 125 changed or added lines (plus the append-only plan record and counter-model receipt; Refs #2231 only, never Closes; the tag is pushed only after this PR merges and its main pipeline is green).
Risks: unrelated uv.lock drift (assert a version-only diff), and a major version chosen because default behavior changes (#2220, #2235, #2213, #2223, #2245). No material concern found.

Lanes: none - documentation only

Reader: `scripts/check-version-consistency.py` reads the edited `pyproject.toml`, `uv.lock`, `README.md`, `CHANGELOG.md` and `CLAUDE.md`; operators and downstream consumers read `CHANGELOG.md` and `README.md`.
