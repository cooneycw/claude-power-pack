---
description: Get credentials securely with masking
allowed-tools: Bash(python:*), Bash(PYTHONPATH=*), Bash("${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh":*), Read(*.py), Read(*.env)
---

# Get Credentials

Retrieve credentials with automatic masking.

## Usage

```
/secrets:get [secret_id] [--provider aws|env] [--json]
```

## Arguments

- `secret_id` - Secret identifier (default: "DB")
  - For env provider: variable prefix (e.g., "DB" looks for DB_HOST, etc.)
  - For AWS: secret name or ARN
- `--provider` - Force specific provider (aws or env)
- `--json` - Output as JSON (masked)

## Process

1. Auto: AWS first when available, then env; explicit `--provider` wins
2. Retrieve credentials
3. Display masked summary
4. Optionally output JSON

## Example Output

```
Provider: env-file
Secret ID: DB

Host: localhost
Port: 5432
Database: myapp_dev
Username: developer
Password: ****

Connection String: postgresql://developer:****@localhost:5432/myapp_dev
```

## Security Notes

- Actual secret values are NEVER displayed
- Connection strings show `****` for passwords
- Use the Python API for actual connections:
  ```python
  creds = get_credentials()
  conn = await asyncpg.connect(**creds.dsn)  # dsn has real password
  ```

## Run Command

```bash
"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.creds get "$@"
```
