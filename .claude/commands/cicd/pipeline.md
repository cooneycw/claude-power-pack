---
description: Generate CI/CD workflows (GitHub Actions, or self-hosted Woodpecker via provider)
allowed-tools: Bash(python3:*), Bash(PYTHONPATH=*), Bash("$HOME/Projects/claude-power-pack/scripts/cpp-python.sh":*), Bash(cat:*), Bash(ls:*), Bash(test:*), Bash(mkdir:*), Read, Write
---

# CI/CD Pipeline Generation

Generate CI/CD workflows from your Makefile targets. Read the explicit project
selection with `"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd provider --path <repo>`. Missing providers are
`unknown` and generation stops. Record one or more registered names with
`"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd pipeline --providers woodpecker,github-actions --record`;
select only the providers the project uses. `--record` preserves unrelated YAML
bytes and refuses a provider-line edit that would discard a comment, naming its
line. A one-run `--providers` override is deliberate and is persisted only with
`--record`. Generated main-app Actions workflows include pinned actions, bounded
jobs, read-only default permissions and a full-history redacted secret scan.
For additional self-hosted image-security/runtime-smoke stages and Woodpecker
server/agent scaffolding, use `/cicd:woodpecker`.

Actions deploy jobs select the consumer's production environment. AWS/OIDC
consumers must migrate the exact IAM subject to
`repo:O/R:environment:production` and restrict that environment to main before
regenerating; see the [OIDC migration steps](../../../docs/skills/cicd-verification.md#actions-deploy-oidc-migration).
The default `contents: read` also applies to platform deploys. A deploy target
that pushes tags or creates releases needs an explicit job-level write grant.

Main application templates include counter-model enrolment for both providers.
The checker pin comes from `.claude/cpp-install.json` written by `/cpp:init`,
never a moving branch or tag. Missing or invalid install metadata produces an
UNKNOWN job; refresh `/cpp:init` and regenerate. Same-repository PRs need a
receipt; positively identified fork PRs warn. Unreadable fork metadata stays
UNKNOWN. Infrastructure-only templates are excluded and are not enrolled by
this change. See [generated CI enrolment](../../../docs/agents/generated-ci-enrolment.md)
for pin updates, full-history checkout and Woodpecker metadata requirements.

## Steps

1. **Check for task manifest** - if `.claude/cicd_tasks.yml` exists, use it to inform pipeline generation:

```bash
if [ -f ".claude/cicd_tasks.yml" ]; then
    echo "Found cicd_tasks.yml manifest - pipeline will use manifest-defined steps"
    # The manifest defines plan steps (lint, test, deploy, etc.) with exact commands.
    # Pipeline generation should use these commands instead of defaults.
fi
```

When a manifest is present, the generated pipeline YAML should:
- Use the exact commands from the manifest's step definitions
- Include timeout values from the manifest
- Respect skip_if conditions as conditional steps
- Fall back to `make <target>` for steps not in the manifest

2. **Detect framework** using `lib/cicd`:

```bash
"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd detect --quiet
```

3. **Generate pipeline** (dry run first):

```bash
"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd pipeline
```

4. **Read or ask for providers** through `"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd provider --registry --json`
   and `provider --path "$PWD" --json`. Reuse the recorded list, or ask a multi-select
   over the registry and record it with `pipeline --providers "$CI_PROVIDERS" --record`.
   Never instruct the user to hand-edit YAML as the selection mechanism.

   **Review output** with the user. Use `pipeline --protection --json` to include
   derived PR contexts and local protection; host capability is reported separately.

5. **Check for existing files** before writing:
   - Inspect every proposed `files` path, including `.github/workflows/ci.yml`,
     `.woodpecker.yml` and `.claude/branch-protection.json`; ask before overwriting any.
   - Run `"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd checks --json` for recorded pipeline/protection consistency.
     Only supported CPP-generated shapes are assessed; unknown is never complete.

6. **Write files** if approved:

```bash
"$HOME/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.cicd pipeline --write
```

7. **Report results**:

```
## CI Pipeline Generated

Framework: {framework} ({package_manager})

Files created:
  .github/workflows/ci.yml - CI pipeline with lint, test, build

Triggers: push to main, pull requests
Targets:  make lint, make test, make typecheck (if available)

To view: cat .github/workflows/ci.yml
```

## Notes

- Workflows use `make <target>` as steps (not direct tool commands)
- This keeps CI in sync with local development commands
- Caching is included for package managers (uv, npm, cargo, go)
- Matrix builds are configured from `.claude/cicd.yml` if present
- Configure pipeline settings in `.claude/cicd.yml`:
  ```yaml
  pipeline:
    providers: [github-actions]   # one or more registered names
    branches:
      main: [lint, test, typecheck, build, deploy]
      pr: [lint, test, typecheck]
    matrix:
      python: ["3.11", "3.12"]
  ```
- Self-hosted Woodpecker: include `woodpecker` in `providers` and see
  `/cicd:woodpecker` + `docs/skills/woodpecker-ci.md` for the hardening stages.
