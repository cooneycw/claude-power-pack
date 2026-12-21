# Antigravity topic and command builder

`make antigravity-skills` builds the explicit 18-topic inventory, plus the
packaged command skills (below), from a clean
committed checkout into ignored `antigravity/skills/`. Run
`make antigravity-skills-check` to compare installed membership, bytes and modes
to a fresh build. Edits belong in canonical `.claude/skills/` and referenced
guides. Codex's generator and interfaces remain unchanged.

For disposable output from another cwd:

```sh
uv run --project /path/to/claude-power-pack python /path/to/claude-power-pack/scripts/antigravity-skill-sync.py --write --source-root /path/to/source --output-root /tmp/skills --json
```

`--check` is the default. `--revision` binds a full source commit; absent this,
HEAD is resolved once. Dirty, missing or mismatched source is unknown (exit 4).
Known drift/refusal exits 1; current exits 0. Reports separate physical fidelity
from unexamined runtime effectiveness and label coverage by what was built
(see Command-derived skills below).

The builder reads regular tracked blobs only, preserving 0644/0755 modes.
Packages retain their canonical files and bundle referenced `docs/skills/`
guides/resources below `references/<repository path>`. Only the explicit
external-script allowlist (currently `scripts/c4-mermaid.py`) travels with them.
Other known repository references become immutable upstream URLs at the bound
revision; directory links never bundle subtrees. This scope follows the #1888
review correction authorized in mailbox 40264 and avoids importing unrelated
history, commands and scripts with missing dependencies. Code examples are not
Markdown links. Nonexistent script example paths remain examples.
Unresolved actual links and escapes refuse a build. Package metadata includes
the canonical CPP source, schema, full revision and AGY harness. Bytes contain
no volatile timestamp or absolute build path. The AGY Markdown parser itself
is read from a regular tracked blob in that same source snapshot, not from a
different invoking checkout.

An adapter supplies these expected bytes to `lib.host_update`, which owns
bounded locking, ownership publication, byte verification and preservation.
The ledger/work live under `.cpp-managed/`; primary lock `.cpp-install.lock`
and mandatory derived sibling locks remain in the output scope. Verify creates
no installed files, locks or records; refresh refuses foreign collisions and
hand edits. The pinned parser is imported privately and its temporary copy is
removed immediately. This CLI never
discovers or enrolls a host-global AGY installation. Integration is #1889-B.
Default output validates descendants beneath the source anchor without
following aliases. An explicit output approves its existing parent, including
system aliases above the install root; the root and descendants remain
no-follow. No user-controlled prefix is implicitly adopted by host discovery.

Codex parity vendors the historical 40d25173 generator AND its sibling parser,
each with a digest. Both historical and current transforms build the same
current source payload; their parser code is independently loaded. Exact
paths/bytes/modes compare under 022 and 002 umasks. Historical manifest
membership/bytes/modes compare under its measured 022 umask; bytes also compare
under 002. Any source delta needs a reason and source commit; no automatic
re-pin is permitted. Missing baseline is an error, never a skipped comparison.
Committed changed-transform and changed-parser cases each make the full output
tree comparison fail; the parser case also proves an eligible link changes.

Run `make test-antigravity-skills` and `make antigravity-skills-controls` for
focused checks. Controls materialize known expected bytes independently and
demonstrate changed output, missing packages and missing bundled guides against
a blind inspector. Real AGY consumption is separately measured; successful
native list/validate or CLI exit alone cannot prove intended guide usage.

Command-derived AGY skills and a real AGY `cpp-update` invocation remain named
follow-ups under #1876/#1888/#1889; runtime receipts remain #1886. Topic
availability does not establish workflow parity.

## Command-derived skills (#2056)

The same build also packages CPP commands as AGY skills, from
`.claude/commands/**` at the same committed revision
(`lib/antigravity_commands.py`). The inventory there gives EVERY command one
disposition: packaged (the owner-ruled staged set of 2026-12-13) or unavailable
with a recorded reason. A command with no disposition, or an inventory entry
naming no file, is unknown (exit 4), so a new command cannot arrive silently
packaged or silently dropped. A packaged command whose text contains a
Claude-only construct (AskUserQuestion, SendMessage, run_in_background, native
worktree tools, Monitor/ScheduleWakeup, subagents, `mcp__` tools, `/clear`,
Claude session/plugin variables, hook events, Claude settings, the `!` prefix)
refuses the build (exit 1) unless the construct has a MEASURED AGY mapping
(none yet) or a per-command acknowledgement with its reason. The detector is a
pattern list: it catches those spellings, not a paraphrase.

A command skill is one `SKILL.md`: AGY frontmatter (`metadata.source` names the
command file, `metadata.cpp.kind: command`), a GENERATED marker, a preamble
naming its host prerequisite (`~/.claude/scripts/` and the CPP checkout; no
helper is bundled) and the packaged set, then the command body. Relative links
become upstream URLs pinned to the revision. In prose, `/family:cmd` becomes
`/family-cmd` when packaged and is marked "(not available on AGY)" otherwise;
code keeps the original spelling. A source with no `.claude/commands/` builds
topics only, and the report's coverage says `antigravity-topic-build-only`;
`antigravity-topic-and-command-build` appears only when commands were built.
The shared updater installs and refreshes them through the existing AGY
adapter. Drift reporting against an installed tree is #1892. The committed
control is `controls/antigravity-command-skill-build`.

