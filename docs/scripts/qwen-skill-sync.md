# Qwen Code topic and command builder

`make qwen-skills` builds the explicit 18-topic inventory, plus the declared
Stage 1 command skills, from a clean committed checkout into ignored
`qwen/skills/`. Run `make qwen-skills-check` to compare installed membership,
bytes, and modes to a fresh build. Edit canonical `.claude/skills/`,
`.claude/commands/`, and referenced guides - never the generated output.

For disposable output from another cwd:

```sh
uv run --project /path/to/claude-power-pack python /path/to/claude-power-pack/scripts/qwen-skill-sync.py --write --source-root /path/to/source --output-root /tmp/qwen-skills --json
```

`--check` is the default. `--revision` binds a full source commit; absent this,
HEAD is resolved once. Dirty, missing, or mismatched source is unknown (exit 4).
Known drift or policy refusal exits 1; current exits 0. Reports emit a
`QWEN_SKILLS:` stderr verdict (`current`, `failure`, `unknown`, `not-applicable`)
and set coverage to `qwen-topic-and-command-build` only when command packages
were actually built (`qwen-topic-build-only` for topic-only snapshots,
`qwen-build-unexamined` when no build ran).

## Packaging and confinement contract (#2078)

- **Shared neutral command builder:** `lib/skill_command_builder.py` owns
  command discovery, Claude-only construct scanning (`CONSTRUCTS`), inventory
  completeness checks, relative-link rewriting to revision-pinned upstream URLs,
  prose `/family:cmd` rewriting, and frontmatter/preamble rendering for both
  Antigravity and Qwen Code.
- **Declared Qwen inventory (`lib/qwen_commands.py`):** Every tracked command
  under `.claude/commands/**` is either `Packaged` (Stage 1 starter set of 13
  commands) or `Unavailable` with a recorded reason (including circular
  `qwen:*` inside Qwen). Any undeclared command or inventory entry without a
  source file exits 4 (`unknown`). Any packaged command containing an unmapped,
  unacknowledged Claude-only construct exits 1 (`failure`).
- **Topic reference closure (`lib/qwen_skills.py`):** Reuses `Snapshot`,
  `TOPICS` (18 topic skills), and portable `references/<repo-path>` bundling
  with `metadata.cpp.harness: qwen`. External references outside the topic
  contract become revision-pinned upstream URLs.
- **No-follow confinement:** Both `BuildAdapter` (`qwen/skills/` or explicit
  `--output-root`) and `QwenAdapter` (`~/.qwen/skills/` via
  `scripts/cpp-host-update.py`) enforce physical and lexical source-overlap
  refusal, `O_NOFOLLOW` traversal, advisory locking, and foreign-sibling
  preservation. Neither reads or touches `~/.qwen/` credentials or `.env` files.

Run `make test-qwen-skills`, `make qwen-skills-controls`, and
`make host-update-adapter-controls` for focused verification.
