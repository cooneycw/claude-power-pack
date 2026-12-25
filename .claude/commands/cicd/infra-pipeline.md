---
description: Generate CI/CD pipelines for infrastructure tiers with approval gates
allowed-tools: Bash(PYTHONPATH=*), Bash("$CPP_DIR/scripts/cpp-python.sh":*), Bash(python3:*), Bash(ls:*), Read, AskUserQuestion
---

# /cicd:infra-pipeline - Infrastructure CI/CD Pipelines

Generate separate CI/CD pipelines for each infrastructure tier with appropriate approval gates.

## Step 1: Locate CPP Source

```bash
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir" ] && [ -f "$dir/CLAUDE.md" ]; then
    CPP_DIR="$dir"
    break
  fi
done

if [ -z "$CPP_DIR" ]; then
  echo "ERROR: claude-power-pack not found"
  exit 1
fi
```

---

## Instructions

1. **Read configuration** from `.claude/cicd.yml`, including the recorded
   `pipeline.providers` list. Use `"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd provider --json`; unknown
   stops generation. An explicit `--providers NAME[,NAME]` override is deliberate.
   Generate each selected provider; legacy `--provider both` remains readable.

2. **Preview** without `--write`. Review every emitted path for all selected
   providers; ask before overwriting existing files. Then generate the reviewed files:

```bash
"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd infra-pipeline --path "$(pwd)" --write
```

3. **Report what was generated** and explain the approval model:
   - Foundation: requires environment approval in GitHub (or manual in Woodpecker)
   - Platform: auto-deploy on merge (configurable)
   - App: auto-deploy on merge

## Pipeline Model

Each tier gets its own workflow file, triggered only by changes to that tier's directory:

- `.github/workflows/infra-foundation.yml` - Manual approval required
- `.github/workflows/infra-platform.yml` - Auto-deploy (configurable)
- `.github/workflows/infra-app.yml` - Auto-deploy

Woodpecker emits `.woodpecker/infra-<tier>.yml` for each tier. Selecting both
providers emits both path families. These path-filtered workflows do not supply
unconditional required contexts for every PR; `cicd checks` reports that boundary.

For permissions, authentication, deadlines, pinned tools and regeneration, read
[the infrastructure workflow setup guide](../../../docs/skills/infrastructure-workflows.md).

### Approval Gates

Foundation tier uses GitHub Environments with required reviewers. Set up:
1. Go to repo Settings > Environments
2. Create `infra-foundation` environment
3. Add required reviewers
