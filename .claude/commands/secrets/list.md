# List Secrets

List all secret keys for the current project (values masked).

## Arguments

- `PROJECT` (optional): Override auto-detected project ID

## Instructions

When the user invokes `/secrets:list`, run:

```bash
"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.creds list
```

With project override:
```bash
"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.creds list --project "$PROJECT"
```

Report the result showing key names with masked values.
